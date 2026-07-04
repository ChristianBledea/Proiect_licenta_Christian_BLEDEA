from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import time
import re
import csv
from collections import defaultdict
from collections import Counter
from datetime import datetime
from typing import Dict, List, Literal

from fastapi import (
    APIRouter,
    Depends,
    Header,
    HTTPException,
    Request,
    status,
)
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from database import get_db
from models import (
    Question,
    QuestionStatus,
    AnswerSource,
    Vote,
    Room,
    Document,
    PresenterFollowUp,
    AttendeeSession,
)
from routers.rooms import verify_creator
from services.llm_service import llm_service
from services.vector_store import vector_store
from services.grouping import (
    TopicCluster,
    compute_topic_groups,
    invalidate_topic_grouping_cache,
)
from services.knowledge_gap import (
    KnowledgeGapReport,
    detect_knowledge_gaps,
)
from services.text_utils import (
    COMMON_VERBS,
    STOP_WORDS,
    extract_topic_terms,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["questions"])

# Configuration for duplicate detection
DUPLICATE_DETECTION_ENABLED = os.getenv("DUPLICATE_DETECTION_ENABLED", "true").lower() == "true"
SIMILARITY_THRESHOLD = float(os.getenv("SIMILARITY_THRESHOLD", "0.75"))  # Lowered from 0.85 for better semantic matching
STRICT_SIMILARITY_THRESHOLD = float(os.getenv("STRICT_SIMILARITY_THRESHOLD", "0.9"))


class QuestionCreateRequest(BaseModel):
    """Request model for creating a question."""

    question_text: str
    author_name: str | None = None
    attendee_session_id: str | None = None


class QuestionCreateResponse(BaseModel):
    """Response model for created question."""

    question_id: str
    status: str
    # Duplicate detection info
    is_duplicate: bool = False
    similar_to_id: str | None = None
    auto_answered: bool = False


class QuestionItem(BaseModel):
    """Response model for question listing."""

    question_id: str
    question_text: str
    author_name: str | None
    status: QuestionStatus
    answer: str | None
    answered_by: AnswerSource | None
    created_at: datetime
    votes: int
    similar_to_id: str | None = None


class QuestionStatusUpdateRequest(BaseModel):
    """Request model to update question status."""

    status: QuestionStatus
    answer: str | None = None


class FeedbackReportQuestionItem(BaseModel):
    """Question entry used in feedback report lists."""

    question_text: str
    votes: int
    status: QuestionStatus
    created_at: datetime


class TopicQuestionGroup(BaseModel):
    """Question grouping for a detected topic."""

    topic: str
    question_count: int
    total_votes: int
    questions: list[FeedbackReportQuestionItem]


class TopicQuestionGroupListItem(BaseModel):
    """Question grouping for main question list view."""

    topic: str
    question_count: int
    total_votes: int
    questions: list[QuestionItem]


class KnowledgeGapUntouchedItem(BaseModel):
    """A doc/transcript chunk the audience didn't ask about."""

    source: str
    location: str
    topic_label: str
    summary: str   # short teaser
    excerpt: str   # longer snippet for inline display in the report
    severity: str  # "high" | "medium" | "low"
    suggested_action: str
    max_similarity: float


class KnowledgeGapUncoveredItem(BaseModel):
    """A question whose nearest doc/transcript chunk is far away."""

    question_id: str
    question_text: str
    votes: int
    severity: str  # "high" | "medium" | "low"
    max_similarity: float


class KnowledgeGapUncoveredCluster(BaseModel):
    """A topical bucket of uncovered questions."""

    topic: str
    question_ids: list[str]
    sample_questions: list[str]
    total_votes: int
    severity: str
    suggested_action: str


class KnowledgeGapSummary(BaseModel):
    """High-level overview of knowledge gaps for the presenter."""

    explanation: str
    total_questions: int
    questions_with_gaps: int
    coverage_rate: float  # 0..1, share of questions that ARE covered
    untouched_count: int
    uncovered_count: int
    uncovered_clusters: list[KnowledgeGapUncoveredCluster]


class TopicGroupConfidence(BaseModel):
    """Confidence score for a topic group, reported alongside the report."""

    topic: str
    confidence: float
    question_count: int


class FeedbackReportResponse(BaseModel):
    """Aggregated feedback report for a room based on asked questions."""

    room_id: str
    generated_at: datetime
    total_questions: int
    answered_questions: int
    pending_questions: int
    answered_rate: float
    pending_rate: float
    top_voted_questions: list[FeedbackReportQuestionItem]
    top_pending_questions: list[FeedbackReportQuestionItem]
    common_topics: list[str]
    topic_groups: list[TopicQuestionGroup]
    presentation_files: list[str]
    has_presentation_context: bool
    has_recording_context: bool
    context_focus_areas: list[str]
    context_feedback_summary: str | None
    presentation_improvement_tips: list[str]
    presenter_follow_ups: list[QuestionFollowUpsReportItem]
    presenter_follow_up_total: int
    presenter_follow_up_used: int
    knowledge_gap_untouched: list["KnowledgeGapUntouchedItem"]
    knowledge_gap_uncovered: list["KnowledgeGapUncoveredItem"]
    knowledge_gap_summary: "KnowledgeGapSummary"
    topic_group_confidences: list["TopicGroupConfidence"]


RATE_LIMIT_MAX_QUESTIONS = 10
RATE_LIMIT_WINDOW_SECONDS = 60 * 60  # per hour

# In-memory rate limiting store: {(room_id, ip): [timestamps]}
rate_limit_store: Dict[tuple[str, str], List[float]] = defaultdict(list)


def _get_client_ip(request: Request) -> str:
    """Extract a best-effort client IP from the request."""
    client_host = request.client.host if request.client else "unknown"
    return client_host


def _normalize_question_text(text: str) -> str:
    """
    Normalize text to improve deterministic duplicate checks.
    """
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def _is_verified_duplicate(new_question: str, existing_question: str, similarity: float) -> bool:

    if _normalize_question_text(new_question) == _normalize_question_text(existing_question):
        return True

    if similarity >= STRICT_SIMILARITY_THRESHOLD:
        return True

    if llm_service and hasattr(llm_service, "verify_questions_are_same"):
        return llm_service.verify_questions_are_same(new_question, existing_question)

    return False


def _extract_common_topics(questions: list[Question], max_topics: int = 5) -> list[str]:
    """
    Extract common single-word topics from question text using shared stopwords.
    """
    words: list[str] = []
    for q in questions:
        words.extend(extract_topic_terms(q.question_text))
    if not words:
        return []
    return [word for word, _ in Counter(words).most_common(max_topics)]


def _extra_votes_map(questions: list[Question]) -> dict[str, int]:
    """
    Build a {canonical_question_id -> extra_votes_from_duplicates} map.

    Used to render aggregated vote counts in topic groups so duplicates are
    reflected without showing redundant rows.
    """
    extra: dict[str, int] = defaultdict(int)
    for q in questions:
        if q.similar_to_id:
            extra[q.similar_to_id] += int(q.votes or 0)
    return extra


