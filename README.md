# Agentic AI Personal Assistant

A complete, modular, local-first **Agentic AI Personal Assistant** built with **React + Vite + Tailwind CSS**, **FastAPI**, **Qwen3 0.6B (Ollama)**, **sentence-transformers/all-MiniLM-L6-v2**, **PostgreSQL + pgvector**, **Model Context Protocol (MCP)**, and **Open-Meteo**.

---

## Architecture

```text
User Query → React Frontend (Vite + Tailwind)
           → FastAPI Backend (/api/*, SSE streaming)
           → AI Orchestrator (Deterministic rules + validated Pydantic LLM fallback)
               ├── General QA       → Ollama (qwen3:0.6b)
               ├── Document QA      → RAG Pipeline → pgvector (384-dim) → Qwen3
               ├── Weather          → MCP Tool → Open-Meteo Geocoding & Forecast API
               ├── Calculator       → MCP Tool → Safe AST Math Parser (no eval)
               ├── Date & Time      → MCP Tool → Timezone-aware DateTime Service
               └── Task Management  → MCP Tool → PostgreSQL
```

### RAG Pipeline

```text
Ingestion: Upload (PDF/DOCX/TXT) → Extract & Clean → Overlapping Chunking
           → all-MiniLM-L6-v2 (384-dim, normalized) → PostgreSQL + pgvector (HNSW cosine index)

Retrieval: Question → Query Embedding (same model) → pgvector Cosine Distance Search
           → Top-K & Threshold Filter → Injection-safe Prompt Builder → Qwen3 → Answer + Sources
```

---

## Folder Structure

```text
ChatBot/
├── backend/
│   ├── alembic/                 # Alembic migrations (0001_initial_schema.py)
│   ├── app/
│   │   ├── api/routes/          # health, chat, documents, tasks, weather, tools
│   │   ├── core/                # config, logging, centralized exception handlers
│   │   ├── db/                  # SQLAlchemy Base, engine/session, pgvector helpers
│   │   ├── mcp/                 # JSON-RPC 2.0 MCP server (stdio) & client
│   │   ├── models/              # Conversations, Messages, Documents, Chunks, Embeddings, Tasks, ToolExecutionLogs
│   │   ├── orchestrator/        # Intent router & central AI orchestrator
│   │   ├── schemas/             # Pydantic v2 validation models
│   │   ├── services/            # LLM, Embeddings, Document processor, RAG, Prompt builder, Calculator, Weather, Tasks, DateTime
│   │   └── main.py              # FastAPI app entrypoint
│   ├── tests/                   # Unit & API integration tests
│   ├── alembic.ini
│   ├── pytest.ini
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── components/          # Sidebar, ChatView, MessageBubble, ToolStatusBar, SourceReferences, KnowledgeBaseView, TasksView, WeatherCard, SettingsView, ConfirmDialog
│   │   ├── hooks/               # useTheme, useChatStream
│   │   ├── lib/                 # api client (REST + SSE), formatters
│   │   ├── App.jsx
│   │   └── index.css
│   ├── package.json
│   ├── tailwind.config.js
│   └── vite.config.js
├── .env.example
├── docker-compose.yml           # Optional pgvector PostgreSQL 16 container
├── setup.ps1                    # Windows setup helper
└── start.ps1                    # Starts backend + frontend
```

---

## Windows Installation & Setup

### Prerequisites

1. **Python 3.11+** (verified working on **Python 3.15.3** with native wheels for all dependencies including `SQLAlchemy`, `psycopg[binary]`, `pgvector`, `sentence-transformers`, and `torch`).
2. **Node.js 20+** and `npm`.
3. **Ollama** with `qwen3:0.6b`:
   ```powershell
   ollama serve
   ollama pull qwen3:0.6b
   ```
