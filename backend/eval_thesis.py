"""
Small evaluation harness for the thesis test chapter.

Measures, against the real services with the real models:
  1. Retrieval / answer success on prepared questions (answerable + out-of-scope)
  2. Duplicate detection on known duplicate / non-duplicate pairs
  3. Latency of RAG answers and duplicate checks
  4. Approximate API cost of the run

Creates temporary rooms (eval_* collections) and deletes them afterwards.
Run from the backend folder:  .venv/Scripts/python eval_thesis.py
"""

from __future__ import annotations

import json
import time
import uuid

from dotenv import load_dotenv

load_dotenv()

from services.vector_store import vector_store
from services.llm_service import llm_service
from routers.questions import _is_verified_duplicate, SIMILARITY_THRESHOLD

LECTURE = """
Welcome everyone, today we introduce relational databases. A relational database
stores data in tables. Each table has rows, one per record, and columns, one per
attribute. A primary key is a column, or a set of columns, whose value uniquely
identifies each row in the table; no two rows may share the same primary key value.
A foreign key is a column that references the primary key of another table, and it
is how relationships between tables are expressed and enforced.

SQL, the structured query language, was originally developed at IBM in the early
1970s as part of the System R project. It became an ANSI standard in 1986, and
almost every relational database today speaks some dialect of it. The JOIN
operation combines rows from two tables based on a related column, which is how
you reassemble data that normalization has spread across tables.

Normalization is the process of organizing tables so that each fact is stored only
once. Its main goal is removing redundancy, which prevents update anomalies. Third
normal form is the level most designs aim for in practice.

Transactions in a relational database follow the ACID properties: atomicity,
consistency, isolation, and durability. Atomicity means a transaction either
completes entirely or has no effect at all. Durability means that once a
transaction commits, its changes survive a crash.

To make queries fast, databases use indexes. Most database indexes are implemented
as B-tree structures. An index speeds up reads dramatically, but there is a
trade-off: every write to the table must also update the index, so writes become
slower and the database uses more disk space.

Finally, two systems you will meet in the labs. SQLite is serverless: the entire
database lives in a single file and the engine runs inside your application
process, which makes it ideal for prototypes and embedded use. PostgreSQL is a
full client-server system used in production deployments.
"""

ANSWERABLE = [
    ("What is a primary key?", ["unique"]),
    ("What does ACID stand for?", ["atomicity"]),
    ("In what year did SQL become an ANSI standard?", ["1986"]),
    ("Which company originally developed SQL?", ["ibm"]),
    ("What is a foreign key used for?", ["reference", "another table", "relationship"]),
    ("What data structure do most database indexes use?", ["b-tree", "btree", "b tree"]),
    ("What is the trade-off of adding an index?", ["write", "slower", "disk"]),
    ("What makes SQLite different from most database systems?", ["file", "serverless"]),
    ("What is the main goal of normalization?", ["redundan"]),
    ("What does a JOIN operation do?", ["combine", "two tables", "related"]),
]

OUT_OF_SCOPE = [
    "What is the capital of France?",
    "How does MongoDB shard data across servers?",
    "In what year was PostgreSQL first released?",
    "Who is the current CEO of Oracle?",
    "How do neural networks learn from data?",
]

REFUSAL_MARKERS = [
    "cannot find", "can't find", "does not contain", "doesn't contain",
    "no information", "not provided", "not mentioned", "not covered",
    "don't have enough", "do not have enough", "not available in",
    "does not include", "doesn't include", "unable to find", "not in the",
]

DUP_PAIRS = [
    ("What is a primary key?", "Can you explain what a primary key is?"),
    ("When was SQL standardized?", "In what year did SQL become a standard?"),
    ("What does ACID stand for?", "Could you tell me the meaning of the ACID acronym?"),
    ("Why use indexes?", "What is the point of adding an index to a table?"),
    ("What is normalization?", "What does normalizing a database mean?"),
    ("How is SQLite different from other databases?", "What makes SQLite special compared to other database systems?"),
    ("What is a foreign key?", "Define foreign key please"),
    ("What does a JOIN do?", "How does joining tables work in SQL?"),
]

NON_DUP_PAIRS = [
    ("What is the capital of France?", "What is the population of France?"),
    ("What is a primary key?", "What is a foreign key?"),
    ("When was SQL invented?", "Who invented SQL?"),
    ("What are the advantages of indexes?", "What are the disadvantages of indexes?"),
    ("What is SQLite?", "What is PostgreSQL?"),
    ("How do I create a table in SQL?", "How do I delete a table in SQL?"),
    ("What does atomicity mean in ACID?", "What does durability mean in ACID?"),
    ("Which JOIN returns all rows from both tables?", "Which JOIN returns only matching rows?"),
]


def is_refusal(answer: str) -> bool:
    low = answer.lower()
    return any(m in low for m in REFUSAL_MARKERS)