def _build_topic_groups(
    questions: list[Question],
    db: Session,
    room_id: str,
    max_topics: int = 6,
) -> list[TopicQuestionGroup]:
    if not questions:
        return []

    clusters = compute_topic_groups(room_id=room_id, questions=questions, db=db)
    if not clusters:
        return []

    canonical_by_id: dict[str, Question] = {q.id: q for q in questions}
    extra_votes = _extra_votes_map(questions)

    groups: list[TopicQuestionGroup] = []
    for cluster in clusters[:max_topics]:
        cluster_questions = [
            canonical_by_id[qid] for qid in cluster.question_ids if qid in canonical_by_id
        ]
        if not cluster_questions:
            continue
        sorted_bucket = sorted(
            cluster_questions, key=lambda item: (-(item.votes or 0), item.created_at)
        )
        groups.append(
            TopicQuestionGroup(
                topic=cluster.label,
                question_count=len(sorted_bucket),
                total_votes=cluster.total_votes,
                questions=[
                    FeedbackReportQuestionItem(
                        question_text=item.question_text,
                        votes=(item.votes or 0) + extra_votes.get(item.id, 0),
                        status=item.status,
                        created_at=item.created_at,
                    )
                    for item in sorted_bucket[:5]
                ],
            )
        )
    return groups


def _build_topic_group_list_items(
    questions: list[Question],
    db: Session,
    room_id: str,
    max_topics: int = 6,
) -> list[TopicQuestionGroupListItem]:
    """
    Build topic groups for the main list view with full QuestionItem payload.

    Each canonical cluster is expanded to also include any duplicate questions
    linked via similar_to_id, so audience members still see their own row.
    """
    if not questions:
        return []

    clusters = compute_topic_groups(room_id=room_id, questions=questions, db=db)
    if not clusters:
        return []

    canonical_by_id: dict[str, Question] = {q.id: q for q in questions}
    duplicates_of: dict[str, list[Question]] = defaultdict(list)
    for q in questions:
        if q.similar_to_id:
            duplicates_of[q.similar_to_id].append(q)

    seen_ids: set[str] = set()
    list_groups: list[TopicQuestionGroupListItem] = []
    for cluster in clusters[:max_topics]:
        bucket: list[Question] = []
        for qid in cluster.question_ids:
            canon = canonical_by_id.get(qid)
            if not canon or canon.id in seen_ids:
                continue
            bucket.append(canon)
            seen_ids.add(canon.id)
            for dup in duplicates_of.get(qid, []):
                if dup.id not in seen_ids:
                    bucket.append(dup)
                    seen_ids.add(dup.id)
        if not bucket:
            continue
        sorted_bucket = sorted(bucket, key=lambda item: (-(item.votes or 0), item.created_at))
        list_groups.append(
            TopicQuestionGroupListItem(
                topic=cluster.label,
                question_count=len(sorted_bucket),
                total_votes=cluster.total_votes,
                questions=[
                    QuestionItem(
                        question_id=item.id,
                        question_text=item.question_text,
                        author_name=item.author_name,
                        status=item.status,
                        answer=item.answer,
                        answered_by=item.answered_by,
                        created_at=item.created_at,
                        votes=item.votes,
                        similar_to_id=item.similar_to_id,
                    )
                    for item in sorted_bucket
                ],
            )
        )

    unclustered = [q for q in questions if q.id not in seen_ids]
    if unclustered:
        sorted_other = sorted(
            unclustered, key=lambda item: (-(item.votes or 0), item.created_at)
        )
        list_groups.append(
            TopicQuestionGroupListItem(
                topic="Other Questions",
                question_count=len(sorted_other),
                total_votes=sum(int(q.votes or 0) for q in sorted_other),
                questions=[
                    QuestionItem(
                        question_id=item.id,
                        question_text=item.question_text,
                        author_name=item.author_name,
                        status=item.status,
                        answer=item.answer,
                        answered_by=item.answered_by,
                        created_at=item.created_at,
                        votes=item.votes,
                        similar_to_id=item.similar_to_id,
                    )
                    for item in sorted_other
                ],
            )
        )

    return list_groups


def _build_fallback_feedback_summary(
    total_questions: int,
    answered_questions: int,
    pending_questions: int,
    common_topics: list[str],
    top_pending_questions: list[Question],
    context_focus_areas: list[str],
    knowledge_gaps: KnowledgeGapReport | None = None,
) -> str:
    """
    Build a deterministic Markdown summary from question analytics when the AI
    summary is unavailable. Mirrors the AI prompt's section structure so the
    frontend can use one renderer for both cases.

    A topic appears in at most one section: knowledge-gap topics are excluded
    from "Improvement recommendations" so the same topic is never given advice
    twice.
    """
    topic_text = ", ".join(common_topics[:3]) if common_topics else "general clarification"

    gap_topic_names_lc: set[str] = set()
    if knowledge_gaps:
        for cluster in knowledge_gaps.uncovered_clusters:
            gap_topic_names_lc.add(cluster.topic.strip().lower())

    parts: list[str] = []

    parts.append("## Summary")
    parts.append(
        f"Attendees asked {total_questions} question(s); "
        f"{answered_questions} answered and {pending_questions} still pending. "
        f"Most common topics were {topic_text}."
    )

    if common_topics:
        parts.append("")
        parts.append("## Audience interests")
        for topic in common_topics[:5]:
            parts.append(f"- {topic}")

    improvement_topics = [
        t for t in common_topics if t.strip().lower() not in gap_topic_names_lc
    ][:3]
    if improvement_topics:
        parts.append("")
        parts.append("## Improvement recommendations")
        for topic in improvement_topics:
            parts.append(f"### {topic}")
            parts.append(
                f"- Tighten the {topic} section with a concrete example and a clearer takeaway."
            )
            parts.append(
                f"- Add one slide that directly recaps the key {topic} insight at the end."
            )

    if context_focus_areas:
        parts.append("")
        parts.append("## Context focus areas")
        for area in context_focus_areas[:5]:
            parts.append(f"- {area}")

    if knowledge_gaps and (
        knowledge_gaps.uncovered_clusters
        or knowledge_gaps.uncovered_questions
        or knowledge_gaps.untouched_topics
    ):
        parts.append("")
        parts.append("## Knowledge gaps")
        coverage_pct = round((knowledge_gaps.coverage_rate or 0) * 100)
        parts.append(
            f"_{knowledge_gaps.questions_with_gaps} of "
            f"{knowledge_gaps.total_questions} questions point to gaps in the deck "
            f"(coverage rate: {coverage_pct}%)._"
        )
        if knowledge_gaps.uncovered_clusters:
            parts.append("")
            parts.append("**Topics not covered in the deck:**")
            for cluster in knowledge_gaps.uncovered_clusters[:5]:
                parts.append(
                    f"- **{cluster.topic}** ({cluster.severity}) - "
                    f"{len(cluster.question_ids)} question(s), {cluster.total_votes} vote(s). "
                    f"{cluster.suggested_action}"
                )
        elif knowledge_gaps.uncovered_questions:
            parts.append("")
            parts.append("**Questions the audience asked but the deck does not cover:**")
            for item in knowledge_gaps.uncovered_questions[:5]:
                parts.append(f"- ({item.severity}) {item.question_text}")

        if knowledge_gaps.untouched_topics:
            parts.append("")
            parts.append("**Sections nobody asked about:**")
            for item in knowledge_gaps.untouched_topics[:5]:
                parts.append(
                    f"- **{item.topic_label}** ({item.severity}) at {item.location}. "
                    f"{item.suggested_action}"
                )

    if top_pending_questions:
        parts.append("")
        parts.append("## Open follow-ups")
        for q in top_pending_questions[:5]:
            parts.append(f"- {q.question_text}")

    return "\n".join(parts)


