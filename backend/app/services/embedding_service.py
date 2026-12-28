from __future__ import annotations

import logging
import threading
from typing import Any

from app.core.config import get_settings
from app.core.exceptions import ServiceUnavailableError

logger = logging.getLogger(__name__)


class EmbeddingService:
    """Lazy-loaded singleton embedding service using all-MiniLM-L6-v2 (384-dim).

    Uses the exact same model and normalization for both document chunks and user queries.
    """

    def __init__(self) -> None:
        self.settings = get_settings()
        self._model: Any = None
        self._lock = threading.Lock()

    @property
    def model_name(self) -> str:
        return self.settings.embedding_model

    @property
    def dimension(self) -> int:
        return self.settings.embedding_dimension

    def _load_model(self) -> Any:
        if self._model is not None:
            return self._model
        with self._lock:
            if self._model is not None:
                return self._model
            try:
                from sentence_transformers import SentenceTransformer

                logger.info(
                    "Loading embedding model '%s' on device '%s'...",
                    self.model_name,
                    self.settings.embedding_device,
                )
                self._model = SentenceTransformer(
                    self.model_name,
                    device=self.settings.embedding_device,
                )
                logger.info("Embedding model loaded successfully.")
                return self._model
            except ImportError as exc:
                raise ServiceUnavailableError(
                    "sentence-transformers is not installed. Install backend dependencies from requirements.txt.",
                    code="embedding_dependency_missing",
                ) from exc
            except Exception as exc:
                raise ServiceUnavailableError(
                    f"Failed to load embedding model '{self.model_name}': {exc}",
                    code="embedding_model_error",
                ) from exc

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Generate L2-normalized 384-dimensional embeddings for a batch of texts."""
        if not texts:
            return []
        model = self._load_model()
        vectors = model.encode(
            texts,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        result = [vec.tolist() for vec in vectors]
        if result and len(result[0]) != self.dimension:
            raise ServiceUnavailableError(
                f"Embedding dimension mismatch: expected {self.dimension}, got {len(result[0])}.",
                code="embedding_dimension_mismatch",
            )
        return result

    def embed_query(self, query: str) -> list[float]:
        """Generate normalized embedding for a single user query."""
        return self.embed_texts([query])[0]

    def is_loaded(self) -> bool:
        return self._model is not None


embedding_service = EmbeddingService()
