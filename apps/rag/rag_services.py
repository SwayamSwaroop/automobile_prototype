"""
RagService — the orchestrator of the RAG module.

What this does
--------------
Ties every RAG piece together behind one object that the application loads once
at startup and stores on ``app.state``:

- ``load`` / ``close`` : create and dispose the Gemini clients, and verify the
                         database is reachable (mirrors how WhisperService loads).
- ``ingest_document`` : save an upload, extract + chunk + embed it, store chunks.
- ``answer``          : return a complete grounded answer (with citations).
- ``answer_stream``   : yield the grounded answer sentence-by-sentence, which is
                        what the voice layer feeds into Piper text-to-speech.

Both answer paths first consult the semantic cache for a near-identical past
question, and both write a lightweight query-log row for observability.

Why it exists
-------------
The rest of the app (and the future voice pipeline) should depend on ONE small,
stable interface — a question in, an answer out — without knowing about
embeddings, pgvector, prompts, or Gemini. That clean seam is what makes this
module plug-and-play and independently testable. The database session is passed
in per request (FastAPI dependency), while the expensive Gemini clients live on
this long-lived service.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import AsyncIterator
from typing import Optional

from fastapi import UploadFile
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from apps.rag import rag_cache, rag_ingestion
from apps.rag.rag_constants import (
    DOCUMENT_STATUS_FAILED,
    DOCUMENT_STATUS_INDEXED,
    DOCUMENT_STATUS_INDEXING,
    QUERY_STATUS_FAILED,
    QUERY_STATUS_SUCCESS,
    response_message,
)
from apps.rag.rag_embedding import GeminiEmbeddingClient
from apps.rag.rag_llm import GeminiLLMClient
from apps.rag.rag_models import RagChunk, RagDocument, RagQueryLog
from apps.rag.rag_retriever import build_citations, retrieve_relevant_chunks
from apps.rag.rag_schemas import DocumentUploadData, RagAnswer
from apps.rag.rag_text import (
    detect_language,
    ensure_terminated,
    sanitize_for_speech,
)
from apps.settings.config import Settings
from apps.settings.databases.postgres_db_connection import async_engine

logger = logging.getLogger("rag.service")

# Marks the end of a sentence so we can emit whole sentences to the voice layer
# as they stream in: a Latin terminator (. ! ?) followed by whitespace, a Hindi
# danda (। ॥) on its own, or a line break.
_SENTENCE_BOUNDARY = re.compile(r"[.!?](?=\s)|[।॥]|\n")


class RagService:
    """Long-lived service holding the Gemini clients and RAG orchestration."""

    def __init__(self, app_settings: Settings) -> None:
        self._settings = app_settings
        self._embedding_client: Optional[GeminiEmbeddingClient] = None
        self._llm_client: Optional[GeminiLLMClient] = None
        self._ready = False

    @property
    def is_ready(self) -> bool:
        """True only when the clients are loaded and the database is reachable."""

        return self._ready

    async def load(self) -> None:
        """Initialise the Gemini clients and confirm database connectivity.

        This never raises: any problem (feature disabled, missing key, database
        down) is logged and leaves the service "not ready" so the application
        still boots and the voice/STT features keep working. Health checks and
        the RAG endpoints report the unavailable state.
        """

        if not self._settings.rag_enabled:
            logger.warning("RAG is disabled (rag_enabled=False); service not loaded.")
            return

        try:
            self._embedding_client = GeminiEmbeddingClient(self._settings)
            self._llm_client = GeminiLLMClient(self._settings)

            # Confirm the database is reachable before declaring readiness.
            async with async_engine.connect() as connection:
                await connection.execute(text("SELECT 1"))

            self._ready = True
            logger.info(
                "RAG service ready | embedding=%s chat=%s",
                self._embedding_client.model_name,
                self._llm_client.model_name,
            )
        except Exception:
            self._ready = False
            logger.exception(
                "RAG service failed to load; RAG endpoints will report "
                "unavailable until the database and GEMINI_API_KEY are set."
            )

    async def close(self) -> None:
        """Release references to the Gemini clients on shutdown."""

        self._embedding_client = None
        self._llm_client = None
        self._ready = False
        logger.info("RAG service stopped.")

    # ------------------------------------------------------------------
    # Ingestion
    # ------------------------------------------------------------------

    async def ingest_document(
        self,
        *,
        db: AsyncSession,
        file: UploadFile,
        module_name: Optional[str] = None,
    ) -> DocumentUploadData:
        """Save, extract, chunk, embed and store one uploaded document.

        The document row is created first with status INDEXING so progress is
        visible; on success it flips to INDEXED, and on any failure to FAILED with
        the error recorded. Commits happen here so the method is self-contained.
        """

        self._ensure_ready()

        document: Optional[RagDocument] = None

        try:
            extension = rag_ingestion.validate_supported_file(file.filename or "")
            file_path, saved_name, size_bytes = await rag_ingestion.save_upload(file)

            document = RagDocument(
                source_name=file.filename or saved_name,
                source_type=extension.replace(".", "").upper(),
                module_name=module_name,
                file_path=file_path,
                file_mime_type=file.content_type,
                file_size_bytes=size_bytes,
                status=DOCUMENT_STATUS_INDEXING,
                total_chunks=0,
            )
            db.add(document)
            await db.flush()

            raw_text = rag_ingestion.extract_text(
                file_path=file_path,
                extension=extension,
            )
            cleaned = rag_ingestion.clean_text(raw_text)

            if not cleaned:
                raise ValueError("No readable text found in the uploaded document.")

            chunks = rag_ingestion.chunk_text(cleaned)

            if not chunks:
                raise ValueError("The document produced no chunks to index.")

            # Embed all chunks in batches, then persist them with their vectors.
            embeddings = await self._embedding_client.embed_documents(chunks)

            for index, (chunk_body, vector) in enumerate(
                zip(chunks, embeddings), start=1
            ):
                db.add(
                    RagChunk(
                        document_id=document.document_id,
                        module_name=module_name,
                        chunk_index=index,
                        chunk_title=rag_ingestion.make_chunk_title(chunk_body, index),
                        chunk_text=chunk_body,
                        token_estimate=rag_ingestion.estimate_tokens(chunk_body),
                        embedding=vector,
                        chunk_metadata={
                            "source_name": document.source_name,
                            "source_type": document.source_type,
                            "file_path": file_path,
                            "embedding_model": self._embedding_client.model_name,
                        },
                    )
                )

            document.status = DOCUMENT_STATUS_INDEXED
            document.total_chunks = len(chunks)
            await db.commit()

            logger.info(
                "Ingested document | document_id=%s chunks=%s",
                document.document_id,
                len(chunks),
            )

            return DocumentUploadData(
                document_id=document.document_id,
                source_name=document.source_name,
                source_type=document.source_type,
                module_name=document.module_name,
                total_chunks=document.total_chunks,
                status=document.status,
            )
        except ValueError as exc:
            # Expected validation problems (unsupported file type, empty document,
            # no chunks). These become a 400 at the API; log a tidy warning rather
            # than a full traceback, and record the failure if a row was created.
            await db.rollback()
            logger.warning(
                "Document ingestion rejected | filename=%s | %s",
                file.filename,
                exc,
            )
            await self._mark_document_failed(db, document, exc)
            raise
        except Exception as exc:
            # Genuinely unexpected failures (I/O, database, Gemini) keep the full
            # traceback so they can be diagnosed.
            await db.rollback()
            logger.exception("Document ingestion failed | filename=%s", file.filename)
            await self._mark_document_failed(db, document, exc)
            raise

    # ------------------------------------------------------------------
    # Question answering — non-streaming
    # ------------------------------------------------------------------

    async def answer(
        self,
        *,
        db: AsyncSession,
        question: str,
        module_name: Optional[str] = None,
        top_k: Optional[int] = None,
    ) -> RagAnswer:
        """Return a complete grounded answer, using the cache when possible."""

        self._ensure_ready()
        started_at = time.perf_counter()
        effective_top_k = top_k or self._settings.rag_top_k
        language = detect_language(question)

        try:
            question_embedding = await self._embedding_client.embed_query(question)

            # 1) Try the semantic cache first (fast path).
            cached = await rag_cache.find_cached_answer(
                db=db,
                question_embedding=question_embedding,
            )
            if cached is not None:
                await self._log_query(
                    db=db,
                    question=question,
                    answer=cached,
                    served_from_cache=True,
                    retrieved_chunk_count=0,
                    started_at=started_at,
                    status=QUERY_STATUS_SUCCESS,
                )
                await db.commit()
                return RagAnswer(
                    question=question,
                    answer=cached,
                    language=language,
                    served_from_cache=True,
                    retrieved_chunk_count=0,
                    citations=[],
                )

            # 2) Full RAG: retrieve context, then generate a grounded answer.
            chunks = await retrieve_relevant_chunks(
                db=db,
                query_embedding=question_embedding,
                top_k=effective_top_k,
                module_name=module_name,
            )

            if not chunks:
                answer_text = response_message("no_data", language)
            else:
                answer_text = await self._llm_client.generate_answer(
                    question=question,
                    retrieved_chunks=chunks,
                    answer_language=language,
                    no_data_message=response_message("no_data", language),
                )

            # 3) Cache the fresh answer and log the query.
            if chunks:
                await rag_cache.store_cached_answer(
                    db=db,
                    question=question,
                    question_embedding=question_embedding,
                    answer=answer_text,
                )

            await self._log_query(
                db=db,
                question=question,
                answer=answer_text,
                served_from_cache=False,
                retrieved_chunk_count=len(chunks),
                started_at=started_at,
                status=QUERY_STATUS_SUCCESS,
            )
            await db.commit()

            return RagAnswer(
                question=question,
                answer=answer_text,
                language=language,
                served_from_cache=False,
                retrieved_chunk_count=len(chunks),
                citations=build_citations(chunks),
            )
        except Exception as exc:
            await db.rollback()
            logger.exception("Answer generation failed.")
            await self._log_query(
                db=db,
                question=question,
                answer=None,
                served_from_cache=False,
                retrieved_chunk_count=0,
                started_at=started_at,
                status=QUERY_STATUS_FAILED,
                error_message=str(exc)[:2000],
            )
            await db.commit()
            raise

    # ------------------------------------------------------------------
    # Question answering — streaming (for voice / Piper TTS)
    # ------------------------------------------------------------------

    async def answer_stream(
        self,
        *,
        db: AsyncSession,
        question: str,
        module_name: Optional[str] = None,
        top_k: Optional[int] = None,
    ) -> AsyncIterator[str]:
        """Yield the grounded answer one whole sentence at a time.

        The voice layer consumes this and pushes each sentence into Piper so the
        worker starts hearing the reply after the first sentence rather than
        waiting for the whole paragraph. Cache hits are replayed the same way.
        """

        started_at = time.perf_counter()
        effective_top_k = top_k or self._settings.rag_top_k
        language = detect_language(question)

        try:
            self._ensure_ready()

            question_embedding = await self._embedding_client.embed_query(question)

            # Fast path: replay a cached answer as clean spoken sentences.
            cached = await rag_cache.find_cached_answer(
                db=db,
                question_embedding=question_embedding,
            )
            if cached is not None:
                for sentence in self._prepare_sentences(cached):
                    yield sentence
                await self._log_query(
                    db=db,
                    question=question,
                    answer=cached,
                    served_from_cache=True,
                    retrieved_chunk_count=0,
                    started_at=started_at,
                    status=QUERY_STATUS_SUCCESS,
                )
                await db.commit()
                return

            # Full RAG path.
            chunks = await retrieve_relevant_chunks(
                db=db,
                query_embedding=question_embedding,
                top_k=effective_top_k,
                module_name=module_name,
            )

            if not chunks:
                no_data = response_message("no_data", language)
                yield ensure_terminated(sanitize_for_speech(no_data))
                await self._log_query(
                    db=db,
                    question=question,
                    answer=no_data,
                    served_from_cache=False,
                    retrieved_chunk_count=0,
                    started_at=started_at,
                    status=QUERY_STATUS_SUCCESS,
                )
                await db.commit()
                return

            # Stream from Gemini, emitting clean complete sentences and collecting
            # the raw text so we can cache and log it once the stream finishes.
            buffer = ""
            full_answer_parts: list[str] = []

            async for fragment in self._llm_client.stream_answer(
                question=question,
                retrieved_chunks=chunks,
                answer_language=language,
                no_data_message=response_message("no_data", language),
            ):
                full_answer_parts.append(fragment)
                buffer += fragment
                sentences, buffer = self._pop_complete_sentences(buffer)
                for sentence in sentences:
                    spoken = ensure_terminated(sanitize_for_speech(sentence))
                    if spoken:
                        yield spoken

            # Emit whatever is left over as the final sentence.
            remainder = sanitize_for_speech(buffer)
            if remainder:
                yield ensure_terminated(remainder)

            full_answer = "".join(full_answer_parts).strip()

            await rag_cache.store_cached_answer(
                db=db,
                question=question,
                question_embedding=question_embedding,
                answer=full_answer,
            )
            await self._log_query(
                db=db,
                question=question,
                answer=full_answer,
                served_from_cache=False,
                retrieved_chunk_count=len(chunks),
                started_at=started_at,
                status=QUERY_STATUS_SUCCESS,
            )
            await db.commit()
        except Exception as exc:
            # Speak a short system-error message instead of failing silently.
            logger.exception("Streaming answer failed.")
            await db.rollback()
            try:
                await self._log_query(
                    db=db,
                    question=question,
                    answer=None,
                    served_from_cache=False,
                    retrieved_chunk_count=0,
                    started_at=started_at,
                    status=QUERY_STATUS_FAILED,
                    error_message=str(exc)[:2000],
                )
                await db.commit()
            except Exception:
                logger.exception("Failed to record the streaming error.")
            yield ensure_terminated(
                sanitize_for_speech(response_message("system_error", language))
            )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _ensure_ready(self) -> None:
        """Raise if the service is not fully loaded (converted to 503 by the API)."""

        if not self._ready or self._embedding_client is None or self._llm_client is None:
            raise RuntimeError("RAG service is not ready.")

    async def _mark_document_failed(
        self,
        db: AsyncSession,
        document: Optional[RagDocument],
        error: Exception,
    ) -> None:
        """Best-effort: record a FAILED status on the document row if it exists."""

        if document is None or document.document_id is None:
            return

        document.status = DOCUMENT_STATUS_FAILED
        document.error_message = str(error)[:2000]
        db.add(document)
        await db.commit()

    async def _log_query(
        self,
        *,
        db: AsyncSession,
        question: str,
        answer: Optional[str],
        served_from_cache: bool,
        retrieved_chunk_count: int,
        started_at: float,
        status: str,
        error_message: Optional[str] = None,
    ) -> None:
        """Write one query-log row (best-effort observability)."""

        elapsed_ms = int((time.perf_counter() - started_at) * 1000)
        db.add(
            RagQueryLog(
                question=question,
                answer=answer,
                served_from_cache=served_from_cache,
                retrieved_chunk_count=retrieved_chunk_count,
                response_time_ms=elapsed_ms,
                status=status,
                error_message=error_message,
            )
        )
        await db.flush()

    @staticmethod
    def _pop_complete_sentences(buffer: str) -> tuple[list[str], str]:
        """Pull all complete sentences out of a growing buffer.

        Returns the finished sentences and the leftover text that has not yet
        reached a sentence boundary.
        """

        sentences: list[str] = []

        while True:
            match = _SENTENCE_BOUNDARY.search(buffer)
            if not match:
                break
            end = match.end()
            sentence = buffer[:end].strip()
            if sentence:
                sentences.append(sentence)
            buffer = buffer[end:]

        return sentences, buffer

    @classmethod
    def _prepare_sentences(cls, text_value: str) -> list[str]:
        """Split a full answer into clean, speech-ready sentences (cache replay)."""

        raw_sentences, remainder = cls._pop_complete_sentences(text_value)
        remainder = remainder.strip()
        if remainder:
            raw_sentences.append(remainder)

        if not raw_sentences:
            raw_sentences = [text_value]

        prepared: list[str] = []
        for sentence in raw_sentences:
            spoken = ensure_terminated(sanitize_for_speech(sentence))
            if spoken:
                prepared.append(spoken)

        return prepared