def _detect_context_focus_areas(room_id: str, questions: list[Question]) -> list[str]:
    """
    Identify document pages/transcript segments where questions are concentrated.
    """
    if not questions or not vector_store.collection_exists(room_id):
        return []

    focus_counter: Counter[str] = Counter()
    for q in questions[:20]:
        try:
            search_result = vector_store.search(room_id=room_id, query=q.question_text, n_results=1)
            metadatas = search_result.get("metadatas", [])
            if not metadatas:
                continue
            meta = metadatas[0] or {}
            source = meta.get("source")

            if source == "pdf":
                page_number = meta.get("page_number")
                if page_number is not None:
                    label = f"Document page {page_number}"
                else:
                    label = "Document (unknown page)"
            elif source == "transcript":
                chunk_index = meta.get("chunk_index")
                if chunk_index is not None:
                    label = f"Transcript segment {chunk_index}"
                else:
                    label = "Transcript (unknown segment)"
            else:
                continue

            weight = max(1, int(q.votes) + 1)
            focus_counter[label] += weight
        except Exception as exc:
            logger.debug("Could not map question to context area: %s", exc)

    return [area for area, _ in focus_counter.most_common(5)]


def _build_feedback_report(room_id: str, db: Session) -> FeedbackReportResponse:
    """
    Build a feedback report object from room questions plus available context.
    """
    room = db.query(Room).filter_by(id=room_id).first()
    if not room:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Room not found",
        )

    questions = (
        db.query(Question)
        .filter_by(room_id=room_id)
        .order_by(Question.votes.desc(), Question.created_at.asc())
        .all()
    )
    documents = db.query(Document).filter_by(room_id=room_id, processed=True).all()

    total_questions = len(questions)
    answered_questions = sum(1 for q in questions if q.status == QuestionStatus.ANSWERED)
    pending_questions = total_questions - answered_questions

    if total_questions == 0:
        answered_rate = 0.0
        pending_rate = 0.0
    else:
        answered_rate = round((answered_questions / total_questions) * 100, 2)
        pending_rate = round((pending_questions / total_questions) * 100, 2)

    top_voted_questions = questions[:5]
    top_pending_questions = [q for q in questions if q.status == QuestionStatus.PENDING][:5]
    common_topics = _extract_common_topics(questions)
    topic_clusters = compute_topic_groups(room_id=room_id, questions=questions, db=db)
    topic_groups = _build_topic_groups(questions=questions, db=db, room_id=room_id)
    topic_group_confidences = [
        TopicGroupConfidence(
            topic=cluster.label,
            confidence=cluster.confidence,
            question_count=len(cluster.question_ids),
        )
        for cluster in topic_clusters
    ]
    context_focus_areas = _detect_context_focus_areas(room_id=room_id, questions=questions)
    try:
        knowledge_gaps = detect_knowledge_gaps(room_id=room_id, questions=questions)
    except Exception as exc:
        logger.warning("Knowledge gap detection failed; continuing without it: %s", exc)
        knowledge_gaps = KnowledgeGapReport(untouched_topics=[], uncovered_questions=[])

    follow_up_rows = (
        db.query(PresenterFollowUp)
        .filter_by(room_id=room_id)
        .order_by(PresenterFollowUp.created_at.asc())
        .all()
    )
    follow_ups_by_question: dict[str, list[PresenterFollowUp]] = defaultdict(list)
    for row in follow_up_rows:
        follow_ups_by_question[row.question_id].append(row)

    presenter_follow_ups: list[QuestionFollowUpsReportItem] = []
    for q in questions:
        bucket = follow_ups_by_question.get(q.id)
        if not bucket:
            continue
        presenter_follow_ups.append(
            QuestionFollowUpsReportItem(
                question_id=q.id,
                question_text=q.question_text,
                votes=q.votes,
                status=q.status,
                follow_ups=[
                    FollowUpItem(
                        id=item.id,
                        text=item.text,
                        used=item.used,
                        created_at=item.created_at,
                    )
                    for item in bucket
                ],
            )
        )

    presenter_follow_up_total = sum(len(bucket) for bucket in follow_ups_by_question.values())
    presenter_follow_up_used = sum(
        1 for bucket in follow_ups_by_question.values() for item in bucket if item.used
    )

    presentation_files = [d.filename for d in documents]
    has_presentation_context = len(documents) > 0
    has_recording_context = bool(room.has_transcript and room.transcript_chunk_count > 0)

    context_feedback_summary = _build_fallback_feedback_summary(
        total_questions=total_questions,
        answered_questions=answered_questions,
        pending_questions=pending_questions,
        common_topics=common_topics,
        top_pending_questions=top_pending_questions,
        context_focus_areas=context_focus_areas,
        knowledge_gaps=knowledge_gaps,
    )
    presentation_improvement_tips: list[str] = []
    if (has_presentation_context or has_recording_context) and questions and llm_service:
        gap_topic_labels = [c.topic for c in knowledge_gaps.uncovered_clusters[:5]]
        gap_topic_labels_lc = [t.lower() for t in gap_topic_labels]
        grouped_topic_labels = [g.topic for g in topic_groups[:5]]
        non_gap_grouped_topics = [
            t for t in grouped_topic_labels if t.lower() not in gap_topic_labels_lc
        ]
        non_gap_common_topics = [
            t for t in common_topics if t.lower() not in gap_topic_labels_lc
        ]
        improvement_pool = non_gap_grouped_topics or non_gap_common_topics

        prompt_parts = [
            "You are helping a presenter improve their presentation.",
            "Produce a feedback report formatted in clean GitHub-flavored Markdown.",
            "",
            "Use exactly these sections, in this order:",
            "## Summary",
            "  A 2-3 sentence overview of what the audience focused on, in plain prose.",
            "## Audience interests",
            "  A short bullet list of the 3-5 topics the audience cared about most. No advice here, just topics.",
            "## Improvement recommendations",
            "  One '### <Topic>' subheading per topic taken from 'Improvement topics' below, each followed by 2-3 specific bullets that assume the deck ALREADY covers the topic and tighten it (clarity, examples, pacing, terminology).",
            "  Hard rules:",
            "  - Topics MUST come ONLY from the provided 'Improvement topics' list. Do NOT use any topic listed under 'Gap topics'.",
            "  - If 'Improvement topics' is empty, OMIT this entire section.",
            "  - Do NOT recommend 'add a slide about X' or 'explain X' here - that belongs in 'Knowledge gaps'.",
            "## Knowledge gaps",
            "  Optional. Render only the inputs the backend supplied; do NOT invent new topics here.",
            "  Two short subsections, each only included if its input list is non-empty:",
            "  - '**Topics not covered in the deck:**' followed by one bullet per gap cluster: '- **<topic>** (<severity>) - <suggested_action verbatim from input>'.",
            "  - '**Sections nobody asked about:**' followed by one bullet per untouched section: '- **<topic_label>** (<severity>) at <location>. <suggested_action verbatim from input>'. Do NOT include the excerpt text in this section.",
            "  Omit the whole section if there are no gaps in the input.",
            "## Open follow-ups",
            "  Optional. Bullet list of pending questions the presenter should address next; omit the section if there's nothing useful. Do NOT include items already covered above.",
            "",
            "Style rules:",
            "- Markdown only. No HTML. No surrounding code fences.",
            "- Be specific and concrete; reference the deck/transcript where relevant.",
            "- Prefer imperative phrasing for tips (e.g. 'Add a slide that...').",
            "- Do NOT restate audience question text verbatim; synthesize it.",
            "- A topic must appear in at most ONE section across the entire output. Knowledge gaps wins over Improvement recommendations on conflict.",
            "",
            f"Top topics: {', '.join(common_topics) if common_topics else 'N/A'}",
            f"Grouped topics: {', '.join(grouped_topic_labels) if grouped_topic_labels else 'N/A'}",
            f"Gap topics (DO NOT use under Improvement recommendations): {', '.join(gap_topic_labels) if gap_topic_labels else 'N/A'}",
            f"Improvement topics (USE THESE under Improvement recommendations): {', '.join(improvement_pool) if improvement_pool else 'N/A'}",
            f"Context focus areas: {', '.join(context_focus_areas) if context_focus_areas else 'N/A'}",
            "Most voted questions:",
        ]
        for q in top_voted_questions[:3]:
            prompt_parts.append(f"- {q.question_text}")

        if knowledge_gaps.uncovered_clusters:
            prompt_parts.append(
                "Audience questions NOT covered by the deck/transcript, grouped by topic "
                "(severity high|medium|low indicates how big the gap is). "
                "Render each as a bullet under 'Topics not covered in the deck'. "
                "Use the suggested_action verbatim - do not paraphrase or invent your own."
            )
            for cluster in knowledge_gaps.uncovered_clusters[:5]:
                samples = "; ".join(cluster.sample_questions[:2])
                prompt_parts.append(
                    f"  - topic='{cluster.topic}' severity={cluster.severity} "
                    f"questions={len(cluster.question_ids)} votes={cluster.total_votes} "
                    f"examples='{samples}' suggested_action='{cluster.suggested_action}'"
                )
        elif knowledge_gaps.uncovered_questions:
            prompt_parts.append(
                "Questions whose answers are NOT supported by the deck/transcript "
                "(audience asked about gaps). Render each as a bullet under 'Topics not covered in the deck':"
            )
            for uq in knowledge_gaps.uncovered_questions[:5]:
                prompt_parts.append(
                    f"  - {uq.question_text} (votes: {uq.votes}, severity: {uq.severity})"
                )

        if knowledge_gaps.untouched_topics:
            prompt_parts.append(
                "Sections of the deck/transcript that nobody asked about. "
                "Render each as a bullet under 'Sections nobody asked about'. "
                "Use the suggested_action verbatim - do not invent generic 'consider rephrasing' tips."
            )
            for ut in knowledge_gaps.untouched_topics[:5]:
                prompt_parts.append(
                    f"  - location='{ut.location}' topic_label='{ut.topic_label}' "
                    f"severity={ut.severity} "
                    f"suggested_action='{ut.suggested_action}'"
                )

        if presenter_follow_ups:
            prompt_parts.append(
                "AI-suggested follow-up questions the presenter saved (especially those marked USED) "
                "indicate areas the presenter wanted to address proactively. Treat these as strong "
                "signal when prioritizing improvement tips:"
            )
            for bundle in presenter_follow_ups[:5]:
                prompt_parts.append(f"  Parent: {bundle.question_text}")
                for item in bundle.follow_ups[:3]:
                    marker = "USED" if item.used else "saved"
                    prompt_parts.append(f"    - [{marker}] {item.text}")

        prompt_parts.append(
            "Focus on unclear sections, missing examples, pacing, and terminology clarity."
        )
        prompt = "\n".join(prompt_parts)
        ai_summary, _ = llm_service.answer_with_rag(room_id=room_id, question=prompt, top_k=8)
        lower_summary = ai_summary.lower()
        unusable_ai_summary = (
            "provided context does not contain" in lower_summary
            or "if you have any specific questions" in lower_summary
            or "cannot find this information" in lower_summary
            or "no document or transcript has been uploaded yet" in lower_summary
        )
        if not unusable_ai_summary and ai_summary.strip():
            context_feedback_summary = ai_summary.strip()

        for line in ai_summary.splitlines():
            stripped = line.strip()
            if stripped.startswith("- "):
                presentation_improvement_tips.append(stripped[2:].strip())

    if not presentation_improvement_tips and questions:
        # Fallback tips when AI output has no bullets or AI context is unavailable.
        presentation_improvement_tips = [
            "Add a short recap slide that directly addresses the most common audience topics.",
            "Include at least one practical example for each high-vote question area.",
            "Reserve more time for Q&A on sections that generated repeated pending questions.",
        ]

    return FeedbackReportResponse(
        room_id=room_id,
        generated_at=datetime.utcnow(),
        total_questions=total_questions,
        answered_questions=answered_questions,
        pending_questions=pending_questions,
        answered_rate=answered_rate,
        pending_rate=pending_rate,
        top_voted_questions=[
            FeedbackReportQuestionItem(
                question_text=q.question_text,
                votes=q.votes,
                status=q.status,
                created_at=q.created_at,
            )
            for q in top_voted_questions
        ],
        top_pending_questions=[
            FeedbackReportQuestionItem(
                question_text=q.question_text,
                votes=q.votes,
                status=q.status,
                created_at=q.created_at,
            )
            for q in top_pending_questions
        ],
        common_topics=common_topics,
        topic_groups=topic_groups,
        presentation_files=presentation_files,
        has_presentation_context=has_presentation_context,
        has_recording_context=has_recording_context,
        context_focus_areas=context_focus_areas,
        context_feedback_summary=context_feedback_summary,
        presentation_improvement_tips=presentation_improvement_tips,
        presenter_follow_ups=presenter_follow_ups,
        presenter_follow_up_total=presenter_follow_up_total,
        presenter_follow_up_used=presenter_follow_up_used,
        knowledge_gap_untouched=[
            KnowledgeGapUntouchedItem(
                source=item.source,
                location=item.location,
                topic_label=item.topic_label,
                summary=item.summary,
                excerpt=item.excerpt,
                severity=item.severity,
                suggested_action=item.suggested_action,
                max_similarity=item.max_similarity,
            )
            for item in knowledge_gaps.untouched_topics
        ],
        knowledge_gap_uncovered=[
            KnowledgeGapUncoveredItem(
                question_id=item.question_id,
                question_text=item.question_text,
                votes=item.votes,
                severity=item.severity,
                max_similarity=item.max_similarity,
            )
            for item in knowledge_gaps.uncovered_questions
        ],
        knowledge_gap_summary=KnowledgeGapSummary(
            explanation=knowledge_gaps.explanation,
            total_questions=knowledge_gaps.total_questions,
            questions_with_gaps=knowledge_gaps.questions_with_gaps,
            coverage_rate=knowledge_gaps.coverage_rate,
            untouched_count=len(knowledge_gaps.untouched_topics),
            uncovered_count=len(knowledge_gaps.uncovered_questions),
            uncovered_clusters=[
                KnowledgeGapUncoveredCluster(
                    topic=cluster.topic,
                    question_ids=cluster.question_ids,
                    sample_questions=cluster.sample_questions,
                    total_votes=cluster.total_votes,
                    severity=cluster.severity,
                    suggested_action=cluster.suggested_action,
                )
                for cluster in knowledge_gaps.uncovered_clusters
            ],
        ),
        topic_group_confidences=topic_group_confidences,
    )


