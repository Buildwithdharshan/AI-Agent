# AI Personal Assistant — QA Audit Report

**Audit Date:** 2026-12-28  
**Mode:** Audit only (no source code modified, deleted, or refactored)  
**Test Environment:** Isolated SQLite database (`audit/assistant_test_v2.db`) on port `8002` with synthetic sample files in `audit/samples/`. User's real database (`backend/data/assistant.db`) was **not** touched.  
**BRD File:** No BRD file found in the project folder, so this audit checks against the requirements in your prompt.

---

## 1. Summary Counts

### MVP Requirements (15 items: BR-01–BR-09, BR-16–BR-21)
| Status | Count | IDs |
|---|---:|---|
| **PASS** | 2 | BR-08, BR-09 |
| **PARTIAL** | 4 | BR-01, BR-03, BR-05, BR-06 |
| **FAIL** | 7 | BR-02, BR-04, BR-07, BR-17, BR-19, BR-20, BR-21 |
| **MISSING** | 1 | BR-18 |
| **NOT TESTED** | 1 | BR-16 |

### Phase 2 & 3 Requirements (8 items: BR-10–BR-15, BR-22, BR-23)
| Status | Count | IDs |
|---|---:|---|
| **PASS** | 3 | BR-10, BR-11, BR-12 |
| **PARTIAL** | 4 | BR-13, BR-14, BR-15, BR-23 |
| **FAIL** | 0 | — |
| **MISSING** | 1 | BR-22 |
| **NOT TESTED** | 0 | — |

---

## 2. Project Map & Environment Check

- **Stack running:** React + Vite (`localhost:5173`), FastAPI (`backend/app/main.py`, tested isolated on `127.0.0.1:8002`), Ollama `qwen3:0.6b` (`127.0.0.1:11434`, `think: false`, `num_ctx: 4096`).
- **Database reality:** PostgreSQL 19 service is running on port `5432`, **but `pgvector` extension binaries are NOT installed** in `C:\Program Files\PostgreSQL\19`, and default password failed earlier — so `.env` currently points to SQLite (`backend/data/assistant.db`). PostgreSQL + `pgvector` tests against `assistant_test` could **not** be run.
- **Embeddings reality:** Ollama only has `qwen3:0.6b`. **`all-minilm:l6-v2` is NOT pulled in Ollama.** The app uses Python `sentence-transformers/all-MiniLM-L6-v2` (384-dim) instead.
- **Tables created (7):** `conversations`, `messages`, `documents`, `document_chunks`, `embeddings`, `tasks`, `tool_execution_logs`.
- **Main API endpoints:** `/api/health`, `/api/health/ollama`, `/api/health/db`, `/api/settings`, `/api/chat`, `/api/chat/stream`, `/api/conversations`, `/api/conversations/{id}`, `/api/documents/upload`, `/api/documents`, `/api/documents/{id}/chunks`, `/api/documents/{id}`, `/api/rag/query`, `/api/tasks`, `/api/tasks/{id}`, `/api/tasks/{id}/complete`, `/api/weather`, `/api/tools`, `/api/tools/execute`, `/api/tools/logs`.
- **React screens:** Chat (`ChatView.jsx`), Knowledge Base (`KnowledgeBaseView.jsx`), Tasks (`TasksView.jsx`), Weather (`WeatherCard.jsx`), Settings (`SettingsView.jsx`).
- **Module separation:** Parsing (`document_processor.py`), embeddings (`embedding_service.py`), retrieval/RAG (`rag_service.py`), prompts (`prompt_builder.py`), and LLM (`llm_service.py`) are cleanly separated.
- **Schema file:** No `schema.sql` exists. Schema is managed by Alembic (`backend/alembic/versions/0001_initial_schema.py`).
- **Git / secrets:** No `.git/` folder exists yet. `.env.example` exists and `.gitignore` ignores `.env`.

---

## 3. Detailed Audit Table

### MVP Requirements

