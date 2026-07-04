from __future__ import annotations

import logging
from typing import List, Tuple

from pypdf import PdfReader
from langchain.text_splitter import RecursiveCharacterTextSplitter

logger = logging.getLogger(__name__)


def extract_text_from_pdf(file_path: str) -> List[Tuple[int, str]]:

    pages: List[Tuple[int, str]] = []
    with open(file_path, "rb") as f:
        reader = PdfReader(f)
        for i, page in enumerate(reader.pages):
            text = page.extract_text() or ""
            pages.append((i + 1, text))
    logger.info("Extracted text from %d pages", len(pages))
    return pages


def chunk_text(
    pages: List[Tuple[int, str]],
    chunk_size: int = 1000,
    chunk_overlap: int = 200,
) -> List[dict]:

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        length_function=len,
    )

    chunks: List[dict] = []
    for page_number, text in pages:
        if not text.strip():
            continue
        page_chunks = splitter.split_text(text)
        for idx, chunk in enumerate(page_chunks):
            chunks.append(
                {
                    "page_number": page_number,
                    "chunk_index": idx,
                    "chunk_text": chunk,
                }
            )

    logger.info("Created %d chunks from PDF text", len(chunks))
    return chunks