def enforce_rate_limit(room_id: str, request: Request) -> None:
    """
    Enforce per-IP, per-room rate limiting.
    """
    ip = _get_client_ip(request)
    key = (room_id, ip)
    now = time.time()

    timestamps = rate_limit_store[key]
    rate_limit_store[key] = [
        ts for ts in timestamps if now - ts <= RATE_LIMIT_WINDOW_SECONDS
    ]

    if len(rate_limit_store[key]) >= RATE_LIMIT_MAX_QUESTIONS:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded: max 10 questions per hour for this room from your IP.",
        )

    rate_limit_store[key].append(now)


def _propagate_answer_to_similar(
    db: Session,
    room_id: str,
    answered_question_id: str,
    answer: str,
    answered_by: AnswerSource,
) -> int:
    """
    Find and update all similar pending questions with the same answer.
    
    Returns:
        Number of questions updated.
    """
    if not DUPLICATE_DETECTION_ENABLED:
        return 0
    
    # Get the answered question's text
    answered_q = db.query(Question).filter_by(id=answered_question_id).first()
    if not answered_q:
        return 0
    
    try:
        # Find similar pending questions
        similar = vector_store.find_similar_questions(
            room_id=room_id,
            question_text=answered_q.question_text,
            exclude_id=answered_question_id,
            similarity_threshold=SIMILARITY_THRESHOLD,
        )
        
        updated_count = 0
        for sim in similar:
            if sim["status"] == "pending":
                if not _is_verified_duplicate(
                    answered_q.question_text,
                    sim.get("question_text", ""),
                    float(sim.get("similarity", 0.0)),
                ):
                    continue

                similar_q = db.query(Question).filter_by(id=sim["question_id"]).first()
                if similar_q and similar_q.status == QuestionStatus.PENDING:
                    similar_q.status = QuestionStatus.ANSWERED
                    similar_q.answer = answer
                    similar_q.answered_by = answered_by
                    similar_q.similar_to_id = answered_question_id
                    db.add(similar_q)
                    
                    # Update in vector store too
                    vector_store.update_question_status(
                        room_id=room_id,
                        question_id=sim["question_id"],
                        status="answered",
                        answer=answer,
                    )
                    
                    updated_count += 1
                    logger.info(
                        "Auto-answered similar question %s (similar to %s, similarity: %.2f)",
                        sim["question_id"],
                        answered_question_id,
                        sim["similarity"],
                    )
        
        if updated_count > 0:
            db.commit()
            
        return updated_count
        
    except Exception as e:
        logger.warning("Error propagating answer to similar questions: %s", e)
        return 0


