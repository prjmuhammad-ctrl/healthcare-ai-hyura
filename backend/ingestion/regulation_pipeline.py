"""
Healthcare AI OS - Regulation Ingestion Pipeline
Chunks, embeds, and indexes regulatory documents into vector DB
"""

import hashlib
import re
import uuid
from pathlib import Path
from typing import List, Optional

from loguru import logger

from backend.core.config import settings
from backend.core.models import RegulationChunk, RegulationType
from backend.ocr.pipeline import document_cleaner, ocr_pipeline
from backend.retrieval.vector_store import embedding_manager, vector_db


class RegulationChunker:
    """
    Intelligent chunker for Indonesian healthcare regulations.
    Splits by pasal/ayat/section boundaries, then by character limit.
    """

    PASAL_PATTERN = re.compile(
        r"(Pasal\s+\d+[A-Z]?|BAB\s+[IVXLCDM]+|Bagian\s+\w+|Paragraf\s+\d+)",
        re.IGNORECASE,
    )

    def chunk_regulation(
        self,
        text: str,
        regulation_id: str,
        nama_regulasi: str,
        nomor_regulasi: Optional[str],
        tahun: Optional[int],
        kategori: RegulationType,
        chunk_size: int = 512,
        chunk_overlap: int = 64,
    ) -> List[RegulationChunk]:
        chunks = []

        # Try structural chunking first (by Pasal)
        structural = self._split_by_pasal(text)
        if len(structural) > 2:
            for pasal_title, pasal_text in structural:
                # If pasal is too long, split further
                sub_texts = self._split_by_size(pasal_text, chunk_size, chunk_overlap)
                for i, sub in enumerate(sub_texts):
                    if len(sub.strip()) < 50:
                        continue
                    chunk_id = self._make_chunk_id(regulation_id, pasal_title, i)
                    chunks.append(RegulationChunk(
                        chunk_id=chunk_id,
                        regulation_id=regulation_id,
                        nama_regulasi=nama_regulasi,
                        nomor_regulasi=nomor_regulasi,
                        tahun=tahun,
                        kategori=kategori,
                        pasal=pasal_title,
                        content=f"{pasal_title}\n{sub}".strip(),
                        versi="1.0",
                    ))
        else:
            # Fallback: size-based chunking
            sub_texts = self._split_by_size(text, chunk_size, chunk_overlap)
            for i, sub in enumerate(sub_texts):
                if len(sub.strip()) < 50:
                    continue
                chunk_id = self._make_chunk_id(regulation_id, "chunk", i)
                chunks.append(RegulationChunk(
                    chunk_id=chunk_id,
                    regulation_id=regulation_id,
                    nama_regulasi=nama_regulasi,
                    nomor_regulasi=nomor_regulasi,
                    tahun=tahun,
                    kategori=kategori,
                    content=sub.strip(),
                    versi="1.0",
                ))

        logger.info(f"Chunked '{nama_regulasi}' → {len(chunks)} chunks")
        return chunks

    def _split_by_pasal(self, text: str) -> List[tuple]:
        """Split text by Pasal/BAB/Bagian boundaries."""
        parts = []
        matches = list(self.PASAL_PATTERN.finditer(text))
        if not matches:
            return [("", text)]

        for i, match in enumerate(matches):
            title = match.group(0)
            start = match.start()
            end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
            content = text[start + len(title):end].strip()
            if content:
                parts.append((title, content))
        return parts

    def _split_by_size(self, text: str, chunk_size: int, overlap: int) -> List[str]:
        """Line-preserving character text splitter (keeps PPK/PNPK bullet structure intact)."""
        if len(text) <= chunk_size:
            return [text]

        lines = [ln.rstrip() for ln in text.splitlines() if ln.strip()]
        if not lines:
            return [text]

        chunks: List[str] = []
        current_lines: List[str] = []
        current_len = 0

        for line in lines:
            if current_lines and current_len + len(line) + 1 > chunk_size:
                chunks.append("\n".join(current_lines))
                # Keep last line as overlap when short enough
                if overlap > 0 and len(current_lines[-1]) <= overlap * 2:
                    current_lines = [current_lines[-1]]
                    current_len = len(current_lines[0])
                else:
                    current_lines = []
                    current_len = 0
            current_lines.append(line)
            current_len += len(line) + 1

        if current_lines:
            chunks.append("\n".join(current_lines))

        return chunks

    def _make_chunk_id(self, regulation_id: str, section: str, index: int) -> str:
        raw = f"{regulation_id}::{section}::{index}"
        return hashlib.md5(raw.encode()).hexdigest()


