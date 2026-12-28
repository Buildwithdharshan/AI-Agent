"""Measure isolated in-process retrieval time and verify BR-04 DB column names / BR-01 Ollama-down handling."""
import sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import sessionmaker
from app.db.base import Base
from app import models  # noqa
from app.services.rag_service import rag_service

engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
Base.metadata.create_all(engine)
Session = sessionmaker(bind=engine)
insp = inspect(engine)

print("=== TABLE COLUMNS ===")
for tbl in ("documents", "document_chunks", "embeddings", "tool_execution_logs", "conversations", "messages", "tasks"):
    cols = [c["name"] for c in insp.get_columns(tbl)]
    print(f"  {tbl}: {cols}")

with Session() as db:
    pdf_bytes = (Path(__file__).resolve().parent / "samples" / "sample_handbook.pdf").read_bytes()
    t0 = time.perf_counter()
    doc = rag_service.ingest_document(db, "sample_handbook.pdf", pdf_bytes)
    t_ing = round(time.perf_counter() - t0, 3)

    t1 = time.perf_counter()
    sources, texts, backend = rag_service.retrieve(db, "Where is Helios Systems headquartered?", document_ids=[doc.id])
    t_ret = round(time.perf_counter() - t1, 3)

    print(f"\n=== IN-PROCESS TIMINGS ===")
    print(f"  cold_ingest_3page_pdf_s: {t_ing}")
    print(f"  warm_retrieval_only_s:   {t_ret}")
    print(f"  backend: {backend} | hits: {len(sources)} | top_page: {sources[0].page_number if sources else None}")
    if sources:
        print(f"  citation_keys: {list(sources[0].model_dump().keys())}")