def _resolve_attendee_session(
    room_id: str,
    session_id: str | None,
    db: Session,
) -> AttendeeSession | None:
    if not session_id:
        return None
    session = (
        db.query(AttendeeSession)
        .filter_by(id=session_id, room_id=room_id)
        .first()
    )
    if not session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Attendee session not found",
        )
    session.last_seen_at = datetime.utcnow()
    db.add(session)
    return session


@router.post("/rooms/{room_id}/questions", response_model=QuestionCreateResponse)
def create_question(
    room_id: str,
    payload: QuestionCreateRequest,
    request: Request,
    x_attendee_session_id: str | None = Header(default=None, alias="X-Attendee-Session-Id"),
    db: Session = Depends(get_db),
) -> QuestionCreateResponse:
    """
    Create a new question in the specified room.
    
    If duplicate detection is enabled and a similar answered question exists,
    the new question will be automatically answered with the same answer.
    """
    enforce_rate_limit(room_id, request)

    session_id = x_attendee_session_id or payload.attendee_session_id
    attendee_session = _resolve_attendee_session(room_id, session_id, db)
    author_name = payload.author_name
    if attendee_session:
        if not author_name:
            author_name = attendee_session.display_name
        db.commit()
    
    is_duplicate = False
    similar_to_id = None
    auto_answered = False
    initial_status = QuestionStatus.PENDING
    answer = None
    answered_by = None
    
    # Check for similar questions before creating
    if DUPLICATE_DETECTION_ENABLED:
        try:
            similar = vector_store.find_similar_questions(
                room_id=room_id,
                question_text=payload.question_text,
                similarity_threshold=SIMILARITY_THRESHOLD,
                n_results=3,
            )
            
            if similar:
                # Find the best match that's already answered
                for sim in similar:
                    if not _is_verified_duplicate(
                        payload.question_text,
                        sim.get("question_text", ""),
                        float(sim.get("similarity", 0.0)),
                    ):
                        continue

                    if sim["status"] == "answered" and sim.get("answer"):
                        is_duplicate = True
                        similar_to_id = sim["question_id"]
                        auto_answered = True
                        initial_status = QuestionStatus.ANSWERED
                        answer = sim["answer"]
                        answered_by = AnswerSource.AI  # Mark as AI since it's auto-copied
                        logger.info(
                            "New question matched existing answered question %s (similarity: %.2f)",
                            sim["question_id"],
                            sim["similarity"],
                        )
                        break
                
                # If no answered match, link to most similar pending question
                if not is_duplicate:
                    pending_verified_match = next(
                        (
                            sim for sim in similar
                            if sim["status"] == "pending"
                            and _is_verified_duplicate(
                                payload.question_text,
                                sim.get("question_text", ""),
                                float(sim.get("similarity", 0.0)),
                            )
                        ),
                        None,
                    )
                    if pending_verified_match:
                        is_duplicate = True
                        similar_to_id = pending_verified_match["question_id"]
                        logger.info(
                            "New question linked to similar pending question %s (similarity: %.2f)",
                            pending_verified_match["question_id"],
                            pending_verified_match["similarity"],
                        )
        except Exception as e:
            logger.warning("Error checking for similar questions: %s", e)
    
    # Create the question
    question = Question(
        room_id=room_id,
        question_text=payload.question_text,
        author_name=author_name,
        status=initial_status,
        answer=answer,
        answered_by=answered_by,
        similar_to_id=similar_to_id,
        attendee_session_id=attendee_session.id if attendee_session else None,
    )
    db.add(question)
    db.commit()
    db.refresh(question)
    
    # Store question embedding for future similarity checks
    if DUPLICATE_DETECTION_ENABLED:
        try:
            vector_store.add_question_embedding(
                room_id=room_id,
                question_id=question.id,
                question_text=payload.question_text,
                status=question.status.value,
                answer=answer,
            )
        except Exception as e:
            logger.warning("Error storing question embedding: %s", e)

    return QuestionCreateResponse(
        question_id=question.id,
        status=question.status.value,
        is_duplicate=is_duplicate,
        similar_to_id=similar_to_id,
        auto_answered=auto_answered,
    )


