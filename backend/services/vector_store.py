from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Tuple

import chromadb
from chromadb.api import ClientAPI
from chromadb.api.models import Collection
from openai import OpenAI

logger = logging.getLogger(__name__)


class OpenAIEmbeddingFunction:
    """
    Simple embedding function wrapper for ChromaDB using OpenAI embeddings.
    """

    def __init__(self, model: str = "text-embedding-3-small") -> None:
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            logger.warning("OPENAI_API_KEY not set - embeddings will fail")
            self.client = None
        else:
            self.client = OpenAI(api_key=api_key)
        self.model = model

    def __call__(self, input: List[str]) -> List[List[float]]:
        """
        Generate embeddings for a list of texts.
        """
        if not self.client:
            raise ValueError("OpenAI API key not configured. Set OPENAI_API_KEY environment variable.")
        
        if not input:
            return []
        
        try:
            response = self.client.embeddings.create(model=self.model, input=input)
            return [item.embedding for item in response.data]
        except Exception as e:
            logger.error("OpenAI embedding error: %s", e)
            raise


class VectorStore:
    """
    Wrapper around ChromaDB for per-room collections and RAG retrieval.
    """

    def __init__(self, persist_directory: str = "./chroma_db") -> None:
        os.makedirs(persist_directory, exist_ok=True)
        self._client: ClientAPI = chromadb.PersistentClient(path=persist_directory)
        self._embedding_fn = OpenAIEmbeddingFunction()

    def _get_collection(self, room_id: str) -> Collection:

        collection_name = f"room_{room_id}"
        return self._client.get_or_create_collection(
            name=collection_name,
            embedding_function=self._embedding_fn,
        )

    def collection_exists(self, room_id: str) -> bool:
        """Check if a vector collection exists for the room."""
        try:
            self._client.get_collection(name=f"room_{room_id}")
            return True
        except Exception:
            return False

    def add_chunks(
            self,
            room_id: str,
            document_id: int,
            chunks: List[Dict[str, Any]],
    ) -> int:
        collection = self._get_collection(room_id)
        ids: List[str] = []
        texts: List[str] = []
        metadatas: List[Dict[str, Any]] = []

        for chunk in chunks:
            cid = f"{document_id}_{chunk['page_number']}_{chunk['chunk_index']}"
            ids.append(cid)
            texts.append(chunk["chunk_text"])
            metadatas.append(
                {
                    "room_id": room_id,
                    "document_id": document_id,
                    "page_number": chunk["page_number"],
                    "chunk_index": chunk["chunk_index"],
                    "source": "pdf",
                }
            )

        if not texts:
            return 0

        collection.add(ids=ids, documents=texts, metadatas=metadatas)
        logger.info("Added %d chunks to vector store for room %s", len(texts), room_id)
        return len(texts)

    def add_transcript_chunks(
            self,
            room_id: str,
            chunks: List[str],
    ) -> int:
        """
        Add transcript chunks to a room collection.
        Replaces any existing transcript chunks for this room.
        
        Args:
            room_id: Room identifier.
            chunks: List of transcript text chunks.
            
        Returns:
            Number of chunks added.
        """
        collection = self._get_collection(room_id)
        
        # Remove existing transcript chunks first (replace mode)
        # Use ID prefix matching instead of metadata filter (more reliable)
        try:
            # Get all items and filter by ID prefix for transcript chunks
            all_items = collection.get()
            if all_items and all_items.get("ids"):
                transcript_ids = [
                    id for id in all_items["ids"] 
                    if id.startswith("transcript_")
                ]
                if transcript_ids:
                    collection.delete(ids=transcript_ids)
                    logger.info("Removed %d old transcript chunks for room %s", len(transcript_ids), room_id)
        except Exception as e:
            logger.warning("Could not remove old transcript chunks: %s", e)
        
        if not chunks:
            return 0
        
        ids: List[str] = []
        texts: List[str] = []
        metadatas: List[Dict[str, Any]] = []
        
        for idx, chunk_text in enumerate(chunks):
            # Skip empty chunks
            if not chunk_text or not chunk_text.strip():
                continue
            cid = f"transcript_{room_id}_{idx}"
            ids.append(cid)
            texts.append(chunk_text)
            metadatas.append(
                {
                    "room_id": room_id,
                    "source": "transcript",
                    "chunk_index": idx,
                }
            )
        
        if not texts:
            logger.warning("No valid transcript chunks to add for room %s", room_id)
            return 0
        
        collection.add(ids=ids, documents=texts, metadatas=metadatas)
        logger.info("Added %d transcript chunks to vector store for room %s", len(texts), room_id)
        return len(texts)

    def search(
            self,
            room_id: str,
            query: str,
            n_results: int = 5,
    ) -> Dict[str, Any]:
        """
        Search and return raw dictionary needed by LLMService.
        """
        if not self.collection_exists(room_id):
            return {"documents": [], "distances": [], "metadatas": []}

        collection = self._get_collection(room_id)
        if collection.count() == 0:
            return {"documents": [], "distances": [], "metadatas": []}

        # ChromaDB will call our OpenAIEmbeddingFunction.__call__ internally here
        results = collection.query(
            query_texts=[query],
            n_results=n_results,
        )

        return {
            "documents": results.get("documents", [[]])[0],
            "distances": results.get("distances", [[]])[0],
            "metadatas": results.get("metadatas", [[]])[0],
        }

    # ==================== Question Similarity Detection ====================
    
    def _get_questions_collection(self, room_id: str) -> Collection:
        """Get or create a Chroma collection for question embeddings in a room."""
        collection_name = f"room_{room_id}_questions"
        return self._client.get_or_create_collection(
            name=collection_name,
            embedding_function=self._embedding_fn,
        )
    
    def add_question_embedding(
            self,
            room_id: str,
            question_id: str,
            question_text: str,
            status: str = "pending",
            answer: str | None = None,
    ) -> None:
        """
        Store a question embedding for similarity detection.
        
        Args:
            room_id: Room identifier.
            question_id: Question UUID.
            question_text: The question text to embed.
            status: Question status (pending/answered).
            answer: The answer if status is answered.
        """
        collection = self._get_questions_collection(room_id)
        
        metadata = {
            "room_id": room_id,
            "question_id": question_id,
            "status": status,
        }
        if answer:
            # Store answer in metadata for quick retrieval (truncated if too long)
            metadata["answer"] = answer[:1000] if len(answer) > 1000 else answer
        
        # Upsert - update if exists, insert if not
        try:
            collection.upsert(
                ids=[question_id],
                documents=[question_text],
                metadatas=[metadata],
            )
            logger.info("Stored question embedding for %s in room %s", question_id, room_id)
        except Exception as e:
            logger.error("Failed to store question embedding: %s", e)
            raise
    
    def update_question_status(
            self,
            room_id: str,
            question_id: str,
            status: str,
            answer: str | None = None,
    ) -> None:
        """
        Update the status and answer of a stored question embedding.
        """
        collection = self._get_questions_collection(room_id)
        
        try:
            # Get existing document
            existing = collection.get(ids=[question_id])
            if not existing or not existing.get("documents"):
                logger.warning("Question %s not found in embeddings", question_id)
                return
            
            metadata = existing["metadatas"][0] if existing.get("metadatas") else {}
            metadata["status"] = status
            if answer:
                metadata["answer"] = answer[:1000] if len(answer) > 1000 else answer
            
            collection.update(
                ids=[question_id],
                metadatas=[metadata],
            )
            logger.info("Updated question %s status to %s", question_id, status)
        except Exception as e:
            logger.error("Failed to update question status: %s", e)
    
    def find_similar_questions(
            self,
            room_id: str,
            question_text: str,
            exclude_id: str | None = None,
            similarity_threshold: float = 0.85,
            n_results: int = 5,
    ) -> List[Dict[str, Any]]:
        """
        Find questions similar to the given text.
        
        Args:
            room_id: Room identifier.
            question_text: The question to compare against.
            exclude_id: Question ID to exclude from results (e.g., the question itself).
            similarity_threshold: Minimum similarity score (0-1, higher = more similar).
            n_results: Maximum number of results.
            
        Returns:
            List of similar questions with metadata and similarity scores.
        """
        collection = self._get_questions_collection(room_id)
        
        if collection.count() == 0:
            return []
        
        try:
            results = collection.query(
                query_texts=[question_text],
                n_results=n_results + 1,  # +1 in case we need to exclude self
            )
        except Exception as e:
            logger.error("Error searching similar questions: %s", e)
            return []
        
        similar = []
        documents = results.get("documents", [[]])[0]
        distances = results.get("distances", [[]])[0]
        metadatas = results.get("metadatas", [[]])[0]
        
        for doc, dist, meta in zip(documents, distances, metadatas):
            question_id = meta.get("question_id")
            
            # Skip if this is the question we're excluding
            if exclude_id and question_id == exclude_id:
                continue
            
            # Convert L2 distance to similarity score (ChromaDB uses L2 by default)
            # L2 distance ranges roughly 0-2 for normalized embeddings
            # similarity = 1 - (distance / 2) gives us 0-1 range
            similarity = max(0, 1 - (dist / 2))
            
            if similarity >= similarity_threshold:
                similar.append({
                    "question_id": question_id,
                    "question_text": doc,
                    "similarity": similarity,
                    "status": meta.get("status", "pending"),
                    "answer": meta.get("answer"),
                })
        
        return similar


vector_store = VectorStore()
