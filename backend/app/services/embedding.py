"""Embedding service - singleton for sentence-transformers model."""

import numpy as np
from loguru import logger
from sentence_transformers import SentenceTransformer

from app.config import settings
from app.matching.normalize import normalize


class EmbeddingService:
    """Singleton service for generating embeddings."""

    _instance = None
    _model = None

    def __new__(cls):
        """Ensure singleton pattern."""
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self):
        """Initialize embedding service."""
        if self._model is None:
            logger.info(f"Loading embedding model: {settings.embedding_model}")
            self._model = SentenceTransformer(settings.embedding_model)
            logger.info("Embedding model loaded successfully")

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
        embedding = self._model.encode(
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

        embeddings = self._model.encode(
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


def __getattr__(name: str):
    """``embedding_service`` is created on first use, not at import (the model is large:
    importing this module, e.g. in tests, must not load or download it)."""
    if name == "embedding_service":
        return EmbeddingService()  # singleton: same instance every time
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