@router.get("/rooms/{room_id}/questions", response_model=list[QuestionItem])
def list_questions(
    room_id: str,
    db: Session = Depends(get_db),
) -> list[QuestionItem]:
    """
    List all questions for a room ordered by votes (desc) then created_at.
    """
    questions = (
        db.query(Question)
        .filter_by(room_id=room_id)
        .order_by(Question.votes.desc(), Question.created_at.asc())
        .all()
    )

    return [
        QuestionItem(
            question_id=q.id,
            question_text=q.question_text,
            author_name=q.author_name,
            status=q.status,
            answer=q.answer,
            answered_by=q.answered_by,
            created_at=q.created_at,
            votes=q.votes,
            similar_to_id=q.similar_to_id,
        )
        for q in questions
    ]


@router.get("/rooms/{room_id}/questions/grouped-by-topic", response_model=list[TopicQuestionGroupListItem])
def list_questions_grouped_by_topic(
    room_id: str,
    db: Session = Depends(get_db),
) -> list[TopicQuestionGroupListItem]:
    """
    List room questions grouped by high-confidence topic labels.
    Designed for the main questions page "Group by topics" view.
    """
    questions = (
        db.query(Question)
        .filter_by(room_id=room_id)
        .order_by(Question.votes.desc(), Question.created_at.asc())
        .all()
    )
    return _build_topic_group_list_items(questions=questions, db=db, room_id=room_id)


@router.get("/rooms/{room_id}/feedback-report", response_model=FeedbackReportResponse)
def get_feedback_report(
    room_id: str,
    db: Session = Depends(get_db),
) -> FeedbackReportResponse:
    """
    Build a feedback report from questions asked in a room.
    """
    return _build_feedback_report(room_id=room_id, db=db)


@router.get("/rooms/{room_id}/feedback-report/download")
def download_feedback_report(
    room_id: str,
    format: Literal["csv", "json"] = "csv",
    db: Session = Depends(get_db),
):
    """
    Download room feedback report as CSV or JSON.
    """
    report = _build_feedback_report(room_id=room_id, db=db)
    filename_base = f"feedback_report_{room_id}_{report.generated_at.strftime('%Y%m%d_%H%M%S')}"

    if format == "json":
        json_bytes = json.dumps(report.model_dump(mode="json"), indent=2).encode("utf-8")
        return StreamingResponse(
            io.BytesIO(json_bytes),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{filename_base}.json"'},
        )

    csv_buffer = io.StringIO()
    writer = csv.writer(csv_buffer)
    writer.writerow(["section", "key", "value"])
    writer.writerow(["summary", "total_questions", report.total_questions])
    writer.writerow(["summary", "answered_questions", report.answered_questions])
    writer.writerow(["summary", "pending_questions", report.pending_questions])
    writer.writerow(["summary", "answered_rate", report.answered_rate])
    writer.writerow(["summary", "pending_rate", report.pending_rate])
    writer.writerow(["summary", "has_presentation_context", report.has_presentation_context])
    writer.writerow(["summary", "has_recording_context", report.has_recording_context])
    writer.writerow(["summary", "presentation_files", "; ".join(report.presentation_files)])
    writer.writerow(["summary", "common_topics", "; ".join(report.common_topics)])
    writer.writerow(
        ["summary", "topic_groups", "; ".join([g.topic for g in report.topic_groups])]
    )
    writer.writerow(["summary", "context_focus_areas", "; ".join(report.context_focus_areas)])
    if report.context_feedback_summary:
        writer.writerow(["summary", "context_feedback_summary", report.context_feedback_summary])
    writer.writerow(
        ["summary", "presentation_improvement_tips", "; ".join(report.presentation_improvement_tips)]
    )

    for idx, item in enumerate(report.top_voted_questions, start=1):
        writer.writerow([f"top_voted_{idx}", "question_text", item.question_text])
        writer.writerow([f"top_voted_{idx}", "votes", item.votes])
        writer.writerow([f"top_voted_{idx}", "status", item.status])

    for idx, item in enumerate(report.top_pending_questions, start=1):
        writer.writerow([f"top_pending_{idx}", "question_text", item.question_text])
        writer.writerow([f"top_pending_{idx}", "votes", item.votes])
        writer.writerow([f"top_pending_{idx}", "status", item.status])

    for idx, group in enumerate(report.topic_groups, start=1):
        writer.writerow([f"topic_group_{idx}", "topic", group.topic])
        writer.writerow([f"topic_group_{idx}", "question_count", group.question_count])
        writer.writerow([f"topic_group_{idx}", "total_votes", group.total_votes])

    writer.writerow(["summary", "presenter_follow_up_total", report.presenter_follow_up_total])
    writer.writerow(["summary", "presenter_follow_up_used", report.presenter_follow_up_used])
    for q_idx, bundle in enumerate(report.presenter_follow_ups, start=1):
        section = f"presenter_follow_ups_{q_idx}"
        writer.writerow([section, "question_text", bundle.question_text])
        writer.writerow([section, "votes", bundle.votes])
        writer.writerow([section, "status", bundle.status])
        for f_idx, item in enumerate(bundle.follow_ups, start=1):
            writer.writerow([section, f"follow_up_{f_idx}", item.text])
            writer.writerow([section, f"follow_up_{f_idx}_used", item.used])

    for idx, conf in enumerate(report.topic_group_confidences, start=1):
        section = f"topic_group_confidence_{idx}"
        writer.writerow([section, "topic", conf.topic])
        writer.writerow([section, "confidence", conf.confidence])
        writer.writerow([section, "question_count", conf.question_count])

    summary = report.knowledge_gap_summary
    writer.writerow(["knowledge_gap_summary", "explanation", summary.explanation])
    writer.writerow(["knowledge_gap_summary", "total_questions", summary.total_questions])
    writer.writerow(["knowledge_gap_summary", "questions_with_gaps", summary.questions_with_gaps])
    writer.writerow(["knowledge_gap_summary", "coverage_rate", summary.coverage_rate])
    writer.writerow(["knowledge_gap_summary", "untouched_count", summary.untouched_count])
    writer.writerow(["knowledge_gap_summary", "uncovered_count", summary.uncovered_count])

    for idx, cluster in enumerate(report.knowledge_gap_summary.uncovered_clusters, start=1):
        section = f"knowledge_gap_uncovered_cluster_{idx}"
        writer.writerow([section, "topic", cluster.topic])
        writer.writerow([section, "severity", cluster.severity])
        writer.writerow([section, "question_count", len(cluster.question_ids)])
        writer.writerow([section, "total_votes", cluster.total_votes])
        writer.writerow([section, "sample_questions", "; ".join(cluster.sample_questions)])
        writer.writerow([section, "suggested_action", cluster.suggested_action])

    for idx, item in enumerate(report.knowledge_gap_uncovered, start=1):
        section = f"knowledge_gap_uncovered_{idx}"
        writer.writerow([section, "question_text", item.question_text])
        writer.writerow([section, "votes", item.votes])
        writer.writerow([section, "severity", item.severity])
        writer.writerow([section, "max_similarity", item.max_similarity])

    for idx, item in enumerate(report.knowledge_gap_untouched, start=1):
        section = f"knowledge_gap_untouched_{idx}"
        writer.writerow([section, "source", item.source])
        writer.writerow([section, "location", item.location])
        writer.writerow([section, "topic_label", item.topic_label])
        writer.writerow([section, "summary", item.summary])
        writer.writerow([section, "excerpt", item.excerpt])
        writer.writerow([section, "severity", item.severity])
        writer.writerow([section, "suggested_action", item.suggested_action])
        writer.writerow([section, "max_similarity", item.max_similarity])

    return StreamingResponse(
        io.BytesIO(csv_buffer.getvalue().encode("utf-8")),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename_base}.csv"'},
    )


