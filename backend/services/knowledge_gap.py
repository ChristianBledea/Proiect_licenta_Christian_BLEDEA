"""
Knowledge-gap detection.

Cross-references audience questions against the document/transcript chunks
already embedded for a room and surfaces two complementary gaps:

- untouched_topics: doc/transcript chunks whose nearest question is far away
  (audience never asked about this material).
- uncovered_questions: questions whose nearest doc/transcript chunk is far
  away (audience asked about something not in the deck).

All similarity work is done locally on already-stored embeddings, so this
adds no API calls.

Each item also carries a categorical `severity` and `suggested_action` to make
the report immediately actionable, and uncovered questions are additionally
clustered by shared keywords so the presenter sees a few topical buckets
instead of many lookalike rows.
"""

from __future__ import annotations

import logging
import math
import os
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from models import Question
from services.text_utils import extract_topic_terms, normalize_topic_label
from services.vector_store import vector_store

logger = logging.getLogger(__name__)

UNCOVERED_SIMILARITY_THRESHOLD = float(os.getenv("UNCOVERED_SIMILARITY_THRESHOLD", "0.45"))
UNTOUCHED_SIMILARITY_THRESHOLD = float(os.getenv("UNTOUCHED_SIMILARITY_THRESHOLD", "0.55"))
MAX_UNTOUCHED = 10
MAX_UNCOVERED = 10
MAX_UNCOVERED_CLUSTERS = 6

EXPLANATION = (
    "Knowledge gaps cross-reference your deck and transcript with the questions "
    "the audience asked. 'Uncovered' means the audience asked about something "
    "your materials don't address; 'untouched' means a section of your materials "
    "that nobody asked about (so it may be unclear, skipped, or low-value)."
)

SEVERITY_HIGH_THRESHOLD = 0.25
SEVERITY_MEDIUM_THRESHOLD = 0.35


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class UntouchedTopic:
    """A doc/transcript chunk that no question is close to."""

    source: str            # "pdf" | "transcript"
    location: str          # e.g. "document page 4" or "transcript segment 12"
    topic_label: str       # short human-readable label
    summary: str           # short teaser (~30 words / first sentence)
    excerpt: str           # longer readable snippet (~80 words / first sentences)
    severity: str          # "high" | "medium" | "low"
    suggested_action: str
    max_similarity: float


@dataclass
class UncoveredQuestion:
    """A single question whose nearest doc/transcript chunk is far away."""

    question_id: str
    question_text: str
    votes: int
    severity: str
    max_similarity: float


@dataclass
class UncoveredCluster:
    """A topical cluster of uncovered questions, surfaced together."""

    topic: str
    question_ids: list[str]
    sample_questions: list[str]
    total_votes: int
    severity: str
    suggested_action: str


