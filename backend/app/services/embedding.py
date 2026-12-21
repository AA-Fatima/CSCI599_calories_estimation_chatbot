"""Embedding service for the sentence-transformers model.

The model is loaded lazily, on the first ``encode`` / ``encode_batch`` call, never at
import: importing the app (tests, CI, alembic, scripts) must not load or download it,
and ``sentence_transformers`` (which imports torch) is imported only then too.
"""

import threading

import numpy as np
from loguru import logger

from app.config import settings
from app.matching.normalize import normalize


class EmbeddingService:
    """Generates embeddings; the model is loaded on first use (thread-safe, once)."""

    def __init__(self, model_name: str | None = None):
        self.model_name = model_name or settings.embedding_model
        self._model = None
        self._lock = threading.Lock()

    @property
    def loaded(self) -> bool:
        return self._model is not None

    @property
    def model(self):
        # encode() runs in worker threads (asyncio.to_thread), so guard the first load.
        if self._model is None:
            with self._lock:
                if self._model is None:
                    from sentence_transformers import SentenceTransformer

                    logger.info(f"Loading embedding model: {self.model_name}")
                    self._model = SentenceTransformer(self.model_name)
                    logger.info("Embedding model loaded successfully")
        return self._model

    # Every text is normalized here (app/matching/normalize.py), so the seed, the chat
    # pipeline and the admin routes always embed the same form of a name.

    def encode(self, text: str) -> list[float]:
        """
        Generate embedding for a single text (normalized first).

        Args:
            text: Input text

        Returns:
            Embedding vector as list of floats
        """
        embedding = self.model.encode(
            normalize(text), convert_to_numpy=True, show_progress_bar=False
        )
        return embedding.tolist()

    def encode_batch(self, texts: list[str], batch_size: int = 32) -> list[list[float]]:
        """
        Generate embeddings for multiple texts (normalized first).

        Args:
            texts: List of input texts
            batch_size: Batch size for processing

        Returns:
            List of embedding vectors
        """
        if not texts:
            return []

        embeddings = self.model.encode(
            [normalize(t) for t in texts],
            convert_to_numpy=True,
            batch_size=batch_size,
            show_progress_bar=len(texts) > 100,
        )
        return [emb.tolist() for emb in embeddings]

    def cosine_similarity(self, embedding1: list[float], embedding2: list[float]) -> float:
        """
        Calculate cosine similarity between two embeddings.

        Args:
            embedding1: First embedding
            embedding2: Second embedding

        Returns:
            Similarity score (0 to 1)
        """
        vec1 = np.array(embedding1)
        vec2 = np.array(embedding2)

        dot_product = np.dot(vec1, vec2)
        norm1 = np.linalg.norm(vec1)
        norm2 = np.linalg.norm(vec2)

        if norm1 == 0 or norm2 == 0:
            return 0.0

        return float(dot_product / (norm1 * norm2))


# One shared instance; creating it is cheap (no model until the first encode).
embedding_service = EmbeddingService()
