from __future__ import annotations

import logging
import os
import random
import uuid
from typing import Dict

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Header, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from database import get_db
from models import Room, Document
from services.pdf_processor import extract_text_from_pdf, chunk_text
from services.vector_store import vector_store

logger = logging.getLogger(__name__)

router = APIRouter(tags=["rooms"])


class RoomCreateRequest(BaseModel):
    """Request model for creating a room."""

    title: str
    description: str | None = None


class RoomCreateResponse(BaseModel):
    """Response model for room creation."""

    room_id: str
    access_code: str
    creator_token: str


class RoomJoinResponse(BaseModel):
    """Response model for joining a room."""

    room_id: str
    title: str
    description: str | None
    has_document: bool
    has_transcript: bool = False


class TranscriptRequest(BaseModel):
    """Request model for uploading a transcript."""
    
    transcript: str


class TranscriptResponse(BaseModel):
    """Response model for transcript upload."""
    
    success: bool
    word_count: int
    message: str = "Transcript saved successfully"


# Simple in-memory cache for creator tokens
ROOM_TOKENS: Dict[str, str] = {}


def _generate_access_code() -> str:
    """Generate a random 6-digit access code."""
    return f"{random.randint(100000, 999999)}"


def verify_creator(room_id: str, token: str, db: Session) -> None:
    """
    Verify that the provided creator token is valid for the room.

    Args:
        room_id: Room identifier.
        token: Token to validate.
        db: Database session.

    Raises:
        HTTPException: If the token is invalid or room not found.
    """
    room = db.query(Room).filter_by(id=room_id).first()
    if not room:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Room not found",
        )

    cached_token = ROOM_TOKENS.get(room_id) or room.creator_token
    if token != cached_token:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid creator token",
        )
def _ensure_upload_dir(room_id: str) -> str:
    """Ensure the upload directory for a room exists and return its path."""
    base_dir = os.getenv("UPLOAD_DIR", "./uploads")
    room_dir = os.path.join(base_dir, room_id)
    os.makedirs(room_dir, exist_ok=True)
    return room_dir


@router.post("/rooms", response_model=RoomCreateResponse)
def create_room(
    payload: RoomCreateRequest,
    db: Session = Depends(get_db),
) -> RoomCreateResponse:
    """
    Create a new room and return identifiers and creator token.
    """
    # Ensure unique access_code (simple retry loop for POC)
    access_code = _generate_access_code()
    for _ in range(5):
        existing = db.query(Room).filter_by(access_code=access_code).first()
        if not existing:
            break
        access_code = _generate_access_code()
    else:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to generate unique access code",
        )

    creator_token = str(uuid.uuid4())

    room = Room(
        title=payload.title,
        description=payload.description,
        access_code=access_code,
        creator_token=creator_token,
    )
    db.add(room)
    db.commit()
    db.refresh(room)

    # Cache creator token for quick verification
    ROOM_TOKENS[room.id] = creator_token
    _ensure_upload_dir(room.id)

    return RoomCreateResponse(
        room_id=room.id,
        access_code=room.access_code,
        creator_token=creator_token,
    )


@router.get("/rooms/{access_code}", response_model=RoomJoinResponse)
def join_room(
    access_code: str,
    db: Session = Depends(get_db),
) -> RoomJoinResponse:
    """
    Join a room using the numeric access code.
    """
    room = db.query(Room).filter_by(access_code=access_code).first()
    if not room:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Room not found",
        )

    has_document = (
        db.query(Document).filter_by(room_id=room.id, processed=True).count() > 0
    )

    return RoomJoinResponse(
        room_id=room.id,
        title=room.title,
        description=room.description,
        has_document=has_document,
        has_transcript=room.has_transcript,
    )

@router.post("/rooms/{room_id}/document")
async def upload_document(
    room_id: str,
    file: UploadFile = File(...),
    x_creator_token: str = Header(..., alias="X-Creator-Token"),
    db: Session = Depends(get_db),
) -> dict:
    """
    Upload a PDF document for a room (creator only) and process it synchronously.
    """
    verify_creator(room_id, x_creator_token, db)

    if file.content_type != "application/pdf":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only PDF files are supported.",
        )

    contents = await file.read()
    max_size = 10 * 1024 * 1024  # 10MB
    if len(contents) > max_size:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File too large. Maximum size is 10MB.",
        )

    room_dir = _ensure_upload_dir(room_id)
    file_path = os.path.join(room_dir, file.filename)
    with open(file_path, "wb") as f:
        f.write(contents)

    document = Document(
        room_id=room_id,
        filename=file.filename,
        file_path=file_path,
        processed=False,
        chunk_count=0,
    )
    db.add(document)
    db.commit()
    db.refresh(document)

    try:
        pages = extract_text_from_pdf(file_path)
        chunks = chunk_text(pages)
        chunk_count = vector_store.add_chunks(
            room_id=room_id, document_id=document.id, chunks=chunks
        )
        document.processed = True
        document.chunk_count = chunk_count
        db.add(document)
        db.commit()
        status_str = "completed"
    except Exception as exc:  # noqa: BLE001
        logger.exception("Error processing PDF: %s", exc)
        status_str = "processing"

    return {"status": status_str, "chunks_created": document.chunk_count}