@dataclass
class KnowledgeGapReport:
    untouched_topics: list[UntouchedTopic] = field(default_factory=list)
    uncovered_questions: list[UncoveredQuestion] = field(default_factory=list)
    uncovered_clusters: list[UncoveredCluster] = field(default_factory=list)
    total_questions: int = 0
    questions_with_gaps: int = 0
    coverage_rate: float = 1.0
    explanation: str = EXPLANATION


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def detect_knowledge_gaps(
    room_id: str,
    questions: list[Question],
) -> KnowledgeGapReport:
    if not vector_store.collection_exists(room_id):
        return KnowledgeGapReport()

    doc_data = _fetch_collection_dump(vector_store._get_collection(room_id))
    if not doc_data:
        return KnowledgeGapReport()

    doc_embeddings: list[list[float] | None] = doc_data["embeddings"]
    doc_documents: list[str] = doc_data["documents"]
    doc_metadatas: list[dict] = doc_data["metadatas"]

    if not doc_embeddings:
        return KnowledgeGapReport()

    q_data = _fetch_collection_dump(
        vector_store._get_questions_collection(room_id)
    )
    raw_q_embeddings: list[list[float] | None] = q_data["embeddings"] if q_data else []
    raw_q_ids: list[str] = q_data["ids"] if q_data else []

    questions_by_id = {q.id: q for q in questions}

    # Drop stored embeddings whose question no longer exists in this room so
    # stale vectors can't mask an untouched section or shift coverage.
    q_ids: list[str] = []
    q_embeddings: list[list[float]] = []
    for qid, qe in zip(raw_q_ids, raw_q_embeddings):
        if qe is None or qid not in questions_by_id:
            continue
        q_ids.append(qid)
        q_embeddings.append(qe)

    untouched: list[UntouchedTopic] = []
    if q_embeddings:
        # A page/segment counts as touched if ANY of its chunks is close to
        # any question, so aggregate the best similarity per location instead
        # of judging only the first chunk stored for it.
        by_location: dict[str, dict] = {}
        for chunk_emb, chunk_doc, chunk_meta in zip(doc_embeddings, doc_documents, doc_metadatas):
            if chunk_emb is None:
                continue
            source = (chunk_meta or {}).get("source", "pdf")
            if source == "transcript":
                location = f"transcript segment {(chunk_meta or {}).get('chunk_index', '?')}"
            else:
                location = f"document page {(chunk_meta or {}).get('page_number', '?')}"

            max_sim = 0.0
            for qe in q_embeddings:
                sim = _cosine(chunk_emb, qe)
                if sim > max_sim:
                    max_sim = sim

            entry = by_location.get(location)
            if entry is None:
                by_location[location] = {
                    "source": source,
                    "text": chunk_doc or "",
                    "max_sim": max_sim,
                }
            elif max_sim > entry["max_sim"]:
                entry["max_sim"] = max_sim

        for location, entry in by_location.items():
            max_sim = entry["max_sim"]
            if max_sim >= UNTOUCHED_SIMILARITY_THRESHOLD:
                continue
            chunk_doc = entry["text"]
            summary = _summarize_chunk(chunk_doc, max_words=30)
            excerpt = _excerpt_chunk(chunk_doc, max_words=80)
            topic_label = (
                _label_chunk(chunk_doc)
                or summary[:30]
                or "Untitled section"
            )
            severity = _classify_severity(max_sim)
            untouched.append(
                UntouchedTopic(
                    source=entry["source"],
                    location=location,
                    topic_label=topic_label,
                    summary=summary,
                    excerpt=excerpt,
                    severity=severity,
                    suggested_action=_untouched_action(severity),
                    max_similarity=round(max_sim, 3),
                )
            )

    uncovered: list[UncoveredQuestion] = []
    if q_embeddings and questions_by_id:
        for qid, qe in zip(q_ids, q_embeddings):
            if qe is None:
                continue
            question = questions_by_id.get(qid)
            if not question:
                continue

            max_sim = 0.0
            for de in doc_embeddings:
                if de is None:
                    continue
                sim = _cosine(qe, de)
                if sim > max_sim:
                    max_sim = sim

            if max_sim < UNCOVERED_SIMILARITY_THRESHOLD:
                uncovered.append(
                    UncoveredQuestion(
                        question_id=question.id,
                        question_text=question.question_text,
                        votes=int(question.votes or 0),
                        severity=_classify_severity(max_sim),
                        max_similarity=round(max_sim, 3),
                    )
                )

    untouched.sort(key=lambda t: t.max_similarity)
    uncovered.sort(key=lambda u: (-u.votes, u.max_similarity))

    uncovered_clusters = _cluster_uncovered_by_keyword(uncovered)

    total_questions = len(questions)
    questions_with_gaps = len(uncovered)
    coverage_rate = (
        round(1.0 - (questions_with_gaps / total_questions), 3)
        if total_questions
        else 1.0
    )

    return KnowledgeGapReport(
        untouched_topics=untouched[:MAX_UNTOUCHED],
        uncovered_questions=uncovered[:MAX_UNCOVERED],
        uncovered_clusters=uncovered_clusters[:MAX_UNCOVERED_CLUSTERS],
        total_questions=total_questions,
        questions_with_gaps=questions_with_gaps,
        coverage_rate=coverage_rate,
    )


# ---------------------------------------------------------------------------
# Severity & suggested actions
# ---------------------------------------------------------------------------


def _classify_severity(max_sim: float) -> str:
    if max_sim < SEVERITY_HIGH_THRESHOLD:
        return "high"
    if max_sim < SEVERITY_MEDIUM_THRESHOLD:
        return "medium"
    return "low"


def _uncovered_action(severity: str) -> str:
    if severity == "high":
        return "Add a dedicated slide that directly answers this question."
    if severity == "medium":
        return "Mention this aspect briefly in the most relevant slide."
    return "Consider noting this nuance during Q&A or in speaker notes."


def _untouched_action(severity: str) -> str:
    if severity == "high":
        return "This section had no audience engagement. Consider trimming, rewriting, or making the takeaway clearer."
    if severity == "medium":
        return "Light engagement here. Tighten the messaging or add a concrete example."
    return "Audience interest is mild. A short anecdote or call-back could lift it."


# ---------------------------------------------------------------------------
# Clustering uncovered questions by keyword (lightweight)
# ---------------------------------------------------------------------------


