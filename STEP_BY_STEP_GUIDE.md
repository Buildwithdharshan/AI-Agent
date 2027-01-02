# Nexora AI — Step-by-Step Setup & Troubleshooting Guide

This guide walks you through cloning, configuring, migrating, running, verifying, and troubleshooting **Nexora AI** ([Buildwithdharshan/AI-Agent](https://github.com/Buildwithdharshan/AI-Agent)) on Windows (PowerShell), with notes for macOS/Linux.

> **Security Reminder:** Never commit `.env` or put real database passwords, API keys, or bot tokens in code, docs, or screenshots. Only edit `.env` locally (it is already listed in `.gitignore`).

---

## Prerequisites

Make sure you have the following installed before starting:

1. **Git** — to clone the repository.
2. **Python 3.11+** (`3.12` recommended for PyTorch / `sentence-transformers` wheel compatibility).
3. **Node.js 20+** and **npm** (used by React 18, Vite 6, and Tailwind CSS 3).
4. **PostgreSQL 16+ with `pgvector`** — choose **one** option:
   - **Option A (Recommended): Docker Desktop** — uses `docker-compose.yml` (`pgvector/pgvector:pg16`).
   - **Option B: Local PostgreSQL installation** — requires the `pgvector` extension compiled for your **exact** PostgreSQL major version.
5. **Ollama** (local LLM runtime) — for `qwen3:0.6b`.
6. **Optional integrations:**
   - **Groq API Key** ([console.groq.com/keys](https://console.groq.com/keys)) — for Groq Cloud LLM (`openai/gpt-oss-120b`) and voice transcription (`whisper-large-v3-turbo`).
   - **Tesseract OCR** — for OCR extraction on scanned PDFs/images.
   - **Telegram Bot Token** (via `@BotFather`) — if enabling the Telegram bot bridge.

---

## Step 1: Clone the Repository

Open PowerShell and run:

```powershell
git clone https://github.com/Buildwithdharshan/AI-Agent.git
cd AI-Agent
```

---

## Step 2: Create and Configure `.env`

Copy `.env.example` to `.env` in the repository root:

```powershell
Copy-Item .env.example .env
```

Open `.env` in your editor and update the values you need.

### 2.1 Database URL (Important!)

In `.env`, you will see these two lines:

```env
# Format: postgresql+psycopg://USER:PASSWORD@HOST:PORT/DB_NAME
DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/assistant_db
```

- **Do NOT edit the commented line** starting with `# Format:`.
- Edit the **second** line (`DATABASE_URL=...`) and replace the second `postgres` (the password) with your actual PostgreSQL password:

```env
# Format: postgresql+psycopg://USER:PASSWORD@HOST:PORT/DB_NAME
DATABASE_URL=postgresql+psycopg://postgres:YOUR_DB_PASSWORD@localhost:5432/assistant_db
```

- If you use **Docker** (`docker compose up -d`), the default password in `docker-compose.yml` is already `postgres`, so no password change is needed for Docker.
- If your password contains special URL characters (such as `@`, `:`, `/`, `#`, `%`), URL-encode them.

### 2.2 Other Common `.env` Settings

| Variable | Default | Notes |
|---|---|---|
| `APP_HOST` / `APP_PORT` | `127.0.0.1` / `8000` | Backend bind address and port |
| `CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Add your LAN IPv4 (never `*`) for mobile/Wi-Fi testing |
| `OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | Local Ollama endpoint |
| `OLLAMA_MODEL` | `qwen3:0.6b` | Default local model |
| `OLLAMA_ENABLE_THINKING` | `false` | Keep `false` on low-RAM laptops |
| `GROQ_API_KEY` | *(empty)* | Optional Groq API key for cloud LLM & Whisper transcription |
| `GROQ_DEFAULT_MODEL` | `openai/gpt-oss-120b` | Default Groq chat model |
| `GROQ_TRANSCRIPTION_MODEL` | `whisper-large-v3-turbo` | Voice-to-text transcription model |
| `EMBEDDING_MODEL` | `sentence-transformers/all-MiniLM-L6-v2` | Local 384-dim embedding model |
| `EMBEDDING_DEVICE` | `cpu` | Keep `cpu` if you have no CUDA GPU or low RAM |
| `MCP_TRANSPORT` | `stdio` | Use `inprocess` for lower memory usage on laptops |
| `DEFAULT_TIMEZONE` | `Asia/Kolkata` | Timezone for date/time tools |
| `TELEGRAM_ENABLED` | `false` | Set `true` only after setting `TELEGRAM_BOT_TOKEN` and `TELEGRAM_BRIDGE_SECRET` |

> **Important:** `uvicorn --reload` watches Python source files, **not** `.env`. Any time you edit `.env`, stop and restart the backend server window for changes to take effect.

---

## Step 3: Start PostgreSQL + `pgvector`

### Option A — Docker (Fastest & Recommended)

From the repository root:

```powershell
docker compose up -d
```

This starts `pgvector/pgvector:pg16` with:
- Database: `assistant_db`
- User: `postgres`
- Password: `postgres`
- Port: `5432`

Check the container is running:

```powershell
docker ps
```

### Option B — Local PostgreSQL Installation

1. Ensure your PostgreSQL Windows service is running.
2. Install the `pgvector` extension binaries matching your PostgreSQL major version (`vector.dll` -> `lib\`, `vector*.sql` and `vector.control` -> `share\extension\`).
3. Create the database and enable the extension using `psql`:

```powershell
psql -U postgres -c "CREATE DATABASE assistant_db;"
psql -U postgres -d assistant_db -c "CREATE EXTENSION IF NOT EXISTS vector;"
```

If `CREATE DATABASE` says the database already exists, continue to the next command.

---

## Step 4: Start Ollama and Pull the Local Model

```powershell
ollama serve
```

In a new terminal (or if Ollama is already running as a desktop app/service):

```powershell
ollama pull qwen3:0.6b
```

Verify the model is available:

```powershell
ollama list
```

---

## Step 5: Install Backend & Frontend Dependencies

### Option A — Automated Setup Script (Windows PowerShell)

From the repository root:

```powershell
.\setup.ps1
```

This script:
1. Creates `.env` from `.env.example` (only if `.env` does not already exist).
2. Creates `backend\.venv` and installs `backend\requirements.txt`.
3. Runs `npm install` in `frontend\`.

> Note: `setup.ps1` does **not** start PostgreSQL/Ollama or run Alembic migrations. Continue to Step 6 after it completes.

### Option B — Manual Setup

**Backend:**

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
cd ..
```

*(On macOS/Linux, use `./.venv/bin/python` instead of `.\.venv\Scripts\python.exe`.)*

**Frontend:**

```powershell
cd frontend
npm install
cd ..
```

---

## Step 6: Run Database Migrations (Alembic)

Every time you clone the repo or pull new commits with schema changes, run Alembic migrations from `backend\`:

```powershell
cd backend
.\.venv\Scripts\alembic.exe upgrade head
```

Verify the database is on the latest revision:

```powershell
.\.venv\Scripts\alembic.exe current
.\.venv\Scripts\alembic.exe heads
```

Both should match the latest revision (`0013_org_hierarchy_lifecycle` as of this guide).

Current migration chain in `backend/alembic/versions/`:
1. `0001_initial_schema`
2. `0002_upgrade_schema`
3. `0003_versioning_security_jobs`
4. `0004_conversation_state`
5. `0005_multi_tenant_saas`
6. `0006_chunked_upload_sessions`
7. `0007_admin_member_accounts`
8. `0008_add_document_versions_org_id`
9. `0009_hybrid_fts_index`
10. `0010_telegram_integration`
11. `0011_intelligence_memory_org_upgrade`
12. `0012_org_dedup_multi_doc_assign` (revision ID: `0012_org_dedup_multi_doc`)
13. `0013_org_hierarchy_lifecycle`

Return to the repo root:

```powershell
cd ..
```

---

## Step 7: Start the Application

### Option A — Helper Script (Windows)

From the repository root:

```powershell
.\start.ps1
```

This opens two PowerShell windows:
- **Backend (FastAPI + Uvicorn):** `http://0.0.0.0:8000` (local docs: `http://127.0.0.1:8000/docs`)
- **Frontend (Vite + React):** `http://localhost:5173` (also prints your Wi-Fi LAN URL if available)

### Option B — Manual Start (Two Terminals)

**Terminal 1 — Backend:**

```powershell
cd backend
.\.venv\Scripts\uvicorn.exe app.main:app --reload --host 127.0.0.1 --port 8000
```

**Terminal 2 — Frontend:**

```powershell
cd frontend
npm run dev
```

### Optional Services

- **Telegram Bot** (only after setting `TELEGRAM_ENABLED=true`, `TELEGRAM_BOT_TOKEN`, and generating `TELEGRAM_BRIDGE_SECRET` with `python -c "import secrets; print(secrets.token_urlsafe(32))"`):
  ```powershell
  cd backend
  .\.venv\Scripts\python.exe -m telegram_bot
  ```
- **Standalone MCP Server (`stdio`):**
  ```powershell
  cd backend
  .\.venv\Scripts\python.exe -m app.mcp.server
  ```

---

## Step 8: Verify Everything Works

Check the health endpoints in your browser or PowerShell:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/health/db | ConvertTo-Json
Invoke-RestMethod http://127.0.0.1:8000/api/health/ollama | ConvertTo-Json
Invoke-RestMethod http://127.0.0.1:8000/api/health | ConvertTo-Json -Depth 4
```

What to look for:
- `/api/health/db` → `"connected": true`, `"pgvector_installed": true`, `"error": null`
- `/api/health/ollama` → `"reachable": true` with `qwen3:0.6b` available
- `/api/health` → `"status": "healthy"`

Then open:
- **Web UI:** [http://localhost:5173](http://localhost:5173)
- **Swagger API Docs:** [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)

Quick functional check in the UI:
1. Register a new account (or sign in to an existing workspace).
2. Confirm the dashboard loads without errors.
3. Send a chat message using Ollama (`qwen3:0.6b`) or Groq (if `GROQ_API_KEY` is configured).
4. Upload a `.pdf`, `.docx`, or `.txt` file in **Knowledge Base** and ask a question about it to verify RAG retrieval and citations.

---

## Step 9: Run Tests & Production Build

**Backend tests** (uses an isolated test configuration):

```powershell
cd backend
.\.venv\Scripts\pytest.exe -v
cd ..
```

**Frontend production build check:**

```powershell
cd frontend
npm run build
cd ..
```

---

## Step 10: Updating After `git pull`

Whenever you pull new changes from GitHub:

```powershell
git pull
cd backend
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\alembic.exe upgrade head
cd ..\frontend
npm install
cd ..
```

Then restart both backend and frontend windows.

---

## Troubleshooting

### 1. `PostgreSQL database is unavailable. Verify the server is running and DATABASE_URL is configured.`

Check these in order:
1. Open `.env` and confirm you edited **`DATABASE_URL=...`** — **not** the `# Format: ...` comment line above it.
2. Confirm the username, password, host, port (`5432`), and database name (`assistant_db`) match your running PostgreSQL server.
3. Confirm PostgreSQL is running (either `docker ps` or Windows Services → `postgresql-*`).
4. **Restart the backend PowerShell window** after saving `.env` (`uvicorn --reload` does not reload `.env`).
5. Re-check `http://127.0.0.1:8000/api/health/db`.

### 2. `Request failed (500)` or `Database schema error` on Login / API Calls

This usually happens when the database is behind the latest Alembic migration (for example, missing columns on `organizations` after pulling new code).

Fix:

```powershell
cd backend
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\alembic.exe current
```

Then restart the backend server window and retry in the browser.

### 3. `"pgvector_installed": false` or `"pgvector_available": false`

- If using **local PostgreSQL** (e.g., PostgreSQL 19), `pgvector` binaries may not be installed for that version yet.
- Easiest fix: use the included Docker setup (`docker compose up -d`), which already includes `pgvector` on PostgreSQL 16.
- Or install the `pgvector` extension built specifically for your PostgreSQL major version, then run:
  ```sql
  CREATE EXTENSION IF NOT EXISTS vector;
  ```

### 4. Ollama Shows Unreachable or Model Missing

```powershell
ollama serve
ollama pull qwen3:0.6b
```

Verify `OLLAMA_BASE_URL=http://127.0.0.1:11434` and `OLLAMA_MODEL=qwen3:0.6b` in `.env`.

### 5. Port `5173` or `8000` Already in Use

- `frontend/vite.config.js` sets `strictPort: true` on port `5173`. Close any existing terminal window running Vite or Uvicorn before running `.\start.ps1` again.

### 6. CORS Error When Accessing from Phone / Another Device

1. Find your computer's Wi-Fi IPv4 address (`ipconfig`).
2. Add `http://<YOUR_LAN_IP>:5173` to `CORS_ORIGINS` in `.env` (comma-separated, never use `*` with credentials).
3. Restart the backend server.

### 7. High RAM / Slow Startup

- Keep `EMBEDDING_DEVICE=cpu`.
- Keep `OLLAMA_ENABLE_THINKING=false`.
- Optionally set `MCP_TRANSPORT=inprocess` in `.env`.

---

## Related Documentation in This Repository

- [README.md](README.md) — Project overview and API summary
- [PROJECT_FILESYSTEM_GUIDE.md](PROJECT_FILESYSTEM_GUIDE.md) — Detailed codebase layout
- [AUDIT_REPORT.md](AUDIT_REPORT.md) — Security and architecture audit report