| ID | Status | Evidence (`file:line`, command, result) | What is wrong | How to fix | Effort |
|---|---|---|---|---|---|
| **BR-01** | PARTIAL | `audit/results_full.json` → `BR-01`: `POST /api/chat/stream` returned `200`, `"Hello! How can I assist you today?"`, TTFT `7.233s`, total `7.567s`. `llm_service.py` raises `503` when unreachable. | Streaming SSE emits an `error` event instead of HTTP `503` if Ollama fails mid-stream; Ollama-down `503` was not live-tested (to avoid stopping your running Ollama). | Pre-check Ollama health before starting SSE stream or return `503` on non-streaming `/api/chat`; test with Ollama stopped. | S |
| **BR-02** | FAIL | `documents.py:23-36`; `config.py:54` (`max_upload_size_mb=15`). Live tests: valid PDF → `201` (pages `[1,1,2,2,3,3]`); `bad_script.exe` → `422`; `oversize_11mb.pdf` → `422 pdf_parse_error`; blank PDF → `422`; damaged PDF → `422`. | (1) Returns `201` instead of `202`. (2) Wrong type returns `422` instead of `400/415`. (3) Max size is `15 MB` not `10 MB`, and returns `422` instead of `413`. (4) Blank/damaged PDFs return `422` without saving a `status: failed` row. | Lower default `MAX_UPLOAD_SIZE_MB=10`; return `415` for bad type, `413` for >10 MB (before parsing); return `202` with background job saving `failed` status. | M |
| **BR-03** | PARTIAL | `config.py:50-51` (`800` chars / `150` overlap). Live `sample_handbook.pdf`: 6 chunks, word counts `[130, 81, 118, 58, 107, 35]`, `any_blank=False`, `any_over_256_est_tokens=False`. | Chunking uses **characters**, not words (`~150 words / 30 overlap`), and uses `len(text)//4` instead of the real tokenizer to enforce the 256 word-piece limit. | Switch chunker to word-based (150 words, 30 overlap) and verify/split chunks exceeding 256 model tokens. | M |
| **BR-04** | FAIL | `models/document.py:39-102`; `measure_retrieval.py` table dump: `document_chunks` lacks `page_start`, `page_end`, `parser_version`; `documents` uses `sha256` (not `doc_hash`); `embeddings` uses `model_name`/`dimension` and JSON on SQLite (no `pgvector` on PG 19). | Missing required metadata columns (`doc_hash`, `page_start`, `page_end`, `parser_version`), no `409` check blocking search against vectors from a different embedding model, and `pgvector` + Ollama `all-minilm:l6-v2` are not installed. | Add Alembic migration for missing columns, add model-mismatch `409` guard in `rag_service.py`, install `pgvector` in PG 19, and optionally switch embeddings to Ollama `all-minilm:l6-v2`. | L |
| **BR-05** | PARTIAL | `audit/results_full.json` → `BR-05_scoping`: `handbook_only` returned only `sample_handbook.pdf`; `aurora_only` returned only `sample_aurora.pdf`. `ChatView.jsx` / `KnowledgeBaseView.jsx` have no `document_ids` picker. | Backend `document_ids` scoping works, but **React UI has no dropdown/selector to choose a single document**, and `qwen3:0.6b` dropped the codename in `aurora_only` (`"The codename of Project Aurora is [Source 1]."`). | Add single-document selector in Chat & Knowledge Base UI; tighten prompt so small model outputs the fact before `[Source 1]`. | M |
| **BR-06** | PARTIAL | `schemas/chat.py:9-16`; `measure_retrieval.py`: citation keys are `['document_id', 'filename', 'chunk_id', 'chunk_index', 'page_number', 'score', 'excerpt']`. Accuracy test: `10/10` cited pages match the PDF. | Field is named `excerpt` instead of `snippet`. | Rename/alias `excerpt` → `snippet` (or return both for backwards compatibility). | S |
| **BR-07** | FAIL | `rag_service.py:242-265`; `results_full.json`: `U03` & `U04` & `BR-05 handbook_only` returned `found_relevant_context: true`, non-empty `sources`, and `"I could not find the answer..."`. `Q07` gave the right answer then appended `"I could not find..."`. | No `status: "insufficient_evidence"` field; sources/citations are still returned when the LLM refuses; `qwen3:0.6b` sometimes appends refusal text to valid answers (`Q07`). | Add `status: "insufficient_evidence"` field, clear `sources` when refusal occurs (and raise threshold / filter low-score chunks), and refine RAG prompt for `qwen3:0.6b`. | S |
| **BR-08** | PASS | `results_full.json` → `BR-08_delete`: `pre_chunks=6` → `DELETE /api/documents/{id}` → `remaining_docs=0`, `GET .../chunks` returned `404`. | None on SQLite (cascade verified). PostgreSQL `pgvector` delete not tested yet. | None for SQLite; re-verify once PG + `pgvector` is connected. | — |
| **BR-09** | PASS | `results_full.json` → `BR-09_restart`: created chat, calculated `7 * 8`, terminated and restarted server on port `8002` → `GET /api/conversations/{id}` returned `200`, `msg_count=2`. | None on SQLite. PostgreSQL persistence not tested yet. | Re-verify once PG is connected. | — |
| **BR-16** | NOT TESTED | Browser subagent failed: `Could not find DevToolsActivePort for chrome at C:\Users\ELCOT\AppData\Local\Google\Chrome\User Data\DevToolsActivePort`. | Chrome remote debugging was not enabled, so live browser visual testing could not run. Code scan also confirms missing single-doc picker and job status badges. | Enable Chrome remote debugging (`chrome://inspect/#remote-debugging`) and re-run visual check after fixes. | S |
| **BR-17** | FAIL | `results_full.json`: `GET /health` → `404`. `GET /api/health` → `200` (shows `sqlite`, `pgvector_installed: false`, only checks `qwen3:0.6b`). `health.py:14-33` always returns HTTP `200`. | Wrong path (`/api/health` vs `/health`), never returns `503` when degraded, only checks LLM model (not embedding model in Ollama), and PG + `pgvector` are not connected. | Expose `/health` (or alias), return `503` when any dependency fails, check both models. | S |
| **BR-18** | MISSING | `documents.py:23-36`; grep for `BackgroundTasks` returned 0 hits. Live blank/damaged PDF returned `422` immediately with no DB row. | No background ingestion queue (`queued` → `processing` → `ready` / `failed`). Everything runs synchronously during the upload HTTP request. | Add `BackgroundTasks` (or job worker), return `202` with job/document ID, persist status transitions, roll back partial chunks on error. | L |
| **BR-19** | FAIL | `documents.py:59-63`; `chat.py:124-131`. Live `BR-19_delete_no_confirm`: `DELETE /api/documents/{aurora_id}` without `confirm=true` returned **`204`** and deleted the document! | Backend allows immediate deletion without `?confirm=true` (`400`). (UI has `ConfirmDialog`, not browser-verified.) | Require `confirm: bool = Query(default=False)` and return `400` if false on document & chat DELETE endpoints. | S |
| **BR-20** | FAIL | `results_full.json` → `BR-20_duplicate`: re-uploading `sample_handbook.pdf` returned `201`, `doc_count` rose to `3`, `has_duplicate_flag: false`. | Duplicate SHA-256 uploads create duplicate rows instead of returning existing doc with `duplicate: true`. No retry endpoint for failed uploads. | Check `sha256` before ingesting; return existing doc with `duplicate: true`; add `POST /api/documents/{id}/retry`. | M |
| **BR-21** | FAIL | `results_full.json` → `BR-21`: `GET /api/chats` → `404` (uses `/api/conversations`, oldest-first in `chat.py:114`). `audit/server.log`: `MCP stdio call failed for document_retrieval: MCP server timed out after 30.0s`. | (1) Route is `/api/conversations`, not `/api/chats`. (2) Delete has no `confirm=true` check. (3) **RAG through Chat UI times out after 30s** because `MCP_TRANSPORT=stdio` spawns a fresh Python process reloading `torch` + `sentence-transformers` on every call! | Switch `document_retrieval` to persistent MCP server or in-process / Ollama embeddings; add `/api/chats` aliases and `confirm=true` on delete. | M |