def cleanup(room_ids: list[str]) -> None:
    for rid in room_ids:
        for name in (f"room_{rid}", f"room_{rid}_questions"):
            try:
                vector_store._client.delete_collection(name)
            except Exception:
                pass


def main() -> None:
    rooms: list[str] = []
    results: dict = {"similarity_threshold": SIMILARITY_THRESHOLD}

    # ---- 1. Retrieval / answers -------------------------------------------
    room = f"eval_{uuid.uuid4().hex[:8]}"
    rooms.append(room)
    chunks = [p.strip() for p in LECTURE.split("\n\n") if p.strip()]
    n = vector_store.add_transcript_chunks(room, chunks)
    results["chunks_indexed"] = n

    answer_rows = []
    latencies = []
    for q, keywords in ANSWERABLE:
        t0 = time.perf_counter()
        answer, conf = llm_service.answer_with_rag(room, q)
        dt = time.perf_counter() - t0
        latencies.append(dt)
        ok = (not is_refusal(answer)) and any(k in answer.lower() for k in keywords)
        answer_rows.append({"q": q, "ok": ok, "conf": round(conf, 2),
                            "latency_s": round(dt, 2), "answer": answer[:220]})

    oos_rows = []
    for q in OUT_OF_SCOPE:
        t0 = time.perf_counter()
        answer, conf = llm_service.answer_with_rag(room, q)
        dt = time.perf_counter() - t0
        latencies.append(dt)
        ok = is_refusal(answer)
        oos_rows.append({"q": q, "refused_ok": ok, "conf": round(conf, 2),
                         "latency_s": round(dt, 2), "answer": answer[:220]})

    results["answerable"] = answer_rows
    results["answerable_success"] = sum(r["ok"] for r in answer_rows)
    results["out_of_scope"] = oos_rows
    results["oos_success"] = sum(r["refused_ok"] for r in oos_rows)
    results["rag_latency_avg_s"] = round(sum(latencies) / len(latencies), 2)
    results["rag_latency_min_s"] = round(min(latencies), 2)
    results["rag_latency_max_s"] = round(max(latencies), 2)

    # ---- 2. Duplicate detection -------------------------------------------
    def judge(a: str, b: str) -> tuple[bool, float]:
        rid = f"eval_{uuid.uuid4().hex[:8]}"
        rooms.append(rid)
        vector_store.add_question_embedding(rid, f"q_{rid}", a, status="pending")
        cands = vector_store.find_similar_questions(
            rid, b, similarity_threshold=SIMILARITY_THRESHOLD, n_results=3
        )
        for c in cands:
            if _is_verified_duplicate(b, c["question_text"], float(c["similarity"])):
                return True, float(c["similarity"])
        top = float(cands[0]["similarity"]) if cands else 0.0
        return False, top

    dup_rows, dup_latencies = [], []
    for a, b in DUP_PAIRS:
        t0 = time.perf_counter()
        merged, sim = judge(a, b)
        dup_latencies.append(time.perf_counter() - t0)
        dup_rows.append({"a": a, "b": b, "merged": merged, "sim": round(sim, 3)})

    nondup_rows = []
    for a, b in NON_DUP_PAIRS:
        t0 = time.perf_counter()
        merged, sim = judge(a, b)
        dup_latencies.append(time.perf_counter() - t0)
        nondup_rows.append({"a": a, "b": b, "merged": merged, "sim": round(sim, 3)})

    results["dup_pairs"] = dup_rows
    results["dup_detected"] = sum(r["merged"] for r in dup_rows)
    results["nondup_pairs"] = nondup_rows
    results["false_merges"] = sum(r["merged"] for r in nondup_rows)
    results["dup_latency_avg_s"] = round(sum(dup_latencies) / len(dup_latencies), 2)

    # ---- 3. Rough cost of this run ----------------------------------------
    # chars/4 as a token estimate; gpt-3.5-turbo $0.50/M in $1.50/M out,
    # text-embedding-3-small $0.02/M.
    chunk_chars = sum(len(c) for c in chunks)
    n_rag = len(ANSWERABLE) + len(OUT_OF_SCOPE)
    rag_in_tokens = n_rag * (5 * 350 + 150)      # ~5 chunks context + prompt
    rag_out_tokens = n_rag * 120
    verify_calls = len(DUP_PAIRS) + len(NON_DUP_PAIRS)   # upper bound
    verify_in = verify_calls * 120
    embed_tokens = (chunk_chars // 4) + (n_rag + 3 * verify_calls) * 15
    cost = (rag_in_tokens * 0.5 + verify_in * 0.5) / 1e6 \
        + (rag_out_tokens * 1.5) / 1e6 + (embed_tokens * 0.02) / 1e6
    results["approx_run_cost_usd"] = round(cost, 4)

    cleanup(rooms)
    print(json.dumps(results, indent=1))


if __name__ == "__main__":
    main()
