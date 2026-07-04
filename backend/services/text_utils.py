"""
Shared text-processing helpers for question topic detection.

Single source of truth for stopword/verb sets so different consumers
(grouping, feedback report, list view) stay aligned.
"""

from __future__ import annotations

import re

STOP_WORDS: frozenset[str] = frozenset(
    {
        "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "for",
        "from", "how", "i", "in", "is", "it", "of", "on", "or", "should",
        "the", "to", "what", "when", "where", "which", "who", "why", "with",
        "you", "your", "were", "was", "am", "will", "would", "could", "might",
        "this", "that", "these", "those", "there", "their", "then", "than",
        "did", "does", "more", "look", "like", "typical",
    }
)

COMMON_VERBS: frozenset[str] = frozenset(
    {
        "have", "has", "had", "make", "made", "get", "got", "use", "used", "using",
        "need", "needed", "want", "wanted", "know", "known", "see", "seen", "say",
        "said", "go", "goes", "went", "going", "take", "takes", "taken", "find",
        "found", "give", "given", "show", "shown", "create", "created", "add",
        "added", "remove", "removed", "update", "updated", "improve", "improved",
        "work", "works", "working", "start", "started", "stop", "stopped", "explain",
    }
)

ACRONYMS_UPPER: frozenset[str] = frozenset({"api", "ui", "ux", "sql", "ai", "ml", "qa"})


def extract_topic_terms(text: str) -> list[str]:
    """Return meaningful single-word terms (no stopwords, verbs, or short tokens)."""
    tokens = re.findall(r"[a-zA-Z]{3,}", (text or "").lower())
    return [t for t in tokens if t not in STOP_WORDS and t not in COMMON_VERBS]


def extract_topic_candidates(text: str) -> list[str]:
    """Return noun-like topic candidates (prefers 2-gram phrases)."""
    tokens = re.findall(r"[a-zA-Z]{3,}", (text or "").lower())
    filtered = [
        t for t in tokens
        if t not in STOP_WORDS and t not in COMMON_VERBS and not t.endswith("ing")
    ]
    candidates: list[str] = []
    for i in range(len(filtered) - 1):
        candidates.append(f"{filtered[i]} {filtered[i + 1]}")
    candidates.extend(filtered)
    return candidates


def normalize_topic_label(text: str) -> str:
    """Normalize a topic label: collapse whitespace, drop quotes, title-case nouns, upper-case acronyms."""
    cleaned = (text or "").strip().strip("\"'").strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned:
        return ""
    return " ".join(
        w.upper() if w.lower() in ACRONYMS_UPPER else w.title()
        for w in cleaned.split()
    )