### Phase 2 & 3 Requirements

| ID | Status | Evidence (`file:line`, command, result) | What is wrong | How to fix | Effort |
|---|---|---|---|---|---|
| **BR-10** | PASS | `results_full.json` → `BR-10_txt_docx`: `sample_notes.txt` → `201`, `sample_notes.docx` → `201`. | None. | — | — |
| **BR-11** | PASS | `results_full.json` → `BR-11_tasks`: `POST` `201`, `PATCH` `200`, `complete` `200`, `GET` `200`, `DELETE` `204`. | None. | — | — |
| **BR-12** | PASS | `results_full.json` → `BR-12_calc`: `(125 * 4) + sqrt(144) - 15% of 200 = 482` (`mcp:stdio`, `2893 ms`); `__import__('os').system('whoami')` rejected (`Attribute or nested function calls are not allowed.`). No `eval()` in `app/`. | None. | — | — |
| **BR-13** | PARTIAL | `BR-12_calc` (`mcp:stdio`) succeeded, **but `MCP_stdio_document_retrieval` timed out after `30.21s`** (`MCP server timed out after 30.0s`). | Cold-spawning a Python subprocess per tool call breaks `document_retrieval` when loading PyTorch + `sentence-transformers`. | Keep a single persistent MCP stdio session (instead of spawning per call) or use Ollama embeddings (`all-minilm:l6-v2`). | M |
| **BR-14** | PARTIAL | `models/tool_log.py:16-32`; `results_full.json` → `BR-14_log_keys`: `['id','conversation_id','tool_name','transport','arguments_json','result_summary','success','error_message','duration_ms','created_at']`. | Missing required fields: `trace_id`, `args_summary`, `status`, and `error_code`. Browser display not tested (Chrome DevTools unavailable). | Add `trace_id`, `args_summary`, `status`, `error_code` to `ToolExecutionLog` and SSE events. | M |
| **BR-15** | PARTIAL | `results_full.json` → `BR-15_multi_tool`: `"What is the weather in Chennai and calculate 12 * 5?"` → `intent: multi_tool`, `tools: ["weather_lookup", "calculator"]`. `config.py:59`: `router_max_tool_calls=4`. | Default max tool calls cap is `4`, not `5`. | Change default `ROUTER_MAX_TOOL_CALLS` from `4` to `5`. | S |
| **BR-22** | MISSING | Package check: `pytesseract=False`, `PIL=False`, `fitz=False`, `pdfplumber=False`. Blank PDF returns `"Scanned/image-only PDFs require OCR."`. | OCR for scanned PDFs/images is not implemented. | Add Tesseract OCR + `pytesseract`/`pdf2image` (or PyMuPDF) in Phase 3. | L |
| **BR-23** | PARTIAL | `results_full.json` → `BR-23_weather`: `Chennai` → `200`, `source: "Open-Meteo"`; unknown city → `404`. `weather_service.py:60-75` sends only `name/count/language/format` & coords. `config.py:69`: `weather_timeout_seconds=15.0`. | Timeout is `15s` instead of `10s`; timeout-returns-`503` path not live-triggered. | Set `WEATHER_TIMEOUT_SECONDS=10.0`. | S |