@router.get("/rooms/{room_id}/debug/context")
def debug_room_context(
    room_id: str,
    db: Session = Depends(get_db),
) -> dict:
    """
    Debug endpoint: Check what context is available for a room.
    Shows document chunks, transcript chunks, and question embeddings.
    """
    room = db.query(Room).filter_by(id=room_id).first()
    if not room:
        raise HTTPException(status_code=404, detail="Room not found")
    
    # Check documents
    documents = db.query(Document).filter_by(room_id=room_id).all()
    
    # Check vector store
    try:
        # Get document/transcript collection
        collection_name = f"room_{room_id}"
        from chromadb import PersistentClient
        client = PersistentClient(path="./chroma_db")
        
        doc_chunks = []
        transcript_chunks = []
        try:
            collection = client.get_collection(name=collection_name)
            all_items = collection.get(include=["documents", "metadatas"])
            
            for doc, meta in zip(all_items.get("documents", []), all_items.get("metadatas", [])):
                source = meta.get("source", "pdf")
                preview = doc[:200] + "..." if len(doc) > 200 else doc
                if source == "transcript":
                    transcript_chunks.append({"preview": preview, "metadata": meta})
                else:
                    doc_chunks.append({"preview": preview, "metadata": meta})
        except Exception as e:
            logger.warning("Could not get collection: %s", e)
        
        # Get questions collection
        question_count = 0
        try:
            q_collection = client.get_collection(name=f"room_{room_id}_questions")
            question_count = q_collection.count()
        except:
            pass
        
    except Exception as e:
        logger.error("Error checking vector store: %s", e)
        doc_chunks = []
        transcript_chunks = []
        question_count = 0
    
    return {
        "room_id": room_id,
        "room_title": room.title,
        "has_transcript_flag": room.has_transcript,
        "transcript_text_stored": bool(room.transcript_text),
        "transcript_text_preview": room.transcript_text[:500] if room.transcript_text else None,
        "documents_in_db": [{"filename": d.filename, "processed": d.processed, "chunks": d.chunk_count} for d in documents],
        "vector_store": {
            "document_chunks": len(doc_chunks),
            "transcript_chunks": len(transcript_chunks),
            "question_embeddings": question_count,
        },
        "document_chunk_previews": doc_chunks[:3],
        "transcript_chunk_previews": transcript_chunks[:3],
    }


def chunk_transcript(text: str, chunk_size: int = 500, overlap: int = 50) -> list[str]:
    """
    Split transcript into overlapping chunks for better retrieval.
    
    Args:
        text: Raw transcript text.
        chunk_size: Number of words per chunk.
        overlap: Number of overlapping words between chunks.
        
    Returns:
        List of text chunks.
    """
    words = text.split()
    chunks = []
    for i in range(0, len(words), chunk_size - overlap):
        chunk = ' '.join(words[i:i + chunk_size])
        if chunk:
            chunks.append(chunk)
    return chunks


@router.post("/rooms/{room_id}/transcript", response_model=TranscriptResponse)
def upload_transcript(
    room_id: str,
    request: TranscriptRequest,
    x_creator_token: str = Header(..., alias="X-Creator-Token"),
    db: Session = Depends(get_db),
) -> TranscriptResponse:
    """
    Upload a transcript for a room (creator only).
    
    Replaces any existing transcript for this room.
    The transcript is chunked and stored in the vector database for RAG retrieval.
    """
    # Validate room exists
    room = db.query(Room).filter_by(id=room_id).first()
    if not room:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Room not found",
        )
    
    # Validate creator token
    cached_token = ROOM_TOKENS.get(room_id) or room.creator_token
    if x_creator_token != cached_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid creator token",
        )
    
    # Validate transcript
    transcript = request.transcript.strip()
    if not transcript:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Transcript cannot be empty",
        )
    
    # Calculate word count
    word_count = len(transcript.split())
    
    # Chunk the transcript
    chunks = chunk_transcript(transcript)
    
    # Store chunks in vector database
    try:
        chunk_count = vector_store.add_transcript_chunks(
            room_id=room_id,
            chunks=chunks,
        )
    except Exception as exc:
        logger.exception("Error storing transcript chunks: %s", exc)
        # Include error details for debugging
        error_msg = str(exc)
        if "api_key" in error_msg.lower() or "authentication" in error_msg.lower():
            detail = "OpenAI API key not configured or invalid"
        elif "rate" in error_msg.lower():
            detail = "OpenAI API rate limit exceeded, please try again later"
        else:
            detail = f"Failed to process transcript: {error_msg}"
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=detail,
        )
    
    # Update room
    room.has_transcript = True
    room.transcript_text = transcript
    room.transcript_chunk_count = chunk_count
    db.add(room)
    db.commit()
    
    logger.info("Transcript uploaded for room %s: %d words, %d chunks", room_id, word_count, chunk_count)
    
    return TranscriptResponse(
        success=True,
        word_count=word_count,
        message=f"Transcript saved successfully ({chunk_count} chunks created)",
    )





