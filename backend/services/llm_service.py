from __future__ import annotations

import logging
import os
from typing import List, Tuple  # Literal removed - was used for classification

from dotenv import load_dotenv
from openai import OpenAI

# Import the instance we just created
from services.vector_store import vector_store

load_dotenv()

logger = logging.getLogger(__name__)

# Configurable LLM model - default to gpt-3.5-turbo for cost savings
# Options: gpt-3.5-turbo (~$0.001/answer), gpt-4-turbo (~$0.028/answer), gpt-4o, etc.
DEFAULT_LLM_MODEL = os.getenv("LLM_MODEL", "gpt-3.5-turbo")

# Enable LLM verification for duplicate detection (more accurate but costs ~$0.0002 per check)
LLM_VERIFY_DUPLICATES = os.getenv("LLM_VERIFY_DUPLICATES", "true").lower() == "true"

RAG_PROMPT_TEMPLATE = """
You are a helpful Q&A assistant for a live session. Answer the following question based on the provided context.

The context may include:
- Content from an uploaded PDF document
- Live transcript from the meeting/presentation

If the context doesn't contain enough information to answer, say so.

CONTEXT:
{context}

QUESTION:
{question}

ANSWER:
"""


class LLMService:
    """
    Service encapsulating LLM interactions and RAG pipeline.
    """

    def __init__(self) -> None:
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            # Log warning but don't crash app start if key is missing
            logger.warning("OPENAI_API_KEY not set. AI features will fail.")
            self.client = None
        else:
            self.client = OpenAI(api_key=api_key)

    def verify_questions_are_same(self, question1: str, question2: str) -> bool:

        if not self.client:
            return True  # If no API, fall back to embedding-only matching
        
        if not LLM_VERIFY_DUPLICATES:
            return True
        
        prompt = f"""Are these two questions asking for the same information? Answer only YES or NO.

Question 1: {question1}
Question 2: {question2}

Consider:
- Questions about different aspects of the same topic are NOT the same (e.g., "capital of France" vs "population of France")
- Questions with similar words but different intent are NOT the same
- Rephrased versions of the same question ARE the same

Answer (YES/NO):"""

        try:
            resp = self.client.chat.completions.create(
                model="gpt-3.5-turbo",
                messages=[{"role": "user", "content": prompt}],
                max_tokens=5,
                temperature=0,
            )
            answer = resp.choices[0].message.content.strip().upper()
            is_same = "YES" in answer
            logger.info(
                "LLM verification: '%s...' vs '%s...' → %s",
                question1[:30],
                question2[:30],
                "SAME" if is_same else "DIFFERENT"
            )
            return is_same
        except Exception as e:
            logger.warning("Error in LLM verification: %s", e)
            return True  # Fall back to trusting embeddings on error

    # ==========================================================================
    # CLASSIFICATION DISABLED TO SAVE API COSTS
    # Uncomment this section if you want to route STEM questions to o1-mini
    # ==========================================================================
    # def classify_question_complexity(self, question: str) -> Literal["simple", "stem"]:
    #     """
    #     Classify question as 'simple' or 'stem' to route to appropriate model.
    #     COST: ~$0.001 per call (gpt-4-turbo)
    #     """
    #     if not self.client:
    #         return "simple"
    #
    #     system_prompt = (
    #         "Classify the question as either 'simple' (fact, definition, concept) or "
    #         "'stem' (math, physics, engineering, programming, quantitative reasoning). "
    #         "Respond with a single word: simple or stem."
    #     )
    #     try:
    #         resp = self.client.chat.completions.create(
    #             model="gpt-4-turbo",
    #             messages=[
    #                 {"role": "system", "content": system_prompt},
    #                 {"role": "user", "content": question},
    #             ],
    #             max_tokens=5,
    #             temperature=0,
    #         )
    #         label = resp.choices[0].message.content.strip().lower()
    #         return "stem" if "stem" in label or "math" in label else "simple"
    #     except Exception as e:
    #         logger.error(f"Error classifying question: {e}")
    #         return "simple"
    #
    # def _choose_model(self, complexity: Literal["simple", "stem"]) -> str:
    #     if complexity == "stem":
    #         return "o1-mini"
    #     return "gpt-4-turbo"
    # ==========================================================================

    def suggest_follow_up_questions(
            self,
            room_id: str,
            question: str,
            answer: str | None = None,
            max_suggestions: int = 4,
            top_k: int = 4,
    ) -> List[str]:
        """
        Suggest follow-up questions a presenter could proactively address.

        Uses the original question, its answer (if any), and any available
        document/transcript context to ground the suggestions.

        Args:
            room_id: Room identifier (used for RAG context lookup).
            question: The original audience question.
            answer: Optional existing answer to anchor the suggestions.
            max_suggestions: Maximum number of follow-up questions to return.
            top_k: Number of context chunks to retrieve for RAG.

        Returns:
            A list of follow-up questions as strings (may be empty if the LLM
            is unavailable or returns no usable output).
        """
        if not self.client:
            return []

        if max_suggestions <= 0:
            return []

        context = ""
        if vector_store.collection_exists(room_id):
            try:
                search_results = vector_store.search(
                    room_id=room_id,
                    query=question,
                    n_results=top_k,
                )
                chunks = search_results.get("documents", []) or []
                metadatas = search_results.get("metadatas", []) or []
                context_parts: List[str] = []
                for chunk, meta in zip(chunks, metadatas):
                    source = (meta or {}).get("source", "pdf")
                    if source == "transcript":
                        idx = (meta or {}).get("chunk_index", "?")
                        context_parts.append(f"[Transcript segment {idx}]\n{chunk}")
                    else:
                        page = (meta or {}).get("page_number", "?")
                        context_parts.append(f"[Document page {page}]\n{chunk}")
                context = "\n\n---\n\n".join(context_parts)
            except Exception as exc:
                logger.warning("Follow-up context retrieval failed: %s", exc)
                context = ""

        answer_block = (answer or "").strip()
        if not answer_block:
            answer_block = "(no answer recorded yet)"

        context_block = context.strip() or "(no presentation context available)"

        prompt = (
            "You are helping a live-session presenter prepare. An audience member "
            "asked a question. Suggest follow-up questions the presenter should be "
            "ready to answer next, based on the original question, the existing "
            "answer (if any), and the available presentation context.\n\n"
            "Rules:\n"
            f"- Return at most {max_suggestions} follow-up questions.\n"
            "- Each question must be a single concise sentence ending with '?'.\n"
            "- Do not repeat or trivially rephrase the original question.\n"
            "- Prefer follow-ups that deepen, clarify, or extend the topic.\n"
            "- Stay grounded in the provided context when possible.\n"
            "- Output ONLY the questions, one per line, with no numbering, "
            "bullets, or commentary.\n\n"
            f"Original question:\n{question}\n\n"
            f"Existing answer:\n{answer_block}\n\n"
            f"Presentation context:\n{context_block}\n"
        )

        try:
            resp = self.client.chat.completions.create(
                model=DEFAULT_LLM_MODEL,
                messages=[
                    {
                        "role": "system",
                        "content": "You suggest concise, high-value follow-up questions for live presenters.",
                    },
                    {"role": "user", "content": prompt},
                ],
                temperature=0.4,
                max_tokens=300,
            )
            raw = (resp.choices[0].message.content or "").strip()
        except Exception as exc:
            logger.error("Follow-up suggestion LLM call failed: %s", exc)
            return []

        suggestions: List[str] = []
        seen: set[str] = set()
        for line in raw.splitlines():
            cleaned = line.strip()
            if not cleaned:
                continue
            # Strip common list prefixes like "1.", "-", "*".
            cleaned = cleaned.lstrip("-*•").strip()
            if cleaned[:2].rstrip(".").isdigit():
                cleaned = cleaned.split(".", 1)[-1].strip()
            if not cleaned.endswith("?"):
                continue
            if cleaned.lower() == question.strip().lower():
                continue
            key = cleaned.lower()
            if key in seen:
                continue
            seen.add(key)
            suggestions.append(cleaned)
            if len(suggestions) >= max_suggestions:
                break

        return suggestions

    def answer_with_rag(
            self,
            room_id: str,
            question: str,
            top_k: int = 5,
    ) -> Tuple[str, float]:
        if not self.client:
            return "AI service is not configured (missing API Key).", 0.0

        if not vector_store.collection_exists(room_id):
            logger.info("No document or transcript for room %s", room_id)
            return "No document or transcript has been uploaded yet for this session.", 0.0

        try:
            search_results = vector_store.search(
                room_id=room_id,
                query=question,
                n_results=top_k
            )

            context_chunks = search_results["documents"]
            distances = search_results["distances"]
            metadatas = search_results["metadatas"]

        except Exception as e:
            logger.error(f"Vector Store Error: {e}")
            return "Error accessing document database.", 0.0

        if not context_chunks:
            logger.info("No context chunks found for room %s", room_id)
            return "I cannot find this information in the available context.", 0.1

        # Build context string with source labels
        context_parts = []
        for chunk, metadata in zip(context_chunks, metadatas):
            source = metadata.get("source", "pdf")
            if source == "transcript":
                chunk_idx = metadata.get("chunk_index", "?")
                context_parts.append(f"[From meeting transcript, segment {chunk_idx}]\n{chunk}")
            else:
                page = metadata.get("page_number", "?")
                context_parts.append(f"[From uploaded document, page {page}]\n{chunk}")

        context = "\n\n---\n\n".join(context_parts)

        # Model selection - configurable via LLM_MODEL env var
        model = DEFAULT_LLM_MODEL
        logger.info("Using model: %s", model)

        prompt = RAG_PROMPT_TEMPLATE.format(context=context, question=question)

        try:
            resp = self.client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": "You are a helpful educational assistant."},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.3,
                max_tokens=500,
            )
            answer = resp.choices[0].message.content.strip()

        except Exception as e:
            logger.error(f"OpenAI API Error: {e}")
            return f"I encountered an error generating the answer: {str(e)}", 0.0


        if distances:
            similarities = [max(0, 1 - (d / 2)) for d in distances]
            max_sim = max(similarities)
        else:
            max_sim = 0.0

        if "cannot find this information" in answer.lower():
            confidence = 0.2
        else:
            base_conf = 0.8
            confidence = min(1.0, base_conf * (0.5 + 0.5 * max_sim))

        return answer, confidence

    def generate_attendee_digest(
        self,
        room_id: str,
        room_title: str,
        attendee_name: str,
        your_questions: list,
        upvoted: list,
        related_topics: list[str],
        still_open: list,
    ) -> str:
        """
        Generate a short, second-person markdown recap for one attendee.

        `your_questions`, `upvoted`, and `still_open` are AttendeeQuestionEntry
        dataclass instances from services.attendee_digest.
        """
        if not self.client:
            return ""

        def _format_question_block(entry, label: str) -> list[str]:
            lines = [f"{label}: {entry.question_text}"]
            if entry.answer:
                lines.append(f"Answer: {entry.answer}")
            else:
                lines.append("Answer: (still open)")
            if entry.related_slides:
                slides = "; ".join(
                    f"{s.location} — {s.excerpt[:120]}" for s in entry.related_slides[:2]
                )
                lines.append(f"Related material: {slides}")
            return lines

        prompt_parts = [
            "You write a short, friendly post-session recap for ONE attendee.",
            "Use GitHub-flavored Markdown. Be concise (~250-350 words).",
            "",
            "Use exactly these sections when there is content for them:",
            "## Your questions",
            "  One '### <question>' subheading per question they asked.",
            "  Under each: the recorded answer if available, otherwise note it was still open.",
            "  If related material is provided, add one bullet with the slide/transcript reference.",
            "## Questions you upvoted",
            "  Bullet list of upvoted questions (omit if none).",
            "## Topics you engaged with",
            "  Short bullet list synthesizing their interests (omit if none).",
            "## Still open",
            "  Optional. High-vote pending questions from the session they did NOT ask/upvote.",
            "",
            "Style rules:",
            "- Write in second person ('your question', 'you also cared about').",
            "- Do NOT include presenter coaching (no 'add a slide', 'improve your deck').",
            "- Do NOT repeat the full room feedback report.",
            "- Markdown only. No HTML. No code fences.",
            "",
            f"Session title: {room_title}",
            f"Attendee name: {attendee_name}",
            f"Topics they engaged with: {', '.join(related_topics) if related_topics else 'N/A'}",
        ]

        if your_questions:
            prompt_parts.append("Questions they asked:")
            for entry in your_questions[:5]:
                prompt_parts.extend(_format_question_block(entry, "Question"))

        if upvoted:
            prompt_parts.append("Questions they upvoted:")
            for entry in upvoted[:5]:
                prompt_parts.append(f"- {entry.question_text}")

        if still_open:
            prompt_parts.append("Other high-vote open questions in the session:")
            for entry in still_open[:3]:
                prompt_parts.append(f"- {entry.question_text}")

        prompt = "\n".join(prompt_parts)

        try:
            resp = self.client.chat.completions.create(
                model=DEFAULT_LLM_MODEL,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "You write personalized attendee recaps for live Q&A sessions. "
                            "Be warm, specific, and brief."
                        ),
                    },
                    {"role": "user", "content": prompt},
                ],
                temperature=0.4,
                max_tokens=700,
            )
            return (resp.choices[0].message.content or "").strip()
        except Exception as exc:
            logger.error("Attendee digest LLM call failed: %s", exc)
            return ""


# Singleton instance
try:
    llm_service = LLMService()
    logger.info("✓ LLMService initialized successfully")
except Exception as e:
    logger.error(f"Failed to initialize LLMService: {e}")
    llm_service = None