class RegulationIngestionPipeline:
    """
    End-to-end pipeline: file → OCR → clean → chunk → embed → index
    """

    def __init__(self):
        self.chunker = RegulationChunker()

    def ingest_file(
        self,
        file_path: str,
        nama_regulasi: str,
        kategori: RegulationType,
        nomor_regulasi: Optional[str] = None,
        tahun: Optional[int] = None,
        regulation_id: Optional[str] = None,
    ) -> dict:
        """
        Ingest a single regulation file into the vector DB.
        Returns status report.
        """
        reg_id = regulation_id or str(uuid.uuid4())
        logger.info(f"Ingesting regulation: {nama_regulasi} [{reg_id}]")

        # Step 1: Extract text
        raw_text = ocr_pipeline.extract_text_from_file(file_path)
        if not raw_text or len(raw_text.strip()) < 100:
            return {"success": False, "error": "Text extraction failed or too short", "regulation_id": reg_id}

        # Step 2: Clean
        clean_text = document_cleaner.clean(raw_text)

        # Step 3: Chunk
        chunks = self.chunker.chunk_regulation(
            text=clean_text,
            regulation_id=reg_id,
            nama_regulasi=nama_regulasi,
            nomor_regulasi=nomor_regulasi,
            tahun=tahun,
            kategori=kategori,
            chunk_size=settings.chunk_size,
            chunk_overlap=settings.chunk_overlap,
        )

        if not chunks:
            return {"success": False, "error": "No chunks generated", "regulation_id": reg_id}

        # Step 4: Embed (batch)
        texts = [c.content for c in chunks]
        logger.info(f"Embedding {len(texts)} chunks...")
        embeddings = embedding_manager.embed(texts)

        # Step 5: Store in vector DB
        success = vector_db.add_regulation_chunks(chunks, embeddings)

        result = {
            "success": success,
            "regulation_id": reg_id,
            "nama_regulasi": nama_regulasi,
            "chunk_count": len(chunks),
            "text_length": len(clean_text),
        }
        logger.info(f"Ingestion complete: {result}")
        return result

    def ingest_text(
        self,
        text: str,
        nama_regulasi: str,
        kategori: RegulationType,
        nomor_regulasi: Optional[str] = None,
        tahun: Optional[int] = None,
        regulation_id: Optional[str] = None,
    ) -> dict:
        """Ingest raw text directly (no OCR needed)."""
        reg_id = regulation_id or str(uuid.uuid4())
        clean_text = document_cleaner.clean(text)
        chunks = self.chunker.chunk_regulation(
            text=clean_text,
            regulation_id=reg_id,
            nama_regulasi=nama_regulasi,
            nomor_regulasi=nomor_regulasi,
            tahun=tahun,
            kategori=kategori,
        )
        if not chunks:
            return {"success": False, "error": "No chunks", "regulation_id": reg_id}
        embeddings = embedding_manager.embed([c.content for c in chunks])
        success = vector_db.add_regulation_chunks(chunks, embeddings)
        return {
            "success": success,
            "regulation_id": reg_id,
            "chunk_count": len(chunks),
        }


# Singleton
ingestion_pipeline = RegulationIngestionPipeline()
