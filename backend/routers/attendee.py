from __future__ import annotations

import logging
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from models import AttendeeSession, Room
from services.attendee_digest import (
    AttendeeDigestData,
    AttendeeQuestionEntry,
    RelatedSlide,
    build_attendee_digest_by_name,
    build_attendee_digest_for_session,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["attendee"])


class AttendeeSessionCreateRequest(BaseModel):
    display_name: str = Field(..., min_length=1, max_length=255)
    session_id: str | None = None


class AttendeeSessionResponse(BaseModel):
    session_id: str
    room_id: str
    display_name: str
    created_at: datetime
    last_seen_at: datetime


class RelatedSlideItem(BaseModel):
    location: str
    excerpt: str


class AttendeeQuestionDigestItem(BaseModel):
    question_id: str
    question_text: str
    status: str
    answer: str | None
    answered_by: str | None
    related_slides: list[RelatedSlideItem]
    engagement: str


class AttendeeDigestResponse(BaseModel):
    session_id: str | None
    attendee_name: str
    room_id: str
    room_title: str
    related_topics: list[str]
    your_questions: list[AttendeeQuestionDigestItem]
    questions_you_upvoted: list[AttendeeQuestionDigestItem]
    still_open: list[AttendeeQuestionDigestItem]
    digest_markdown: str
    generated_at: datetime


def _to_response(data: AttendeeDigestData) -> AttendeeDigestResponse:
    def _map_entry(entry: AttendeeQuestionEntry) -> AttendeeQuestionDigestItem:
        return AttendeeQuestionDigestItem(
            question_id=entry.question_id,
            question_text=entry.question_text,
            status=entry.status,
            answer=entry.answer,
            answered_by=entry.answered_by,
            related_slides=[
                RelatedSlideItem(location=s.location, excerpt=s.excerpt)
                for s in entry.related_slides
            ],
            engagement=entry.engagement,
        )

    return AttendeeDigestResponse(
        session_id=data.session_id,
        attendee_name=data.attendee_name,
        room_id=data.room_id,
        room_title=data.room_title,
        related_topics=data.related_topics,
        your_questions=[_map_entry(q) for q in data.your_questions],
        questions_you_upvoted=[_map_entry(q) for q in data.questions_you_upvoted],
        still_open=[_map_entry(q) for q in data.still_open],
        digest_markdown=data.digest_markdown,
        generated_at=data.generated_at,
    )


def get_attendee_session_or_404(
    room_id: str,
    session_id: str,
    db: Session,
) -> AttendeeSession:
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
    return session


@router.post(
    "/rooms/{room_id}/attendee-sessions",
    response_model=AttendeeSessionResponse,
)
def create_or_resume_attendee_session(
    room_id: str,
    payload: AttendeeSessionCreateRequest,
    db: Session = Depends(get_db),
) -> AttendeeSessionResponse:
    """
    Create a new attendee session or resume an existing one.

    The client should persist `session_id` in localStorage and send it on
    question create / vote requests via the X-Attendee-Session-Id header.
    """
    room = db.query(Room).filter_by(id=room_id).first()
    if not room:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Room not found",
        )

    display_name = payload.display_name.strip()
    if not display_name:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Display name is required",
        )

    now = datetime.utcnow()

    if payload.session_id:
        session = (
            db.query(AttendeeSession)
            .filter_by(id=payload.session_id, room_id=room_id)
            .first()
        )
        if session:
            session.display_name = display_name
            session.last_seen_at = now
            db.add(session)
            db.commit()
            db.refresh(session)
            return AttendeeSessionResponse(
                session_id=session.id,
                room_id=session.room_id,
                display_name=session.display_name,
                created_at=session.created_at,
                last_seen_at=session.last_seen_at,
            )

    session = AttendeeSession(
        room_id=room_id,
        display_name=display_name,
        last_seen_at=now,
    )
    db.add(session)
    db.commit()
    db.refresh(session)

    return AttendeeSessionResponse(
        session_id=session.id,
        room_id=session.room_id,
        display_name=session.display_name,
        created_at=session.created_at,
        last_seen_at=session.last_seen_at,
    )


@router.get(
    "/rooms/{room_id}/attendee-digest",
    response_model=AttendeeDigestResponse,
)
def get_attendee_digest(
    room_id: str,
    session_id: str = Query(..., description="Attendee session id from localStorage"),
    db: Session = Depends(get_db),
) -> AttendeeDigestResponse:
    """Personalized recap for an attendee who has a session id."""
    try:
        data = build_attendee_digest_for_session(
            room_id=room_id,
            session_id=session_id,
            db=db,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc

    return _to_response(data)


@router.get(
    "/rooms/{room_id}/attendee-digest/by-name",
    response_model=AttendeeDigestResponse,
)
def get_attendee_digest_by_name(
    room_id: str,
    display_name: str = Query(..., min_length=1, max_length=255),
    db: Session = Depends(get_db),
) -> AttendeeDigestResponse:
    """
    Fallback recap lookup when the client lost session_id.

    Matches the most recently active session with that display name, or falls
    back to questions submitted under the same author_name.
    """
    try:
        data = build_attendee_digest_by_name(
            room_id=room_id,
            display_name=display_name.strip(),
            db=db,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc

    return _to_response(data)
