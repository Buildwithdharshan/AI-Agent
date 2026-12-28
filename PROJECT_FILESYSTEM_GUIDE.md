# Project Filesystem & Code Guide

A complete reference manual to the **Agentic AI Personal Assistant** folder structure, explaining what every file does, where each piece of logic lives, and which files to edit when adding or changing features.

---

## 1. High-Level Directory Tree

```text
ChatBot/
├── .env                              # Active local configuration (DO NOT commit)
├── .env.example                      # Template of all supported environment variables
├── .gitignore                        # Keeps .env, node_modules, venv, uploads out of Git
├── docker-compose.yml                # Optional PostgreSQL 16 + pgvector container
├── setup.ps1                         # One-shot Windows PowerShell dependency installer
├── start.ps1                         # Launches FastAPI backend + Vite frontend windows
├── README.md                         # Setup, run, API, and verification guide
├── AUDIT_REPORT.md                   # QA audit findings, benchmarks, and pending fixes
├── PROJECT_FILESYSTEM_GUIDE.md       # This document
│
├── backend/                          # Python FastAPI server, AI, RAG, MCP, DB, Tests
│   ├── alembic.ini                   # Alembic CLI configuration
│   ├── pytest.ini                    # Pytest configuration (asyncio mode, test paths)
│   ├── requirements.txt              # Python package list
│   ├── alembic/                      # Database migration scripts
│   │   ├── env.py                    # Connects Alembic to SQLAlchemy metadata & DATABASE_URL
│   │   ├── script.py.mako            # Template used when generating new migrations
│   │   └── versions/
│   │       └── 0001_initial_schema.py# Creates all 7 tables + pgvector extension & HNSW index
│   ├── app/                          # Main backend application source code
│   │   ├── __init__.py
│   │   ├── main.py                   # FastAPI entrypoint, CORS, lifespan startup, route mounting
│   │   ├── core/                     # Cross-cutting infrastructure
│   │   │   ├── config.py             # Pydantic Settings (.env loader & validators)
│   │   │   ├── exceptions.py         # Custom exceptions & global JSON error handlers
│   │   │   └── logging.py            # Console log format & noisy-logger suppression
│   │   ├── db/                       # Database connection & initialization helpers
│   │   │   ├── base.py               # SQLAlchemy DeclarativeBase + TimestampMixin
│   │   │   ├── session.py            # Singleton engine, SessionLocal, get_db(), health check
│   │   │   └── init_db.py            # create_all_tables() & ensure_pgvector_extension()
│   │   ├── models/                   # SQLAlchemy ORM database table definitions
│   │   │   ├── __init__.py           # Re-exports all models for Alembic & metadata registration
│   │   │   ├── conversation.py       # conversations & messages tables
│   │   │   ├── document.py           # documents, document_chunks, embeddings (vector 384)
│   │   │   ├── task.py               # tasks table + TaskPriority / TaskStatus enums
│   │   │   └── tool_log.py           # tool_execution_logs table
│   │   ├── schemas/                  # Pydantic v2 API request/response contracts
│   │   │   ├── chat.py               # ChatRequest, ChatResponse, StreamEvent, SourceReference
│   │   │   ├── document.py           # DocumentOut, RagQueryRequest, RagQueryResponse
│   │   │   ├── health.py             # HealthResponse, OllamaHealth, DatabaseHealth, SettingsSummary
│   │   │   ├── task.py               # TaskCreate, TaskUpdate, TaskOut, TaskListResponse
│   │   │   ├── tool.py               # PlannedToolCall, RouteDecision, ToolSpec, ToolLogOut
│   │   │   └── weather.py            # WeatherLocation, ForecastDay, WeatherResponse
│   │   ├── services/                 # Core business logic & external integrations
│   │   │   ├── llm_service.py        # Ollama client (chat, stream_chat, <think> tag filter, health)
│   │   │   ├── embedding_service.py  # Lazy singleton all-MiniLM-L6-v2 (384-dim vectors)
│   │   │   ├── document_processor.py # File validation, PDF/DOCX/TXT extraction, cleaning, chunking
│   │   │   ├── rag_service.py        # Document ingestion, similarity search, grounded QA
│   │   │   ├── prompt_builder.py     # System prompts + <document_data> injection defense
│   │   │   ├── calculator_service.py # Safe AST math parser (NO eval())
│   │   │   ├── weather_service.py    # Open-Meteo Geocoding & Forecast API client
│   │   │   ├── task_service.py       # Task CRUD + natural-language priority/date parser
│   │   │   └── datetime_service.py   # Timezone-aware current date & time
│   │   ├── orchestrator/             # Central agent brain (intent routing + execution)
│   │   │   ├── router.py             # Deterministic regex/rule router + LLM JSON fallback
│   │   │   └── orchestrator.py       # Coordinates routing, MCP calls, RAG, streaming, tool logs
│   │   ├── mcp/                      # Custom Model Context Protocol (MCP) layer
│   │   │   ├── protocol.py           # MCP tool specs, JSON Schemas, Pydantic arg validators
│   │   │   ├── server.py             # JSON-RPC 2.0 MCP stdio server exposing 5 tools
│   │   │   └── client.py             # MCP client (stdio subprocess or inprocess transport)
│   │   └── api/                      # HTTP / REST / SSE layer
│   │       ├── deps.py               # Shared FastAPI dependencies (get_db, get_settings)
│   │       └── routes/
│   │           ├── health.py         # /api/health, /api/health/ollama, /api/health/db, /api/settings
│   │           ├── chat.py           # /api/chat, /api/chat/stream, /api/conversations/*
│   │           ├── documents.py      # /api/documents/*, /api/rag/query
│   │           ├── tasks.py          # /api/tasks/*
│   │           ├── weather.py        # /api/weather
│   │           └── tools.py          # /api/tools, /api/tools/execute, /api/tools/logs
│   ├── data/
│   │   └── assistant.db              # Active local SQLite database file (created at runtime)
│   ├── uploads/                      # Raw uploaded PDF/DOCX/TXT files (UUID-renamed)
│   └── tests/                        # Automated unit & API integration tests (pytest)
│       ├── conftest.py               # In-memory SQLite fixtures & FastAPI TestClient
│       ├── test_api.py               # Endpoint tests (health, tasks, chat, MCP tools)
│       ├── test_calculator.py        # Arithmetic, functions, percentages, unsafe code rejection
│       ├── test_document_processor.py# Validation, cleaning, chunking, TXT extraction
│       ├── test_mcp_and_orchestrator.py # JSON-RPC protocol & orchestrator flows
│       ├── test_prompt_builder.py    # Prompt-injection delimiter & <think> stripping
│       ├── test_router.py            # Deterministic intent & multi-tool routing rules
│       └── test_weather_service.py   # WMO codes, invalid & ambiguous cities
│
├── frontend/                         # React 18 + Vite + Tailwind CSS UI
│   ├── index.html                    # Single-page HTML shell mounting #root
│   ├── package.json                  # JS dependencies & npm scripts (dev, build, preview)
│   ├── package-lock.json             # Locked dependency tree
│   ├── vite.config.js                # Vite config + /api proxy → http://127.0.0.1:8000
│   ├── tailwind.config.js            # Tailwind theme, darkMode:'class', custom animations
│   ├── postcss.config.js             # PostCSS plugins (tailwindcss, autoprefixer)
│   └── src/
│       ├── main.jsx                  # React DOM entry rendering <App />
│       ├── index.css                 # Tailwind directives, scrollbars, markdown & hljs styles
│       ├── App.jsx                   # Root layout, active tab state, conversations & docs loading
│       ├── lib/
│       │   ├── api.js                # Central REST + SSE streaming fetch client
│       │   └── format.js             # Byte size, relative time, short date, weather icon mapping
│       ├── hooks/
│       │   ├── useTheme.js           # Light/dark mode toggle saved in localStorage
│       │   └── useChatStream.js      # SSE stream state, AbortController (Stop button), tool badges
│       └── components/
│           ├── Sidebar.jsx           # Collapsible nav, New Chat, chat history, health dots, theme
│           ├── ChatView.jsx          # Messages scroll area, starter prompts, input box, RAG toggle
│           ├── MessageBubble.jsx     # Renders Markdown/code, tool chips, Weather/Calc cards, confirm btn
│           ├── ToolStatusBar.jsx     # Live pill badges showing running/done/error MCP tools
│           ├── SourceReferences.jsx  # Expandable [Source N] citation cards with scores & excerpts
│           ├── KnowledgeBaseView.jsx # Drag/drop upload, indexed docs list, delete modal, RAG tester
│           ├── TasksView.jsx         # Task CRUD dashboard, status/priority filters, due dates
│           ├── WeatherCard.jsx       # Reusable WeatherCard + full WeatherView search page
│           ├── SettingsView.jsx      # Ollama/DB health, active RAG config, MCP tools & logs viewer
│           └── ConfirmDialog.jsx     # Reusable modal confirming destructive deletes
│
└── audit/                            # Isolated QA audit scripts, synthetic files & results
    ├── generate_samples.py           # Generates test PDFs, DOCX, TXT, fake PDF, 11MB PDF
    ├── qa_v1.jsonl                   # 10 answerable + 5 unanswerable accuracy benchmark questions
    ├── run_audit.py / run_audit_v2.py# Isolated API/security/accuracy runners (port 8001/8002)
    ├── measure_retrieval.py          # Warm retrieval latency & DB schema inspector
    ├── results.json / results_full.json # Captured audit test outputs
    ├── server.log / server_v2.log    # Captured audit backend logs
    └── samples/                      # Synthetic test documents (never real user data)
```

