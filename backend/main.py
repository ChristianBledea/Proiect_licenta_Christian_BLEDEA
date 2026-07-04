from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timedelta
from typing import Callable

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from database import Base, engine, get_db, SessionLocal, ensure_sqlite_schema
from routers import rooms, questions, attendee
from models import Question, QuestionStatus, AnswerSource, Room, Document
from services.llm_service import llm_service
from services.vector_store import vector_store


logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO)

# Configuration for auto-answer worker
AUTO_ANSWER_ENABLED = os.getenv("AUTO_ANSWER_ENABLED", "false").lower() == "true"
AUTO_ANSWER_INTERVAL_SECONDS = int(os.getenv("AUTO_ANSWER_INTERVAL_SECONDS", "300"))  # 5 minutes default
AUTO_ANSWER_MAX_RETRIES = int(os.getenv("AUTO_ANSWER_MAX_RETRIES", "3"))
AUTO_ANSWER_RETRY_COOLDOWN_MINUTES = int(os.getenv("AUTO_ANSWER_RETRY_COOLDOWN_MINUTES", "30"))


def create_app() -> FastAPI:

    app = FastAPI(title="Q&A Room POC", version="0.1.0")

    # CORS for local React frontend
    origins = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:5173",
    ]

    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(rooms.router, prefix="/api")
    app.include_router(questions.router, prefix="/api")
    app.include_router(attendee.router, prefix="/api")

    register_exception_handlers(app)

    return app


def register_exception_handlers(app: FastAPI) -> None:
    """
    Register global exception handlers for the application.

    Args:
        app: FastAPI application.
    """

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(_, exc: Exception):
        logger.exception("Unhandled error: %s", exc)
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal server error"},
        )


app = create_app()


async def auto_answer_worker(poll_interval: int = AUTO_ANSWER_INTERVAL_SECONDS) -> None:
    logger.info("Auto-answer worker started with interval %s seconds", poll_interval)
    
    while True:
        await asyncio.sleep(poll_interval)
        
        try:
            db = SessionLocal()
            try:
                # Calculate cooldown threshold
                cooldown_threshold = datetime.utcnow() - timedelta(minutes=AUTO_ANSWER_RETRY_COOLDOWN_MINUTES)
                
                # Get pending questions that:
                # 1. Haven't been attempted recently (or never attempted)
                # 2. Haven't exceeded max retries
                pending_questions = (
                    db.query(Question)
                    .filter(Question.status == QuestionStatus.PENDING)
                    .filter(
                        (Question.last_auto_attempt_at.is_(None)) | 
                        (Question.last_auto_attempt_at < cooldown_threshold)
                    )
                    .filter(Question.auto_attempt_count < AUTO_ANSWER_MAX_RETRIES)
                    .order_by(Question.votes.desc(), Question.created_at.asc())
                    .limit(2)  # Only 2 questions per cycle to limit API usage
                    .all()
                )
                
                if not pending_questions:
                    logger.debug("No eligible questions for auto-answer")
                    continue
                
                for q in pending_questions:
                    # Check if room has a processed document before making API calls
                    has_document = db.query(Document).filter(
                        Document.room_id == q.room_id,
                        Document.processed == True
                    ).first() is not None
                    
                    if not has_document:
                        logger.debug("Skipping question %s - room has no processed document", q.id)
                        # Mark as attempted so we don't keep checking
                        q.last_auto_attempt_at = datetime.utcnow()
                        q.auto_attempt_count = (q.auto_attempt_count or 0) + 1
                        db.commit()
                        continue
                    
                    # Check if vector collection exists and has data
                    if not vector_store.collection_exists(str(q.room_id)):
                        logger.debug("Skipping question %s - no vector collection", q.id)
                        q.last_auto_attempt_at = datetime.utcnow()
                        q.auto_attempt_count = (q.auto_attempt_count or 0) + 1
                        db.commit()
                        continue
                    
                    # Now make API calls
                    logger.info("Auto-answering question %s (attempt %d)", q.id, (q.auto_attempt_count or 0) + 1)
                    
                    answer, confidence = llm_service.answer_with_rag(
                        room_id=str(q.room_id),
                        question=q.question_text,
                    )
                    
                    # Update attempt tracking
                    q.last_auto_attempt_at = datetime.utcnow()
                    q.auto_attempt_count = (q.auto_attempt_count or 0) + 1
                    
                    if confidence >= 0.75:
                        q.status = QuestionStatus.ANSWERED
                        q.answer = answer
                        q.answered_by = AnswerSource.AI
                        logger.info(
                            "Auto-answered question %s with confidence %.2f",
                            q.id,
                            confidence,
                        )
                    else:
                        logger.info(
                            "Question %s confidence too low (%.2f), attempt %d/%d",
                            q.id,
                            confidence,
                            q.auto_attempt_count,
                            AUTO_ANSWER_MAX_RETRIES,
                        )
                    
                    db.commit()
                    
            finally:
                db.close()
        except Exception as exc:
            logger.exception("Error in auto-answer worker: %s", exc)


@app.on_event("startup")
def on_startup() -> None:
    """
    Application startup hook.

    - Ensures database tables are created.
    - Starts background auto-answer worker (if enabled).
    """
    logger.info("Starting Q&A Room POC backend...")
    Base.metadata.create_all(bind=engine)
    ensure_sqlite_schema()
    
    if AUTO_ANSWER_ENABLED:
        logger.info("Auto-answer worker is ENABLED (interval: %ds)", AUTO_ANSWER_INTERVAL_SECONDS)
        loop = asyncio.get_event_loop()
        loop.create_task(auto_answer_worker())
    else:
        logger.info("Auto-answer worker is DISABLED. Set AUTO_ANSWER_ENABLED=true to enable.")
