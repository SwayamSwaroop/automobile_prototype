"""
Gemini embedding client for the RAG module.

What this does
--------------
Turns text into embedding vectors using Google's ``gemini-embedding-001`` model.
It provides three operations: embed a batch of document chunks, embed a single
search query, and embed one arbitrary string. Vectors are L2-normalised so that
cosine similarity behaves consistently at the reduced output dimension we use.

Why it exists
-------------
Retrieval works by comparing the embedding of a question against the embeddings
of stored chunks. Documents and queries are embedded with different "task types"
(a Gemini feature) which measurably improves retrieval quality. The client is
created lazily by ``RagService`` — never at import time — so a missing API key can
never crash application startup.
"""

from __future__ import annotations

import logging
import math

from google import genai
from google.genai import types

from apps.settings.config import Settings

logger = logging.getLogger("rag.embedding")


class GeminiEmbeddingClient:
    """Async wrapper around the Gemini embeddings API."""

    # Gemini can embed several inputs per request; we cap batch size to stay
    # well within request limits while keeping ingestion fast.
    BATCH_SIZE = 100

    def __init__(self, app_settings: Settings) -> None:
        if not app_settings.gemini_api_key:
            raise RuntimeError(
                "GEMINI_API_KEY is not set; the embedding client cannot start."
            )

        self._settings = app_settings
        self._client = genai.Client(api_key=app_settings.gemini_api_key)
        self.model_name = app_settings.gemini_embedding_model
        self.dimension = app_settings.rag_embedding_dimension

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Embed many chunks for storage (task type: retrieval document)."""

        return await self._embed_many(
            texts=texts,
            task_type="RETRIEVAL_DOCUMENT",
        )

    async def embed_query(self, query: str) -> list[float]:
        """Embed one search query (task type: retrieval query)."""

        vectors = await self._embed_many(
            texts=[query],
            task_type="RETRIEVAL_QUERY",
        )
        return vectors[0]

    async def _embed_many(
        self,
        *,
        texts: list[str],
        task_type: str,
    ) -> list[list[float]]:
        """Embed a list of texts in batches and return one vector per text."""

        if not texts:
            return []

        all_vectors: list[list[float]] = []

        for start in range(0, len(texts), self.BATCH_SIZE):
            batch = texts[start : start + self.BATCH_SIZE]

            response = await self._client.aio.models.embed_content(
                model=self.model_name,
                contents=batch,
                config=types.EmbedContentConfig(
                    task_type=task_type,
                    output_dimensionality=self.dimension,
                ),
            )

            if not response.embeddings:
                raise RuntimeError(
                    "Gemini returned no embeddings for the requested batch."
                )

            for embedding in response.embeddings:
                vector = [float(value) for value in embedding.values]

                if len(vector) != self.dimension:
                    raise RuntimeError(
                        "Embedding dimension mismatch: expected "
                        f"{self.dimension}, received {len(vector)}."
                    )

                all_vectors.append(self._normalise(vector))

        return all_vectors

    @staticmethod
    def _normalise(vector: list[float]) -> list[float]:
        """Scale a vector to unit length so cosine similarity is well-behaved.

        Gemini does not automatically normalise embeddings when a reduced output
        dimension is requested, so we do it here.
        """

        magnitude = math.sqrt(sum(value * value for value in vector))

        if magnitude == 0.0:
            return vector

        return [value / magnitude for value in vector]
