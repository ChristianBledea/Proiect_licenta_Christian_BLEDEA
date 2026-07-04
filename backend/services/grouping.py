"""
Topic grouping for audience questions.

Strategy:
1. Canonicalize questions by collapsing similar_to_id duplicates (votes summed
   into the canonical row).
2. Pull stored question embeddings from ChromaDB.
3. Greedy cosine-similarity clustering with running centroids.
4. Label clusters with one batched LLM call (vote-weighted prompt). Falls back
   to a deterministic keyword label if the LLM is unavailable.
5. Cache the final result keyed by a hash of the question state. Cache becomes
   stale automatically when any question is added/edited because the hash
   changes; we keep at most one entry per room.

Falls back to a pure keyword-based grouper when no embeddings are available
(e.g. duplicate detection was disabled when those questions were created).
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass

from sqlalchemy.orm import Session

from models import Question, TopicGroupingCache
from services.llm_service import llm_service
from services.text_utils import (
    extract_topic_candidates,
    extract_topic_terms,
    normalize_topic_label,
)
from services.vector_store import vector_store

logger = logging.getLogger(__name__)

GROUPING_SIMILARITY_THRESHOLD = float(os.getenv("GROUPING_SIMILARITY_THRESHOLD", "0.62"))
MIN_CLUSTER_SIZE = int(os.getenv("GROUPING_MIN_CLUSTER_SIZE", "2"))
MAX_CLUSTERS = int(os.getenv("GROUPING_MAX_CLUSTERS", "8"))

# Bump this when changing clustering behavior so previously cached results
# (which are keyed by question-state hash only) are invalidated automatically.
GROUPING_VERSION = "v2"


@dataclass
class TopicCluster:
    """Result of grouping: a labeled cluster of canonical question ids."""

    label: str
    question_ids: list[str]
    total_votes: int
    confidence: float


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def compute_topic_groups(
    room_id: str,
    questions: list[Question],
    db: Session,
) -> list[TopicCluster]:
    """
    Compute topic groups for a room, using embeddings if available.

    The returned list is ordered by total_votes descending. Question ids in
    each cluster are canonical (duplicates collapsed via similar_to_id);
    consumers should expand to display all linked questions if desired.
    """
    if not questions:
        return []

    canonical, extra_votes = _canonicalize(questions)
    if not canonical:
        return []

    cache_key = _hash_questions(canonical)
    cached = _load_from_cache(db, room_id, cache_key)
    if cached is not None:
        return cached

    embeddings = _fetch_question_embeddings(room_id, [q.id for q in canonical])

    if embeddings:
        clusters = _greedy_cluster(canonical, embeddings)
    else:
        logger.info(
            "No question embeddings available for room %s, using keyword fallback",
            room_id,
        )
        clusters = _keyword_fallback_clusters(canonical)

    # Recover singletons via keyword fallback so questions that share a strong
    # term still group together even when their embeddings were below threshold.
    singletons = [c[0] for c in clusters if len(c) < MIN_CLUSTER_SIZE]
    multi_clusters = [c for c in clusters if len(c) >= MIN_CLUSTER_SIZE]
    if singletons:
        recovered = _keyword_fallback_clusters(singletons)
        if recovered:
            assigned = {q.id for cluster in recovered for q in cluster}
            multi_clusters.extend(recovered)
            singletons = [q for q in singletons if q.id not in assigned]
    if singletons:
        logger.debug(
            "Topic grouping: %d singleton(s) could not be recovered (room %s)",
            len(singletons),
            room_id,
        )

    # Filter tiny clusters (defensive) and cap to MAX_CLUSTERS by aggregated votes
    sized = [c for c in multi_clusters if len(c) >= MIN_CLUSTER_SIZE]
    sized.sort(key=lambda c: -sum((q.votes or 0) + extra_votes.get(q.id, 0) for q in c))
    sized = sized[:MAX_CLUSTERS]

    if not sized:
        return []

    labels = _label_clusters_with_llm(sized)

    results: list[TopicCluster] = []
    for cluster, raw_label in zip(sized, labels):
        total_votes = sum((q.votes or 0) + extra_votes.get(q.id, 0) for q in cluster)
        confidence = _cluster_confidence(cluster, embeddings)
        results.append(
            TopicCluster(
                label=raw_label or "Other Questions",
                question_ids=[q.id for q in cluster],
                total_votes=total_votes,
                confidence=confidence,
            )
        )

    results.sort(key=lambda r: (-r.total_votes, -len(r.question_ids)))
    _save_to_cache(db, room_id, cache_key, results)
    return results


def invalidate_topic_grouping_cache(db: Session, room_id: str) -> None:
    """Drop any cached grouping result for the room (called on content changes)."""
    try:
        db.query(TopicGroupingCache).filter_by(room_id=room_id).delete()
        db.commit()
    except Exception as exc:
        logger.warning("Failed to invalidate topic grouping cache: %s", exc)


# ---------------------------------------------------------------------------
# Canonicalization (duplicate roll-up)
# ---------------------------------------------------------------------------


def _canonicalize(
    questions: list[Question],
) -> tuple[list[Question], dict[str, int]]:
    """
    Drop questions that are linked duplicates; sum their votes onto the canonical row.

    Walks the similar_to_id chain to handle multi-hop links.
    """
    by_id: dict[str, Question] = {q.id: q for q in questions}

    def root_id(start: Question) -> str:
        seen: set[str] = set()
        current = start
        while current.similar_to_id and current.similar_to_id in by_id and current.id not in seen:
            seen.add(current.id)
            current = by_id[current.similar_to_id]
        return current.id

    extra_votes: dict[str, int] = defaultdict(int)
    canonical_ids: set[str] = set()
    for q in questions:
        r = root_id(q)
        canonical_ids.add(r)
        if q.id != r:
            extra_votes[r] += int(q.votes or 0)

    canonical = [by_id[qid] for qid in canonical_ids if qid in by_id]
    return canonical, dict(extra_votes)


# ---------------------------------------------------------------------------
# Embedding retrieval
# ---------------------------------------------------------------------------


def _fetch_question_embeddings(
    room_id: str,
    question_ids: list[str],
) -> dict[str, list[float]]:
    if not question_ids:
        return {}
    try:
        collection = vector_store._get_questions_collection(room_id)  # noqa: SLF001
        if collection.count() == 0:
            return {}
        result = collection.get(ids=question_ids, include=["embeddings"])
    except Exception as exc:
        logger.warning("Could not fetch question embeddings for room %s: %s", room_id, exc)
        return {}

    raw_ids = result.get("ids")
    if raw_ids is None:
        return {}
    ids = list(raw_ids)

    embeddings = result.get("embeddings")
    if embeddings is None:
        return {}

    out: dict[str, list[float]] = {}
    for qid, emb in zip(ids, embeddings):
        if emb is None:
            continue
        try:
            out[qid] = list(emb)
        except TypeError:
            continue
    return out


# ---------------------------------------------------------------------------
# Clustering
# ---------------------------------------------------------------------------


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


def _greedy_cluster(
    questions: list[Question],
    embeddings: dict[str, list[float]],
    threshold: float = GROUPING_SIMILARITY_THRESHOLD,
) -> list[list[Question]]:
    """
    Greedy cosine-similarity clustering.

    Sort questions by votes desc so the most popular questions seed clusters
    first. Maintain a running mean centroid per cluster.
    """
    clusters: list[list[Question]] = []
    centroids: list[list[float]] = []
    leftovers: list[Question] = []

    sorted_qs = sorted(questions, key=lambda q: (-(q.votes or 0), q.created_at))

    for q in sorted_qs:
        emb = embeddings.get(q.id)
        if not emb:
            leftovers.append(q)
            continue

        best_idx = -1
        best_sim = -1.0
        for idx, centroid in enumerate(centroids):
            sim = _cosine(emb, centroid)
            if sim > best_sim:
                best_sim = sim
                best_idx = idx

        if best_idx >= 0 and best_sim >= threshold:
            clusters[best_idx].append(q)
            n = len(clusters[best_idx])
            centroids[best_idx] = [
                ((centroids[best_idx][i] * (n - 1)) + emb[i]) / n
                for i in range(len(emb))
            ]
        else:
            clusters.append([q])
            centroids.append(list(emb))

    if leftovers:
        # Group leftovers by overlapping topic terms (best-effort fallback).
        clusters.extend(_keyword_fallback_clusters(leftovers))

    return clusters


def _keyword_fallback_clusters(questions: list[Question]) -> list[list[Question]]:
    """
    Deterministic keyword-based grouping used when embeddings are missing.

    Groups questions sharing a repeated meaningful term.
    """
    if not questions:
        return []

    term_counter: Counter[str] = Counter()
    question_terms: dict[str, set[str]] = {}
    for q in questions:
        terms = set(extract_topic_terms(q.question_text))
        question_terms[q.id] = terms
        for term in terms:
            term_counter[term] += 1

    repeated_terms = [t for t, c in term_counter.most_common() if c >= 2]
    clusters: list[list[Question]] = []
    assigned: set[str] = set()
    for term in repeated_terms:
        bucket = [
            q for q in questions
            if q.id not in assigned and term in question_terms.get(q.id, set())
        ]
        if len(bucket) >= MIN_CLUSTER_SIZE:
            clusters.append(bucket)
            assigned.update(q.id for q in bucket)

    leftover = [q for q in questions if q.id not in assigned]
    if len(leftover) >= MIN_CLUSTER_SIZE:
        clusters.append(leftover)

    return clusters


def _cluster_confidence(
    cluster: list[Question],
    embeddings: dict[str, list[float]],
) -> float:
    """Mean pairwise cosine similarity. 1.0 for singletons, 0.0 if no embeddings."""
    if len(cluster) < 2:
        return 1.0
    embs = [embeddings.get(q.id) for q in cluster]
    embs = [e for e in embs if e]
    if len(embs) < 2:
        return 0.0
    sims: list[float] = []
    for i in range(len(embs)):
        for j in range(i + 1, len(embs)):
            sims.append(_cosine(embs[i], embs[j]))
    if not sims:
        return 0.0
    return round(sum(sims) / len(sims), 3)


# ---------------------------------------------------------------------------
# Labeling
# ---------------------------------------------------------------------------


def _label_clusters_with_llm(clusters: list[list[Question]]) -> list[str]:
    fallback = [_heuristic_label(c) for c in clusters]

    if not llm_service or not getattr(llm_service, "client", None):
        return fallback
    if not clusters:
        return []

    blocks: list[str] = []
    for i, cluster in enumerate(clusters, start=1):
        sample = sorted(cluster, key=lambda q: -(q.votes or 0))[:5]
        lines = [f"Cluster {i}:"]
        for q in sample:
            votes = int(q.votes or 0)
            lines.append(f"  - [{votes} votes] {q.question_text}")
        blocks.append("\n".join(lines))

    prompt = (
        "Label each cluster of audience questions with a concise topic name.\n"
        "Rules:\n"
        "- 2-4 words, noun phrase, Title Case.\n"
        "- No verbs/linking words like 'look', 'process more', 'were', 'did', 'is'.\n"
        "- Use meaningful labels such as 'Daily Tasks', 'Scrum Process', 'Workday Routine'.\n"
        "- Weight questions with more votes more heavily.\n\n"
        "Return ONLY valid JSON of the form:\n"
        '{"labels": ["...", "..."]}\n'
        "with one label per cluster, in the same order.\n\n"
        + "\n\n".join(blocks)
    )

    try:
        resp = llm_service.client.chat.completions.create(
            model="gpt-3.5-turbo",
            messages=[{"role": "user", "content": prompt}],
            temperature=0,
            max_tokens=300,
        )
        raw = (resp.choices[0].message.content or "").strip()
        match = re.search(r"\{[\s\S]*\}", raw)
        parsed = json.loads(match.group(0) if match else raw)
        labels = parsed.get("labels", [])
        if not isinstance(labels, list) or len(labels) < len(clusters):
            return fallback
        normalized: list[str] = []
        for i, candidate in enumerate(labels[: len(clusters)]):
            label = normalize_topic_label(str(candidate))
            normalized.append(label or fallback[i])
        return normalized
    except Exception as exc:
        logger.warning("LLM cluster labeling failed: %s", exc)
        return fallback


def _heuristic_label(cluster: list[Question]) -> str:
    counter: Counter[str] = Counter()
    for q in cluster:
        for cand in extract_topic_candidates(q.question_text):
            if len(cand) >= 4:
                counter[cand] += int(q.votes or 0) + 1
    if not counter:
        return "Other Questions"
    label = counter.most_common(1)[0][0]
    return normalize_topic_label(label) or "Other Questions"


# ---------------------------------------------------------------------------
# Cache
# ---------------------------------------------------------------------------


def _hash_questions(questions: list[Question]) -> str:
    payload = {
        "version": GROUPING_VERSION,
        "threshold": round(GROUPING_SIMILARITY_THRESHOLD, 4),
        "min_cluster_size": MIN_CLUSTER_SIZE,
        "questions": sorted(
            [
                (
                    q.id,
                    (q.question_text or "").strip(),
                    int(q.votes or 0),
                    q.status.value if q.status else "",
                )
                for q in questions
            ]
        ),
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True).encode("utf-8")
    ).hexdigest()


def _load_from_cache(
    db: Session,
    room_id: str,
    cache_key: str,
) -> list[TopicCluster] | None:
    try:
        row = (
            db.query(TopicGroupingCache)
            .filter_by(room_id=room_id, cache_key=cache_key)
            .first()
        )
    except Exception as exc:
        logger.warning("Topic grouping cache read failed: %s", exc)
        return None
    if not row:
        return None
    try:
        data = json.loads(row.payload)
        return [TopicCluster(**item) for item in data]
    except Exception as exc:
        logger.warning("Topic grouping cache payload corrupt, dropping: %s", exc)
        try:
            db.delete(row)
            db.commit()
        except Exception:
            db.rollback()
        return None


def _save_to_cache(
    db: Session,
    room_id: str,
    cache_key: str,
    results: list[TopicCluster],
) -> None:
    try:
        # Keep one cache row per room.
        db.query(TopicGroupingCache).filter_by(room_id=room_id).delete()
        db.add(
            TopicGroupingCache(
                room_id=room_id,
                cache_key=cache_key,
                payload=json.dumps([asdict(r) for r in results]),
            )
        )
        db.commit()
    except Exception as exc:
        logger.warning("Topic grouping cache write failed: %s", exc)
        try:
            db.rollback()
        except Exception:
            pass
