from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import relationship, Mapped

from database import Base


class QuestionStatus(str, enum.Enum):
    """Enumeration for question status."""

    PENDING = "pending"
    ANSWERED = "answered"


class AnswerSource(str, enum.Enum):
    """Enumeration for who answered the question."""

    HUMAN = "human"
    AI = "ai"


class Room(Base):

    __tablename__ = "rooms"

    id: Mapped[str] = Column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    title: Mapped[str] = Column(String(255), nullable=False)
    description: Mapped[str] = Column(Text, nullable=True)
    access_code: Mapped[str] = Column(String(6), unique=True, nullable=False, index=True)
    creator_token: Mapped[str] = Column(String(36), nullable=False)
    created_at: Mapped[datetime] = Column(
        DateTime, nullable=False, default=datetime.utcnow
    )
    
    # Transcript support for live recordings
    has_transcript: Mapped[bool] = Column(Boolean, nullable=False, default=False)
    transcript_text: Mapped[str | None] = Column(Text, nullable=True)
    transcript_chunk_count: Mapped[int] = Column(Integer, nullable=False, default=0)

    documents = relationship("Document", back_populates="room", cascade="all, delete")
    questions = relationship("Question", back_populates="room", cascade="all, delete")
    attendee_sessions = relationship(
        "AttendeeSession", back_populates="room", cascade="all, delete"
    )


class Document(Base):
    """Database model for an uploaded document."""

    __tablename__ = "documents"

    id: Mapped[int] = Column(Integer, primary_key=True, index=True, autoincrement=True)
    room_id: Mapped[str] = Column(String(36), ForeignKey("rooms.id"), nullable=False)
    filename: Mapped[str] = Column(String(255), nullable=False)
    file_path: Mapped[str] = Column(String(1024), nullable=False)
    processed: Mapped[bool] = Column(Boolean, nullable=False, default=False)
    chunk_count: Mapped[int] = Column(Integer, nullable=False, default=0)
    uploaded_at: Mapped[datetime] = Column(
        DateTime, nullable=False, default=datetime.utcnow
    )

    room = relationship("Room", back_populates="documents")


class Question(Base):
    __tablename__ = "questions"

    id: Mapped[str] = Column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    room_id: Mapped[str] = Column(String(36), ForeignKey("rooms.id"), nullable=False)
    question_text: Mapped[str] = Column(Text, nullable=False)
    author_name: Mapped[str] = Column(String(255), nullable=True)
    status: Mapped[QuestionStatus] = Column(
        Enum(QuestionStatus), nullable=False, default=QuestionStatus.PENDING
    )
    answer: Mapped[str | None] = Column(Text, nullable=True)
    answered_by: Mapped[AnswerSource | None] = Column(
        Enum(AnswerSource), nullable=True
    )
    created_at: Mapped[datetime] = Column(
        DateTime, nullable=False, default=datetime.utcnow, index=True
    )
    votes: Mapped[int] = Column(Integer, nullable=False, default=0)
    
    # Auto-answer retry tracking to prevent excessive API calls
    last_auto_attempt_at: Mapped[datetime | None] = Column(DateTime, nullable=True)
    auto_attempt_count: Mapped[int] = Column(Integer, nullable=False, default=0)
    
    # Duplicate question linking - points to the "canonical" question this is similar to
    similar_to_id: Mapped[str | None] = Column(String(36), ForeignKey("questions.id"), nullable=True)
    attendee_session_id: Mapped[str | None] = Column(
        String(36), ForeignKey("attendee_sessions.id"), nullable=True, index=True
    )

    room = relationship("Room", back_populates="questions")
    attendee_session = relationship("AttendeeSession", back_populates="questions")
    votes_rel = relationship("Vote", back_populates="question", cascade="all, delete")
    follow_ups = relationship(
        "PresenterFollowUp", back_populates="question", cascade="all, delete"
    )
    
    # Self-referential relationship for similar questions
    similar_to = relationship("Question", remote_side=[id], foreign_keys=[similar_to_id])


class AttendeeSession(Base):
    """Stable attendee identity for a room session (stored client-side)."""

    __tablename__ = "attendee_sessions"

    id: Mapped[str] = Column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    room_id: Mapped[str] = Column(
        String(36), ForeignKey("rooms.id"), nullable=False, index=True
    )
    display_name: Mapped[str] = Column(String(255), nullable=False)
    created_at: Mapped[datetime] = Column(
        DateTime, nullable=False, default=datetime.utcnow
    )
    last_seen_at: Mapped[datetime] = Column(
        DateTime, nullable=False, default=datetime.utcnow
    )

    room = relationship("Room", back_populates="attendee_sessions")
    questions = relationship("Question", back_populates="attendee_session")
    votes = relationship("Vote", back_populates="attendee_session")


class PresenterFollowUp(Base):
    """Database model for a presenter-facing follow-up question suggestion."""

    __tablename__ = "presenter_follow_ups"

    id: Mapped[str] = Column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    question_id: Mapped[str] = Column(
        String(36), ForeignKey("questions.id"), nullable=False, index=True
    )
    room_id: Mapped[str] = Column(
        String(36), ForeignKey("rooms.id"), nullable=False, index=True
    )
    text: Mapped[str] = Column(Text, nullable=False)
    used: Mapped[bool] = Column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = Column(
        DateTime, nullable=False, default=datetime.utcnow, index=True
    )

    question = relationship("Question", back_populates="follow_ups")


class TopicGroupingCache(Base):
    """Cached topic-grouping result keyed by a question-state hash."""

    __tablename__ = "topic_grouping_cache"

    id: Mapped[int] = Column(Integer, primary_key=True, index=True, autoincrement=True)
    room_id: Mapped[str] = Column(
        String(36), ForeignKey("rooms.id"), nullable=False, index=True
    )
    cache_key: Mapped[str] = Column(String(64), nullable=False, index=True)
    payload: Mapped[str] = Column(Text, nullable=False)
    created_at: Mapped[datetime] = Column(
        DateTime, nullable=False, default=datetime.utcnow
    )


class Vote(Base):
    """Database model for a vote on a question."""

    __tablename__ = "votes"

    id: Mapped[int] = Column(Integer, primary_key=True, index=True, autoincrement=True)
    question_id: Mapped[str] = Column(
        String(36), ForeignKey("questions.id"), nullable=False, index=True
    )
    voter_fingerprint: Mapped[str] = Column(String(255), nullable=False, index=True)
    attendee_session_id: Mapped[str | None] = Column(
        String(36), ForeignKey("attendee_sessions.id"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = Column(
        DateTime, nullable=False, default=datetime.utcnow
    )

    question = relationship("Question", back_populates="votes_rel")
    attendee_session = relationship("AttendeeSession", back_populates="votes")