---

## 2. "Where Is the Logic Written?" Quick Lookup

| If you want to find or change... | Open this file |
|---|---|
| Environment variables / default settings | `backend/app/core/config.py` and `.env` |
| HTTP error format or status codes | `backend/app/core/exceptions.py` |
| CORS origins or app startup logic | `backend/app/main.py` |
| Database connection pool / SQLite vs PostgreSQL | `backend/app/db/session.py` |
| Database table columns or relationships | `backend/app/models/*.py` |
| Database migration / pgvector index SQL | `backend/alembic/versions/0001_initial_schema.py` |
| API request/response JSON shapes | `backend/app/schemas/*.py` |
| Ollama URL, streaming, `<think>` stripping | `backend/app/services/llm_service.py` |
| Embedding model loading (`all-MiniLM-L6-v2`) | `backend/app/services/embedding_service.py` |
| File type/size check, PDF/DOCX/TXT text extraction, chunking | `backend/app/services/document_processor.py` |
| Document upload indexing, cosine search, RAG Q&A | `backend/app/services/rag_service.py` |
| System prompts & prompt-injection defense | `backend/app/services/prompt_builder.py` |
| Safe math evaluation (no `eval()`) | `backend/app/services/calculator_service.py` |
| Open-Meteo geocoding, weather codes, forecasts | `backend/app/services/weather_service.py` |
| Task CRUD & natural-language date/priority parsing | `backend/app/services/task_service.py` |
| Current date/time & timezone formatting | `backend/app/services/datetime_service.py` |
| Intent detection rules (`weather`, `calc`, `task`, `rag`, `datetime`) | `backend/app/orchestrator/router.py` |
| End-to-end orchestration, multi-tool execution & logging | `backend/app/orchestrator/orchestrator.py` |
| MCP tool schemas & argument validation | `backend/app/mcp/protocol.py` |
| MCP tool execution handlers (JSON-RPC 2.0 server) | `backend/app/mcp/server.py` |
| MCP `stdio` subprocess vs `inprocess` transport | `backend/app/mcp/client.py` |
| REST / SSE endpoints | `backend/app/api/routes/*.py` |
| Frontend API calls & SSE stream parser | `frontend/src/lib/api.js` |
| Frontend streaming state & Stop button | `frontend/src/hooks/useChatStream.js` |
| Markdown / code highlighting / inline cards | `frontend/src/components/MessageBubble.jsx` |
| Chat input, starter prompts, RAG checkbox | `frontend/src/components/ChatView.jsx` |
| Upload dropzone & document manager UI | `frontend/src/components/KnowledgeBaseView.jsx` |
| Task dashboard UI | `frontend/src/components/TasksView.jsx` |
| Weather page & weather card UI | `frontend/src/components/WeatherCard.jsx` |
| System health, config readout & tool logs UI | `frontend/src/components/SettingsView.jsx` |
| Sidebar, chat history & theme toggle | `frontend/src/components/Sidebar.jsx` |
| Light/dark mode persistence | `frontend/src/hooks/useTheme.js` |