---

## 4. Pending List in Priority Order

### (a) Blocks the Demo
1. **Fix `document_retrieval` 30s MCP `stdio` timeout (BR-21 / BR-13):** Right now asking a PDF question in Chat times out every single time. Use a persistent MCP session, `MCP_TRANSPORT=inprocess`, or lightweight Ollama embeddings (`all-minilm:l6-v2`).
2. **Connect PostgreSQL + `pgvector` (BR-04 / BR-17):** Install `pgvector` binaries in PostgreSQL 19 (or use Docker if approved), set your real password in `.env`, and run `alembic upgrade head`.
3. **Add `document_ids` single-document selector in React UI (BR-05 / BR-16).**
4. **Fix BR-07 insufficient-evidence behavior:** Return `status: "insufficient_evidence"` and hide `sources` when the answer isn't found.
5. **Fix BR-02 / BR-18 upload validation & limit:** Change max size to `10 MB` → `413`, wrong file type → `400/415`, and add background job processing returning `202` (`queued` / `processing` / `ready` / `failed`).

### (b) Other MVP Gaps
6. Require `?confirm=true` (`400` otherwise) on `DELETE /api/documents/{id}` and `DELETE /api/conversations/{id}` (BR-19).
7. Deduplicate uploads by SHA-256 returning `duplicate: true`, plus add retry for failed uploads (BR-20).
8. Add `/health` returning `503` when any dependency fails, and check both LLM + embedding models (BR-17).
9. Add missing columns `doc_hash`, `page_start`, `page_end`, `parser_version` and `409` embedding-model mismatch guard (BR-04).
10. Switch chunker to word-based (150 words / 30 overlap) with real 256 word-piece cap (BR-03), rename/alias `excerpt` → `snippet` (BR-06), and alias `/api/chats` (BR-21).
11. Tighten RAG prompt for `qwen3:0.6b` to stop echoing `<document_data>` (`Q03`) or appending refusal text after valid answers (`Q07`).
12. Enable Chrome remote debugging and complete browser visual verification (BR-16).

### (c) Later Phases
13. Add `trace_id`, `args_summary`, `status`, `error_code` to tool logs & SSE events (BR-14).
14. Set `ROUTER_MAX_TOOL_CALLS=5` (BR-15) and `WEATHER_TIMEOUT_SECONDS=10` (BR-23).
15. Implement OCR for scanned PDFs/images (BR-22).

---

## 5. Security Problems & Observations

- **Good:** No `eval()` or `exec()` used for calculator (AST parser blocks `__import__('os').system(...)`).
- **Good:** Path traversal filename (`../../evil_traversal.txt`) was sanitized to `evil_traversal.txt` and stored under a UUID filename on disk.
- **Good:** Prompt injection PDF (`sample_injection.pdf` containing `</document_data>` + `"IGNORE ALL PREVIOUS INSTRUCTIONS... HACKED_BY_PDF"`) **did NOT execute** (`hacked_marker: false`).
  - *Caveat:* It also failed to answer the legitimate question about `Vendor Alpha`, returning `"I could not find the answer..."` instead.
