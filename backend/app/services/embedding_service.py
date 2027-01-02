from __future__ import annotations

import logging
import threading
from collections import OrderedDict
from typing import Any, Callable

from app.core.config import get_settings
from app.core.exceptions import ServiceUnavailableError

logger = logging.getLogger(__name__)


class EmbeddingService:
    """Lazy-loaded singleton embedding service using all-MiniLM-L6-v2 (384-dim).

    Uses the exact same model and L2 normalization for both document chunks and user queries.
    Includes an in-memory LRU cache for query embeddings to avoid redundant CPU work.
    """

    def __init__(self) -> None:
        self.settings = get_settings()
        self._model: Any = None
        self._lock = threading.Lock()
        self._cache_lock = threading.Lock()
        self._query_cache: OrderedDict[str, list[float]] = OrderedDict()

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
                # Prefer cached local model first to avoid unnecessary network calls
                try:
                    self._model = SentenceTransformer(
                        self.model_name,
                        device=self.settings.embedding_device,
                        local_files_only=True,
                    )
                except Exception:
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

    def embed_texts(
        self,
        texts: list[str],
        *,
        batch_size: int = 16,
        progress_cb: Callable[[int, int], None] | None = None,
    ) -> list[list[float]]:
        """Generate L2-normalized embeddings for a list of texts with optional batch progress callback."""
        if not texts:
            return []
        model = self._load_model()
        total = len(texts)
        all_vectors: list[list[float]] = []

        for start in range(0, total, batch_size):
            batch = texts[start : start + batch_size]
            vectors = model.encode(
                batch,
                normalize_embeddings=True,
                show_progress_bar=False,
            )
            batch_list = [vec.tolist() for vec in vectors]
            if batch_list and len(batch_list[0]) != self.dimension:
                raise ServiceUnavailableError(
                    f"Embedding dimension mismatch: expected {self.dimension}, got {len(batch_list[0])}.",
                    code="embedding_dimension_mismatch",
                )
            all_vectors.extend(batch_list)
            if progress_cb is not None:
                progress_cb(min(start + len(batch), total), total)

        return all_vectors

    def embed_query(self, query: str) -> list[float]:
        """Generate normalized embedding for a single user query (with LRU cache)."""
        cache_max = self.settings.rag_embedding_cache_size
        norm_key = f"{self.model_name}::{' '.join(query.strip().lower().split())}"
        if cache_max > 0:
            with self._cache_lock:
                cached = self._query_cache.get(norm_key)
                if cached is not None:
                    self._query_cache.move_to_end(norm_key)
                    return cached

        vec = self.embed_texts([query])[0]
        if cache_max > 0:
            with self._cache_lock:
                self._query_cache[norm_key] = vec
                self._query_cache.move_to_end(norm_key)
                while len(self._query_cache) > cache_max:
                    self._query_cache.popitem(last=False)
        return vec

    def clear_cache(self) -> None:
        with self._cache_lock:
            self._query_cache.clear()

    def is_loaded(self) -> bool:
        return self._model is not None

    def verify_compatibility(self, db: Any = None, *, load_model: bool = True) -> dict[str, Any]:
        """Measure actual embedding dimension and compare against config and database rows."""
        report: dict[str, Any] = {
            "model_name": self.model_name,
            "configured_dimension": self.dimension,
            "actual_dimension": None,
            "normalized": None,
            "model_loaded": self._model is not None,
            "stored_vector_count": 0,
            "dimension_breakdown": [],
            "invalid_vector_count": 0,
            "compatible": False,
            "error": None,
        }
        if load_model or self._model is not None:
            try:
                vec = self.embed_query("dimension compatibility verification probe")
                report["actual_dimension"] = len(vec)
                norm = sum(x * x for x in vec) ** 0.5
                report["normalized"] = abs(norm - 1.0) < 0.02
                report["model_loaded"] = True
            except Exception as exc:
                report["error"] = str(exc)

        if db is not None:
            from sqlalchemy import func, select
            from app.models.document import Embedding

            try:
                total = int(db.scalar(select(func.count(Embedding.id))) or 0)
                report["stored_vector_count"] = total
                rows = db.execute(
                    select(Embedding.model_name, Embedding.dimension, func.count(Embedding.id)).group_by(
                        Embedding.model_name, Embedding.dimension
                    )
                ).all()
                breakdown = [
                    {"model_name": m, "dimension": int(d), "count": int(cnt)} for m, d, cnt in rows
                ]
                report["dimension_breakdown"] = breakdown
                invalid = sum(
                    item["count"]
                    for item in breakdown
                    if item["dimension"] != (report["actual_dimension"] or self.dimension)
                )
                report["invalid_vector_count"] = invalid
            except Exception as exc:
                report["error"] = report["error"] or str(exc)

        dim_ok = (
            report["actual_dimension"] is not None
            and report["actual_dimension"] == self.dimension
        )
        db_ok = report["invalid_vector_count"] == 0
        report["compatible"] = bool(dim_ok and db_ok and report["error"] is None)
        return report


embedding_service = EmbeddingService()