@router.post("/questions/{question_id}/vote")
def vote_question(
    question_id: str,
    request: Request,
    x_attendee_session_id: str | None = Header(default=None, alias="X-Attendee-Session-Id"),
    db: Session = Depends(get_db),
) -> dict:
    """
    Upvote a question, one vote per fingerprint.
    """
    question = db.query(Question).filter_by(id=question_id).first()
    if not question:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Question not found",
        )

    ip = _get_client_ip(request)
    user_agent = request.headers.get("user-agent", "")
    fingerprint_source = f"{ip}|{user_agent}|{question_id}"
    fingerprint = hashlib.sha256(fingerprint_source.encode("utf-8")).hexdigest()

    existing_vote = (
        db.query(Vote)
        .filter_by(question_id=question_id, voter_fingerprint=fingerprint)
        .first()
    )
    if existing_vote:
        return {"status": "ok", "message": "Already voted"}

    attendee_session = None
    if x_attendee_session_id:
        attendee_session = _resolve_attendee_session(
            question.room_id,
            x_attendee_session_id,
            db,
        )
        db.commit()

    vote = Vote(
        question_id=question_id,
        voter_fingerprint=fingerprint,
        attendee_session_id=attendee_session.id if attendee_session else None,
    )
    question.votes += 1

    db.add(vote)
    db.add(question)
    db.commit()

    return {"status": "ok", "votes": question.votes}


@router.put("/questions/{question_id}/status")
def update_question_status(
    question_id: str,
    payload: QuestionStatusUpdateRequest,
    x_creator_token: str = Header(..., alias="X-Creator-Token"),
    db: Session = Depends(get_db),
) -> dict:
    """
    Mark a question as answered (creator only).
    Also propagates the answer to similar pending questions.
    """
    question = db.query(Question).filter_by(id=question_id).first()
    if not question:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Question not found",
        )

    verify_creator(question.room_id, x_creator_token, db)

    question.status = payload.status
    similar_updated = 0
    
    if payload.status == QuestionStatus.ANSWERED and payload.answer:
        question.answer = payload.answer
        question.answered_by = AnswerSource.HUMAN
        
        # Update in vector store
        if DUPLICATE_DETECTION_ENABLED:
            try:
                vector_store.update_question_status(
                    room_id=question.room_id,
                    question_id=question_id,
                    status="answered",
                    answer=payload.answer,
                )
            except Exception as e:
                logger.warning("Error updating question in vector store: %s", e)
        
        db.add(question)
        db.commit()
        
        # Propagate answer to similar questions
        similar_updated = _propagate_answer_to_similar(
            db=db,
            room_id=question.room_id,
            answered_question_id=question_id,
            answer=payload.answer,
            answered_by=AnswerSource.HUMAN,
        )
    else:
        db.add(question)
        db.commit()

    return {
        "status": "ok",
        "similar_questions_updated": similar_updated,
    }


@router.post("/questions/{question_id}/auto-answer")
@router.post("/questions/{question_id}/trigger_ai")  # Alias for frontend compatibility
def auto_answer_question(
    question_id: str,
    x_creator_token: str = Header(..., alias="X-Creator-Token"),
    db: Session = Depends(get_db),
) -> dict:
    """
    Trigger manual AI answer for a question (creator only).
    Also propagates the answer to similar pending questions.
    """
    question = db.query(Question).filter_by(id=question_id).first()
    if not question:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Question not found",
        )

    verify_creator(question.room_id, x_creator_token, db)

    if question.status == QuestionStatus.ANSWERED:
        return {"status": "already_answered", "answer": question.answer}

    answer, confidence = llm_service.answer_with_rag(
        room_id=question.room_id,
        question=question.question_text,
    )

    similar_updated = 0
    
    if confidence >= 0.1:
        question.status = QuestionStatus.ANSWERED
        question.answer = answer
        question.answered_by = AnswerSource.AI
        
        # Update in vector store
        if DUPLICATE_DETECTION_ENABLED:
            try:
                vector_store.update_question_status(
                    room_id=question.room_id,
                    question_id=question_id,
                    status="answered",
                    answer=answer,
                )
            except Exception as e:
                logger.warning("Error updating question in vector store: %s", e)
        
        db.add(question)
        db.commit()
        
        # Propagate answer to similar questions
        similar_updated = _propagate_answer_to_similar(
            db=db,
            room_id=question.room_id,
            answered_question_id=question_id,
            answer=answer,
            answered_by=AnswerSource.AI,
        )
        
        return {
            "status": "answered",
            "answer": answer,
            "confidence": confidence,
            "similar_questions_updated": similar_updated,
        }

    return {
        "status": "low_confidence",
        "answer": answer,
        "confidence": confidence,
    }


class MarkAnsweredRequest(BaseModel):
    """Request model for marking a question as answered."""
    answer: str | None = None


class SimilarityCheckRequest(BaseModel):
    """Request model for checking question similarity."""
    question_text: str


class FollowUpItem(BaseModel):
    """A single saved presenter follow-up question."""

    id: str
    text: str
    used: bool
    created_at: datetime


class FollowUpSuggestionsResponse(BaseModel):
    """Response model for presenter follow-up question suggestions."""

    question_id: str
    question_text: str
    answer: str | None
    follow_ups: list[FollowUpItem]
    generated_at: datetime