---

## 3. End-to-End Request Flow Examples

### Example 1: General Chat (`"Explain FastAPI in 3 bullets"`)
1. `ChatView.jsx` → calls `onSendMessage()`
2. `useChatStream.js` → calls `api.streamChat()` (`frontend/src/lib/api.js`)
3. `POST /api/chat/stream` (`routes/chat.py`) → creates/loads `Conversation`, saves user `Message`
4. `orchestrator.run_stream()` (`orchestrator/orchestrator.py`) → calls `decide_route()` (`orchestrator/router.py`) → returns `intent="general_chat"`
5. `prompt_builder.build_general_messages()` adds system prompt + history
6. `llm_service.stream_chat()` streams tokens from Ollama (`qwen3:0.6b`), stripping `<think>` tags
7. SSE `token` events stream back to `useChatStream.js` → rendered live by `MessageBubble.jsx`
8. On completion, `routes/chat.py` saves the assistant `Message` to the DB.

### Example 2: RAG Question (`"What is the leave policy?"`)
- **Direct tab (`KnowledgeBaseView.jsx`):** `POST /api/rag/query` (`routes/documents.py`) → `rag_service.answer_question()` → `embedding_service.embed_query()` (in-process) → cosine search → `prompt_builder.build_rag_messages()` → `llm_service.chat()` → returns answer + `SourceReference[]`.
- **Chat tab (`ChatView.jsx`):** Same flow via `orchestrator.run_stream()` → `mcp_client.call_tool("document_retrieval", ...)` → `mcp/server.py` → `rag_service.retrieve()` → `prompt_builder.build_rag_messages()` → `llm_service.stream_chat()`.

