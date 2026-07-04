"""
Per-attendee personalized session digest.

Builds a recap around questions the attendee asked and upvoted, with related
deck/transcript snippets and an optional AI-written markdown summary.
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy.orm import Session

from models import AttendeeSession, Question, QuestionStatus, Room, Vote
from services.llm_service import llm_service
from services.text_utils import extract_topic_terms
from services.vector_store import vector_store

logger = logging.getLogger(__name__)


@dataclass
class RelatedSlide:
    location: str
    excerpt: str


@dataclass
class AttendeeQuestionEntry:
    question_id: str
    question_text: str
    status: str
    answer: str | None
    answered_by: str | None
    related_slides: list[RelatedSlide] = field(default_factory=list)
    engagement: str = "asked"  # "asked" | "upvoted"


@dataclass
class AttendeeDigestData:
    session_id: str | None
    attendee_name: str
    room_id: str
    room_title: str
    your_questions: list[AttendeeQuestionEntry]
    questions_you_upvoted: list[AttendeeQuestionEntry]
    related_topics: list[str]
    still_open: list[AttendeeQuestionEntry]
    digest_markdown: str
    generated_at: datetime


def build_attendee_digest_for_session(
    room_id: str,
    session_id: str,
    db: Session,
) -> AttendeeDigestData:
    session = (
        db.query(AttendeeSession)
        .filter_by(id=session_id, room_id=room_id)
        .first()
    )
    if not session:
        raise ValueError("Attendee session not found")

    session.last_seen_at = datetime.utcnow()
    db.add(session)
    db.commit()

    return _build_digest(
        room_id=room_id,
        attendee_name=session.display_name,
        session_id=session.id,
        db=db,
    )


def build_attendee_digest_by_name(
    room_id: str,
    display_name: str,
    db: Session,
) -> AttendeeDigestData:
    """Fallback lookup when the client lost session_id but remembers their name."""
    normalized = display_name.strip()
    if not normalized:
        raise ValueError("Display name is required")

    session = (
        db.query(AttendeeSession)
        .filter(AttendeeSession.room_id == room_id)
        .filter(AttendeeSession.display_name.ilike(normalized))
        .order_by(AttendeeSession.last_seen_at.desc())
        .first()
    )
    if session:
        return _build_digest(
            room_id=room_id,
            attendee_name=session.display_name,
            session_id=session.id,
            db=db,
        )

    return _build_digest_by_author_name(
        room_id=room_id,
        display_name=normalized,
        db=db,
    )


def _build_digest(
    room_id: str,
    attendee_name: str,
    session_id: str,
    db: Session,
) -> AttendeeDigestData:
    room = db.query(Room).filter_by(id=room_id).first()
    if not room:
        raise ValueError("Room not found")

    asked_rows = (
        db.query(Question)
        .filter_by(room_id=room_id, attendee_session_id=session_id)
        .order_by(Question.created_at.asc())
        .all()
    )

    voted_ids = {
        row.question_id
        for row in db.query(Vote)
        .filter_by(attendee_session_id=session_id)
        .all()
    }
    asked_ids = {q.id for q in asked_rows}
    upvote_only_ids = voted_ids - asked_ids

    upvoted_rows: list[Question] = []
    if upvote_only_ids:
        upvoted_rows = (
            db.query(Question)
            .filter(Question.id.in_(upvote_only_ids))
            .order_by(Question.votes.desc(), Question.created_at.asc())
            .all()
        )

    your_questions = [
        _question_to_entry(q, room_id=room_id, engagement="asked", db=db)
        for q in asked_rows
    ]
    upvoted = [
        _question_to_entry(q, room_id=room_id, engagement="upvoted", db=db)
        for q in upvoted_rows
    ]

    related_topics = _extract_attendee_topics(your_questions + upvoted)
    still_open = _collect_still_open(
        room_id=room_id,
        exclude_ids=asked_ids | voted_ids,
        db=db,
    )

    markdown = _generate_digest_markdown(
        room_title=room.title,
        attendee_name=attendee_name,
        your_questions=your_questions,
        upvoted=upvoted,
        related_topics=related_topics,
        still_open=still_open,
        room_id=room_id,
    )

    return AttendeeDigestData(
        session_id=session_id,
        attendee_name=attendee_name,
        room_id=room_id,
        room_title=room.title,
        your_questions=your_questions,
        questions_you_upvoted=upvoted,
        related_topics=related_topics,
        still_open=still_open,
        digest_markdown=markdown,
        generated_at=datetime.utcnow(),
    )


def _build_digest_by_author_name(
    room_id: str,
    display_name: str,
    db: Session,
) -> AttendeeDigestData:
    room = db.query(Room).filter_by(id=room_id).first()
    if not room:
        raise ValueError("Room not found")

    asked_rows = (
        db.query(Question)
        .filter(Question.room_id == room_id)
        .filter(Question.author_name.ilike(display_name))
        .order_by(Question.created_at.asc())
        .all()
    )

    your_questions = [
        _question_to_entry(q, room_id=room_id, engagement="asked", db=db)
        for q in asked_rows
    ]
    related_topics = _extract_attendee_topics(your_questions)
    asked_ids = {q.question_id for q in your_questions}
    still_open = _collect_still_open(
        room_id=room_id,
        exclude_ids=asked_ids,
        db=db,
    )

    markdown = _generate_digest_markdown(
        room_title=room.title,
        attendee_name=display_name,
        your_questions=your_questions,
        upvoted=[],
        related_topics=related_topics,
        still_open=still_open,
        room_id=room_id,
    )

    return AttendeeDigestData(
        session_id=None,
        attendee_name=display_name,
        room_id=room_id,
        room_title=room.title,
        your_questions=your_questions,
        questions_you_upvoted=[],
        related_topics=related_topics,
        still_open=still_open,
        digest_markdown=markdown,
        generated_at=datetime.utcnow(),
    )


def _resolve_answer(question: Question, db: Session) -> tuple[str | None, str | None]:
    if question.answer:
        answered_by = question.answered_by.value if question.answered_by else None
        return question.answer, answered_by

    if question.similar_to_id:
        parent = db.query(Question).filter_by(id=question.similar_to_id).first()
        if parent and parent.answer:
            answered_by = parent.answered_by.value if parent.answered_by else None
            return parent.answer, answered_by

    return None, None


def _question_to_entry(
    question: Question,
    room_id: str,
    engagement: str,
    db: Session,
) -> AttendeeQuestionEntry:
    answer, answered_by = _resolve_answer(question, db)
    status = question.status.value if question.status else QuestionStatus.PENDING.value

    return AttendeeQuestionEntry(
        question_id=question.id,
        question_text=question.question_text,
        status=status,
        answer=answer,
        answered_by=answered_by,
        related_slides=_find_related_slides(room_id, question.question_text),
        engagement=engagement,
    )


def _find_related_slides(room_id: str, question_text: str, n: int = 2) -> list[RelatedSlide]:
    if not vector_store.collection_exists(room_id):
        return []

    try:
        search_result = vector_store.search(
            room_id=room_id,
            query=question_text,
            n_results=n,
        )
    except Exception as exc:
        logger.debug("Related slide lookup failed: %s", exc)
        return []

    documents = search_result.get("documents") or []
    metadatas = search_result.get("metadatas") or []
    slides: list[RelatedSlide] = []

    for doc, meta in zip(documents, metadatas):
        meta = meta or {}
        source = meta.get("source", "pdf")
        if source == "transcript":
            location = f"Transcript segment {meta.get('chunk_index', '?')}"
        else:
            location = f"Document page {meta.get('page_number', '?')}"

        excerpt = _trim_excerpt(doc or "", max_words=40)
        slides.append(RelatedSlide(location=location, excerpt=excerpt))

    return slides


def _trim_excerpt(text: str, max_words: int = 40) -> str:
    cleaned = re.sub(r"\s+", " ", text or "").strip()
    if not cleaned:
        return ""
    words = cleaned.split()
    if len(words) <= max_words:
        return cleaned
    return " ".join(words[:max_words]) + "..."


def _extract_attendee_topics(entries: list[AttendeeQuestionEntry]) -> list[str]:
    counter: Counter[str] = Counter()
    for entry in entries:
        for term in extract_topic_terms(entry.question_text):
            counter[term] += 1
    return [term for term, _ in counter.most_common(5)]


def _collect_still_open(
    room_id: str,
    exclude_ids: set[str],
    db: Session,
    limit: int = 3,
) -> list[AttendeeQuestionEntry]:
    pending = (
        db.query(Question)
        .filter_by(room_id=room_id, status=QuestionStatus.PENDING)
        .order_by(Question.votes.desc(), Question.created_at.asc())
        .all()
    )
    entries: list[AttendeeQuestionEntry] = []
    for q in pending:
        if q.id in exclude_ids:
            continue
        entries.append(
            AttendeeQuestionEntry(
                question_id=q.id,
                question_text=q.question_text,
                status=QuestionStatus.PENDING.value,
                answer=None,
                answered_by=None,
                related_slides=[],
                engagement="still_open",
            )
        )
        if len(entries) >= limit:
            break
    return entries


def _generate_digest_markdown(
    room_title: str,
    attendee_name: str,
    your_questions: list[AttendeeQuestionEntry],
    upvoted: list[AttendeeQuestionEntry],
    related_topics: list[str],
    still_open: list[AttendeeQuestionEntry],
    room_id: str,
) -> str:
    fallback = _build_fallback_digest_markdown(
        room_title=room_title,
        attendee_name=attendee_name,
        your_questions=your_questions,
        upvoted=upvoted,
        related_topics=related_topics,
        still_open=still_open,
    )

    if not llm_service or not llm_service.client:
        return fallback

    if not your_questions and not upvoted:
        return fallback

    ai_markdown = llm_service.generate_attendee_digest(
        room_id=room_id,
        room_title=room_title,
        attendee_name=attendee_name,
        your_questions=your_questions,
        upvoted=upvoted,
        related_topics=related_topics,
        still_open=still_open,
    )
    if ai_markdown and ai_markdown.strip():
        return ai_markdown.strip()
    return fallback


def _build_fallback_digest_markdown(
    room_title: str,
    attendee_name: str,
    your_questions: list[AttendeeQuestionEntry],
    upvoted: list[AttendeeQuestionEntry],
    related_topics: list[str],
    still_open: list[AttendeeQuestionEntry],
) -> str:
    parts: list[str] = []

    parts.append(f"Hi {attendee_name},")
    parts.append("")
    parts.append(f"Thanks for joining **{room_title}**.")
    parts.append("")

    if not your_questions and not upvoted:
        parts.append(
            "We don't have any questions or upvotes linked to your session yet. "
            "Ask a question or upvote one during the session to get a personalized recap here."
        )
        return "\n".join(parts)

    if your_questions:
        parts.append("## Your questions")
        for item in your_questions:
            parts.append(f"### {item.question_text}")
            if item.answer:
                parts.append(item.answer)
            else:
                parts.append("_This question was still open when the recap was generated._")
            if item.related_slides:
                parts.append("")
                parts.append("**Related material:**")
                for slide in item.related_slides:
                    parts.append(f"- {slide.location}: {slide.excerpt}")
            parts.append("")

    if upvoted:
        parts.append("## Questions you upvoted")
        for item in upvoted:
            parts.append(f"- {item.question_text}")
        parts.append("")

    if related_topics:
        parts.append("## Topics you engaged with")
        for topic in related_topics:
            parts.append(f"- {topic.title()}")
        parts.append("")

    if still_open:
        parts.append("## Still open in this session")
        for item in still_open:
            parts.append(f"- {item.question_text}")
        parts.append("")

    return "\n".join(parts).strip()