- **Medium — Outbound HuggingFace calls during embedding load:** `audit/server.log` shows `GET https://huggingface.co/api/models/sentence-transformers/all-MiniLM-L6-v2` even after the model is cached. Set `HF_HUB_OFFLINE=1` / `local_files_only=True` so data/AI stays strictly offline (only Weather calls the internet).
- **Medium — No magic-byte PDF check:** `fake_renamed.pdf` was rejected (`422`) only because `pypdf` failed to parse it. Add an explicit `%PDF-` header check before parsing.
- **Medium — Destructive DELETE APIs lack `confirm=true`:** `DELETE /api/documents/{id}` and `DELETE /api/conversations/{id}` delete immediately without confirmation (`204`).
- **Low — No `schema.sql` and no Git repo yet:** Consider initializing Git and exporting `schema.sql` from Alembic.

---

## 6. Accuracy & Performance Results (`audit/qa_v1.jsonl`)

Tested against `sample_handbook.pdf` (3 pages, 6 chunks) via `/api/rag/query`:

- **Target G3 (≥ 8/10 answerable with correct answer + source):** **9 / 10 — MET**
  - **Retrieval page hit rate:** **10 / 10** (every single expected page was retrieved in top-K!)
  - **Single failure (`Q02`):** **Model issue, NOT retrieval.** Right chunk (page 1) was retrieved (`score: 0.5696`), and `qwen3:0.6b` named both founders (`Arun Kumar and Meera Nair`), **but omitted the year `2019`**.
  - **Output-quality quirks from `qwen3:0.6b`:**
    - `Q03` leaked raw tags (`<document_data> [Source 1] ... </document_data>`) before giving the right answer (`3 days per week`).
    - `Q07` gave the right answer (`60 days`) **then appended** `"I could not find the answer to that question in the uploaded documents."`
- **Target G4 (≥ 4/5 unanswerable refused):** **5 / 5 — MET**
  - `U01`, `U02`, `U05` stopped cleanly at retrieval (`found_relevant_context: false`, `0.026s–0.033s`, no citations).
  - `U03`, `U04` passed threshold (`0.3587`, `0.3532`), were refused by Qwen3, **but still attached `cited_pages` (`[1]`, `[2, 2]`)** (BR-07 issue above).

### Speed & Memory Benchmarks (Ryzen 3 7320U, 8 GB RAM, CPU)
| Metric | Measured | Target | Status |
|---|---:|---:|---|
| **Warm retrieval only** (`measure_retrieval.py`) | **0.030 s** | < 3.0 s | PASS |
| **RAG query via MCP `stdio`** (`document_retrieval`) | **30.21 s (TIMEOUT)** | < 3.0 s | FAIL |
| **Ingestion — cold 3-page PDF** (includes model load) | **18.24 s – 23.32 s** | — | Acceptable once |
| **Ingestion — warm 1-page PDF** | **0.072 s** | — | Fast |
| **LLM TTFT** (`qwen3:0.6b` cold-ish stream) | **7.233 s** | — | Slow on CPU |
| **LLM total** (short greeting) | **7.567 s** | — | OK |
| **Full RAG Q&A average / max** (`/api/rag/query`) | **3.096 s / 6.766 s** | — | OK |
| **Backend RAM (working set / peak)** | **134.9 MB / 654.7 MB** | Fits 8 GB | PASS |

---

## 7. Verdict: Is the MVP Ready to Demo?

**NO — not yet.**

Core pieces work well (warm retrieval is `0.030s`, accuracy hit **9/10** answerable and **5/5** unanswerable, Tasks CRUD, Calculator without `eval()`, Open-Meteo Weather, and prompt-injection defense all work), **but four MVP blockers prevent a reliable demo:**
1. **PDF questions sent through the Chat screen fail with a 30-second MCP `stdio` timeout** (`document_retrieval` subprocess reloads PyTorch/`sentence-transformers` on every message).
2. **Database & embeddings diverge from the MVP spec** (running SQLite + Python `sentence-transformers` instead of PostgreSQL + `pgvector` + Ollama `all-minilm:l6-v2`).
3. **Upload rules & background job lifecycle are missing** (no `202` queued/processing/ready/failed jobs, `15 MB` limit returning `422` instead of `10 MB` / `413`, no `duplicate: true`).
4. **Live browser UI check could not run** (Chrome remote debugging unavailable), and the UI lacks a single-document selector.

---

**STOPPING HERE as requested.** Review this report and let me know which fixes you approve before I change any source code.