### Example 3: Natural-Language Task (`"Add task Review PR high priority due tomorrow"`)
1. `routes/chat.py` → `orchestrator.run_stream()`
2. `router.py` matches `_TASK_CREATE_RE` → calls `task_service.parse_natural_task_fields()` → extracts `title="Review PR"`, `priority="high"`, `due_date="YYYY-MM-DD"`
3. `orchestrator.execute_tool_call()` → `mcp_client.call_tool("task_management", {...})`
4. `mcp/server.py` `_handle_task()` → `task_service.create_task()` → writes row into `tasks` table
5. `_log_tool_execution()` saves timing & result in `tool_execution_logs`
6. Orchestrator returns clean Markdown confirmation + `ToolStatusBar` badge.

---

## 4. Developer Cookbook (How to Extend Safely)

### Add a New MCP Tool (e.g., `notes_search`)
1. Put the core business logic in `backend/app/services/notes_service.py`.
2. Add its Pydantic args model, `TOOL_ARG_MODELS` entry, and `ToolSpec` in `backend/app/mcp/protocol.py`.
3. Add a `_handle_notes()` function and wire it in `dispatch_mcp_tool()` inside `backend/app/mcp/server.py`.
4. Add its name to `PlannedToolCall.tool_name` in `backend/app/schemas/tool.py` and add a matching rule in `backend/app/orchestrator/router.py`.
5. Optionally add an icon & label in `TOOL_META` inside `frontend/src/components/ToolStatusBar.jsx`.
6. Add tests in `backend/tests/`.

### Add a New Database Column or Table
1. Edit or create a model in `backend/app/models/` (register new models in `models/__init__.py`).
2. Create a new migration file in `backend/alembic/versions/`.
3. Apply it: `cd backend` → `python -m alembic upgrade head`.
4. Update the matching Pydantic schema in `backend/app/schemas/`.

### Add a New API Endpoint
1. Add route handler in `backend/app/api/routes/<feature>.py` (or create a new route file and register it in `backend/app/main.py` via `app.include_router(..., prefix="/api")`).
2. Add matching method in `frontend/src/lib/api.js`.

### Switch Between SQLite and PostgreSQL + `pgvector`
1. Edit `DATABASE_URL` in root `.env`:
   - **SQLite (local, zero setup):** `sqlite:///C:/Users/ELCOT/OneDrive - ELCOT/Project_Folders/ChatBot/backend/data/assistant.db`
   - **PostgreSQL + `pgvector`:** `postgresql+psycopg://postgres:YOUR_PASSWORD@localhost:5432/assistant_db`
2. Run `python -m alembic upgrade head` inside `backend/`.
3. Restart FastAPI backend (`uvicorn`). Both `EmbeddingVector` and `Sidebar`/`SettingsView` adapt automatically.

---

## 5. Architecture & Naming Conventions

- **Separation of concerns:** Routes stay thin (HTTP + validation only); SQL lives in `services/` or `db/`; AI prompts stay in `prompt_builder.py`; UI API calls stay in `lib/api.js`.
- **Naming:** Python modules use `snake_case.py`, classes use `PascalCase`, Pydantic output schemas end with `Out` or `Response`, React components use `PascalCase.jsx`, hooks start with `use`.
- **Runtime files to keep out of Git:** `.env`, `backend/data/*.db`, `backend/uploads/*`, `node_modules/`, `frontend/dist/`, `__pycache__/`.
- **Test isolation:** Automated tests in `backend/tests/` use in-memory SQLite (`conftest.py`); audit scripts in `audit/` use separate `audit/assistant_test*.db` files and synthetic documents in `audit/samples/`.