class FollowUpUseResponse(BaseModel):
    """Response model for marking a follow-up as used."""

    follow_up_id: str
    question_id: str
    used: bool


class QuestionFollowUpsReportItem(BaseModel):
    """Follow-up bundle attached to a question for the feedback report."""

    question_id: str
    question_text: str
    votes: int
    status: QuestionStatus
    follow_ups: list[FollowUpItem]


@router.post("/questions/{question_id}/mark_answered")
def mark_question_answered(
    question_id: str,
    payload: MarkAnsweredRequest = None,
    x_creator_token: str = Header(..., alias="X-Creator-Token"),
    db: Session = Depends(get_db),
) -> dict:
    """
    Mark a question as answered (creator only).
    This is an alias for PUT /questions/{id}/status for frontend compatibility.
    """
    question = db.query(Question).filter_by(id=question_id).first()
    if not question:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Question not found",
        )

    verify_creator(question.room_id, x_creator_token, db)

    question.status = QuestionStatus.ANSWERED
    similar_updated = 0
    
    answer_text = payload.answer if payload and payload.answer else None
    
    if answer_text:
        question.answer = answer_text
        question.answered_by = AnswerSource.HUMAN
        
        # Update in vector store
        if DUPLICATE_DETECTION_ENABLED:
            try:
                vector_store.update_question_status(
                    room_id=question.room_id,
                    question_id=question_id,
                    status="answered",
                    answer=answer_text,
                )
            except Exception as e:
                logger.warning("Error updating question in vector store: %s", e)
        
        db.add(question)
        db.commit()
        
        # Propagate answer to similar questions
        similar_updated = _propagate_answer_to_similar(
            db=db,
            room_id=question.room_id,
            answered_question_id=question_id,
            answer=answer_text,
            answered_by=AnswerSource.HUMAN,
        )
    else:
        db.add(question)
        db.commit()

    return {
        "status": "ok",
        "similar_questions_updated": similar_updated,
    }


@router.post("/rooms/{room_id}/questions/check_similar")
def check_similar_questions(
    room_id: str,
    payload: SimilarityCheckRequest,
    db: Session = Depends(get_db),
) -> dict:
    """
    Debug endpoint: Check for similar questions without creating a new one.
    Returns similarity scores for existing questions.
    """
    if not DUPLICATE_DETECTION_ENABLED:
        return {"enabled": False, "similar": [], "message": "Duplicate detection is disabled"}
    
    try:
        similar = vector_store.find_similar_questions(
            room_id=room_id,
            question_text=payload.question_text,
            similarity_threshold=0.0,  # Return all with any similarity
            n_results=10,
        )
        
        # Add threshold info
        return {
            "enabled": True,
            "threshold": SIMILARITY_THRESHOLD,
            "query": payload.question_text,
            "similar": similar,
            "would_match": [s for s in similar if s["similarity"] >= SIMILARITY_THRESHOLD],
        }
    except Exception as e:
        logger.error("Error checking similar questions: %s", e)
        return {
            "enabled": True,
            "error": str(e),
            "similar": [],
        }


@router.post(
    "/questions/{question_id}/follow-ups",
    response_model=FollowUpSuggestionsResponse,
)
def suggest_follow_ups(
    question_id: str,
    x_creator_token: str = Header(..., alias="X-Creator-Token"),
    db: Session = Depends(get_db),
) -> FollowUpSuggestionsResponse:
    """
    Suggest follow-up questions a presenter should be ready to answer next.

    Uses the original audience question, its existing answer (if any), and
    available room context (PDF / transcript) to generate grounded suggestions.
    Creator-only since this is a presenter-facing tool.
    """
    question = db.query(Question).filter_by(id=question_id).first()
    if not question:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Question not found",
        )

    verify_creator(question.room_id, x_creator_token, db)

    if not llm_service or not getattr(llm_service, "client", None):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI service is not configured.",
        )

    try:
        suggestions = llm_service.suggest_follow_up_questions(
            room_id=question.room_id,
            question=question.question_text,
            answer=question.answer,
        )
    except Exception as exc:
        logger.exception("Failed to generate follow-up suggestions: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to generate follow-up suggestions.",
        )

    # Replace the prior set so the latest suggestions are the source of truth.
    db.query(PresenterFollowUp).filter_by(question_id=question.id).delete()

    saved_items: list[PresenterFollowUp] = []
    for text in suggestions:
        item = PresenterFollowUp(
            question_id=question.id,
            room_id=question.room_id,
            text=text,
            used=False,
        )
        db.add(item)
        saved_items.append(item)

    db.commit()
    for item in saved_items:
        db.refresh(item)

    return FollowUpSuggestionsResponse(
        question_id=question.id,
        question_text=question.question_text,
        answer=question.answer,
        follow_ups=[
            FollowUpItem(
                id=item.id,
                text=item.text,
                used=item.used,
                created_at=item.created_at,
            )
            for item in saved_items
        ],
        generated_at=datetime.utcnow(),
    )


@router.post(
    "/questions/follow-ups/{follow_up_id}/use",
    response_model=FollowUpUseResponse,
)
def mark_follow_up_used(
    follow_up_id: str,
    x_creator_token: str = Header(..., alias="X-Creator-Token"),
    db: Session = Depends(get_db),
) -> FollowUpUseResponse:
    """
    Mark a saved follow-up as "used" by the presenter.

    Recorded so the feedback report can highlight which suggestions
    actually influenced the live session.
    """
    follow_up = db.query(PresenterFollowUp).filter_by(id=follow_up_id).first()
    if not follow_up:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Follow-up not found",
        )

    verify_creator(follow_up.room_id, x_creator_token, db)

    if not follow_up.used:
        follow_up.used = True
        db.add(follow_up)
        db.commit()
        db.refresh(follow_up)

    return FollowUpUseResponse(
        follow_up_id=follow_up.id,
        question_id=follow_up.question_id,
        used=follow_up.used,
    )


@router.get(
    "/questions/{question_id}/follow-ups",
    response_model=FollowUpSuggestionsResponse,
)
def list_follow_ups(
    question_id: str,
    x_creator_token: str = Header(..., alias="X-Creator-Token"),
    db: Session = Depends(get_db),
) -> FollowUpSuggestionsResponse:
    """
    List saved follow-up suggestions for a question (creator only).
    """
    question = db.query(Question).filter_by(id=question_id).first()
    if not question:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Question not found",
        )

    verify_creator(question.room_id, x_creator_token, db)

    items = (
        db.query(PresenterFollowUp)
        .filter_by(question_id=question_id)
        .order_by(PresenterFollowUp.created_at.asc())
        .all()
    )

    return FollowUpSuggestionsResponse(
        question_id=question.id,
        question_text=question.question_text,
        answer=question.answer,
        follow_ups=[
            FollowUpItem(
                id=item.id,
                text=item.text,
                used=item.used,
                created_at=item.created_at,
            )
            for item in items
        ],
        generated_at=datetime.utcnow(),
    )