def _cluster_uncovered_by_keyword(
    items: list[UncoveredQuestion],
) -> list[UncoveredCluster]:
    """
    Group uncovered questions by repeated meaningful terms.

    Keeps the implementation self-contained (no embeddings, no LLM) so this
    works even when the questions collection is sparse.
    """
    if not items:
        return []

    term_counter: Counter[str] = Counter()
    item_terms: dict[str, set[str]] = {}
    for item in items:
        terms = set(extract_topic_terms(item.question_text))
        item_terms[item.question_id] = terms
        for term in terms:
            term_counter[term] += 1

    repeated_terms = [t for t, c in term_counter.most_common() if c >= 2]

    clusters: list[UncoveredCluster] = []
    assigned: set[str] = set()
    for term in repeated_terms:
        bucket = [
            item for item in items
            if item.question_id not in assigned
            and term in item_terms.get(item.question_id, set())
        ]
        if len(bucket) < 2:
            continue
        bucket.sort(key=lambda i: (-i.votes, i.max_similarity))
        topic = normalize_topic_label(term) or term.title()
        worst_severity = _aggregate_severity([i.severity for i in bucket])
        clusters.append(
            UncoveredCluster(
                topic=topic,
                question_ids=[i.question_id for i in bucket],
                sample_questions=[i.question_text for i in bucket[:3]],
                total_votes=sum(i.votes for i in bucket),
                severity=worst_severity,
                suggested_action=_uncovered_action(worst_severity),
            )
        )
        assigned.update(i.question_id for i in bucket)

    # Singletons fall through; we don't surface them as clusters because
    # the underlying `uncovered_questions` list still exposes them.
    return clusters


def _aggregate_severity(severities: list[str]) -> str:
    """Take the worst severity from a cluster (high > medium > low)."""
    rank = {"high": 3, "medium": 2, "low": 1}
    if not severities:
        return "low"
    worst = max(severities, key=lambda s: rank.get(s, 0))
    return worst


# ---------------------------------------------------------------------------
# Chunk labeling & helpers
# ---------------------------------------------------------------------------


def _summarize_chunk(text: str, max_words: int = 30) -> str:
    """Short teaser - first sentence, capped to `max_words`."""
    cleaned = re.sub(r"\s+", " ", text or "").strip()
    if not cleaned:
        return ""
    parts = re.split(r"(?<=[.!?])\s+", cleaned, maxsplit=1)
    first = parts[0] if parts else cleaned
    words = first.split()
    if len(words) > max_words:
        return " ".join(words[:max_words]) + "..."
    return first


def _excerpt_chunk(text: str, max_words: int = 80) -> str:
    """
    Longer readable snippet, intended for inline display in the report.

    Pulls the first few sentences (or up to `max_words` words) of the chunk so
    the presenter can see the actual content audience never asked about.
    """
    cleaned = re.sub(r"\s+", " ", text or "").strip()
    if not cleaned:
        return ""
    sentences = re.split(r"(?<=[.!?])\s+", cleaned)
    out_words: list[str] = []
    for sentence in sentences:
        sentence = sentence.strip()
        if not sentence:
            continue
        candidate = out_words + sentence.split()
        if len(candidate) > max_words:
            if not out_words:
                return " ".join(sentence.split()[:max_words]) + "..."
            break
        out_words = candidate
    snippet = " ".join(out_words).strip()
    if not snippet:
        return ""
    if len(cleaned.split()) > len(out_words):
        snippet += "..."
    return snippet


def _label_chunk(text: str) -> str:
    """
    Build a 1-3 word topic label from chunk text by picking the most frequent
    meaningful terms. Falls back to empty string if nothing useful is found.
    """
    if not text:
        return ""
    terms = extract_topic_terms(text)
    if not terms:
        return ""
    counts = Counter(terms)
    top = [t for t, _ in counts.most_common(3)]
    return normalize_topic_label(" ".join(top))


def _fetch_collection_dump(collection) -> dict | None:
    try:
        if collection.count() == 0:
            return None
        data = collection.get(include=["embeddings", "documents", "metadatas"])
    except Exception as exc:
        logger.warning("Could not dump collection: %s", exc)
        return None

    raw_embeddings = data.get("embeddings")
    if raw_embeddings is None:
        embeddings_list: list = []
    else:
        embeddings_list = [
            list(e) if e is not None else None for e in raw_embeddings
        ]

    return {
        "ids": _coerce_iterable(data.get("ids")),
        "embeddings": embeddings_list,
        "documents": _coerce_iterable(data.get("documents")),
        "metadatas": _coerce_iterable(data.get("metadatas")),
    }


def _coerce_iterable(value) -> list:
    if value is None:
        return []
    try:
        return list(value)
    except TypeError:
        return []


def _cosine(a: list[float], b: list[float]) -> float:
    if not a or not b:
        return 0.0
    dot = 0.0
    na = 0.0
    nb = 0.0
    for x, y in zip(a, b):
        dot += x * y
        na += x * x
        nb += y * y
    if na <= 0.0 or nb <= 0.0:
        return 0.0
    return dot / (math.sqrt(na) * math.sqrt(nb))