4. **PostgreSQL + pgvector** (choose one option):
   - **Option A — Docker (fastest on Windows):**
     ```powershell
     docker compose up -d
     ```
   - **Option B — Existing local PostgreSQL (e.g. `C:\Program Files\PostgreSQL\19`):**
     Install the `pgvector` Windows extension matching your PostgreSQL major version (copy `vector.dll` to `lib\` and `vector*.sql` + `vector.control` to `share\extension\`), then run:
     ```sql
     CREATE DATABASE assistant_db;
     \c assistant_db
     CREATE EXTENSION IF NOT EXISTS vector;
     ```

---

## Step-by-Step Commands

### 1. Environment File

```powershell
Copy-Item .env.example .env
```

Update `DATABASE_URL` in `.env` if your PostgreSQL username, password, or port differ from `postgresql+psycopg://postgres:postgres@localhost:5432/assistant_db`.

### 2. Backend Setup & Database Migrations

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\alembic.exe upgrade head
```

> Tip: If your laptop has low RAM, keep `EMBEDDING_DEVICE=cpu` and `OLLAMA_ENABLE_THINKING=false` (both defaults).

### 3. Frontend Setup

```powershell
cd ..\frontend
npm install
```

### 4. Run the Application

Run both servers using the helper script from the project root:

```powershell
.\start.ps1
```

Or manually in two terminals:

- **Backend:**
  ```powershell
  cd backend
  .\.venv\Scripts\uvicorn.exe app.main:app --reload --host 127.0.0.1 --port 8000
  ```
- **Frontend:**
  ```powershell
  cd frontend
  npm run dev
  ```

Open:
- Web UI: `http://localhost:5173`
- FastAPI Swagger docs: `http://127.0.0.1:8000/docs`
- Health check: `http://127.0.0.1:8000/api/health`

### 5. Standalone MCP Server (optional)

Any MCP-compatible client can invoke the modular server directly over `stdio`:

```powershell
cd backend
.\.venv\Scripts\python.exe -m app.mcp.server
```

---

## Running Tests & Build Checks

Backend unit & integration tests (uses an isolated in-memory SQLite DB; no external services required):

```powershell
cd backend
.\.venv\Scripts\pytest.exe -v
```

Frontend production build check:

```powershell
cd frontend
npm run build
```

---

## API Endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/api/health` | Combined Backend, DB/pgvector, and Ollama status |
| `GET` | `/api/health/ollama` | Ollama reachability & model check |
| `GET` | `/api/health/db` | PostgreSQL connectivity & pgvector status |
| `GET` | `/api/settings` | Non-secret active backend configuration |
| `POST` | `/api/chat` | Non-streaming orchestrated chat |
| `POST` | `/api/chat/stream` | SSE streaming orchestrated chat (supports Stop button) |
| `GET/POST` | `/api/conversations` | List or create conversations |
| `GET/DELETE` | `/api/conversations/{id}` | Read messages or delete conversation |
| `POST` | `/api/documents/upload` | Upload & index PDF, DOCX, or TXT |
| `GET` | `/api/documents` | List indexed documents |
| `GET` | `/api/documents/{id}/chunks` | Inspect chunks for a document |
| `DELETE` | `/api/documents/{id}` | Delete document, chunks, and embeddings |
| `POST` | `/api/rag/query` | Direct RAG retrieval + grounded Qwen3 answer |
| `GET/POST` | `/api/tasks` | List (filter by `status`/`priority`) or create tasks |
| `GET/PATCH/DELETE` | `/api/tasks/{id}` | Read, update, or delete task |
| `POST` | `/api/tasks/{id}/complete` | Mark task completed |
| `GET` | `/api/weather?city=...&days=5` | Open-Meteo current weather & forecast |
| `GET` | `/api/tools` | Discover MCP tool specs |
| `POST` | `/api/tools/execute` | Execute a validated MCP tool directly |
| `GET` | `/api/tools/logs` | View persisted tool execution logs |

---

## Security Notes

- **No arbitrary code execution:** Calculator parses expressions with Python's `ast` module and whitelisted operators/math functions only.
- **Prompt-injection defense:** Retrieved document chunks are wrapped inside `<document_data>` delimiters, any closing tags are neutralized, and the system prompt explicitly instructs Qwen3 to treat retrieved text as untrusted data.
- **File validation:** Uploads are restricted to `.pdf`, `.docx`, `.txt` and capped at `MAX_UPLOAD_SIZE_MB`, stored under UUID filenames.
- **Confirmation for destructive actions:** Natural-language task deletions and UI delete actions (conversations, documents, tasks) require explicit confirmation.
- **Zero secrets in frontend:** No API keys or database credentials are exposed to React.

---

## Verification Checklist

1. Check `/api/health` (or Settings page) shows Ollama `Ready` (`qwen3:0.6b`) and PostgreSQL `Connected` with `pgvector: Enabled`.
2. Send `"Explain FastAPI in 3 bullet points"` → streams tokens from Qwen3 with Markdown formatting.
3. Click **Stop** mid-generation → stream cancels cleanly.
4. Ask `"What is the weather in Chennai?"` → displays live Open-Meteo weather card + forecast.
5. Ask `"Calculate (125 * 4) + sqrt(144) - 15% of 200"` → returns `482`.
6. Ask `"Add task Submit report high priority due tomorrow"` then `"Show my pending tasks"` → persists in PostgreSQL and appears in the Tasks dashboard.
7. Upload a PDF/DOCX/TXT in **Knowledge Base** and ask a question about it → answers with expandable `[Source N]` citations; ask an unrelated question → states the answer is not in the uploaded documents.
8. Ask `"Delete task Submit report"` → prompts for confirmation before deleting.
