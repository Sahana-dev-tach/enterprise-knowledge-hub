# Enterprise Document Retrieval System

Ask questions about company documents and get answers with citations, while
every user only ever sees the documents they are allowed to access.

- **Documents:** PDF (including scanned pages and images), Word, Excel, CSV and text
- **Search:** hybrid retrieval - Nomic embeddings + keyword/BM25 + exact identifier matching, combined with Reciprocal Rank Fusion
- **Answers:** OpenAI, grounded only in retrieved passages, with document/page/section citations
- **Security:** login with server-side sessions, roles, per-document access tags enforced in the API *and* in Qdrant
- **Web app:** React dashboard, multi-file drag-and-drop upload, Knowledge Assistant chat

For every feature, the end-to-end workflows and how the code works, see the
**[Knowledge Hub Handbook](docs/HANDBOOK.md)** (formatted version: [docs/handbook.html](docs/handbook.html)).

---

## Architecture

```
Browser (React)  ──►  FastAPI (api/)  ──►  RAG pipelines (src/)
                         │                    ├─ ingestion: validate → extract → normalise → OCR
                         │                    │             → chunk → embed → Qdrant
                         │                    └─ questions: guardrails → hybrid search → answer
                         ├─ PostgreSQL : users, sessions, documents, chat history
                         ├─ Qdrant     : searchable chunks (vectors + access tags)
                         └─ Redis      : search-result cache (optional)
```

| Folder | Contents |
|---|---|
| `src/` | The RAG pipelines (no web code). `src/ingestion/pipeline.py` and `src/answer_generation/question_answering.py` are the two entry points. |
| `api/` | FastAPI backend: `routes/` (thin HTTP layer), `services/` (business logic), `models.py` (tables), `cli.py` (user admin). |
| `frontend/` | React + Vite + Tailwind web app. |
| `config/settings.py` | **All** settings. Values marked `(env)` can be set in `.env`. |
| `migrations/` | Database schema migrations (Alembic). |
| `eval/` | Retrieval quality evaluation (`questions.json` + script). |
| `tests/` | Unit/API tests (`pytest`) and browser end-to-end tests (`tests/e2e`). |
| `main.py` | Command-line version, for local experiments. |

---

## Setup

**Requirements:** Python 3.11, Node.js 20+, Docker, and
[Tesseract OCR](https://github.com/UB-Mannheim/tesseract/wiki) (for text in images).

```bash
# 1. Python packages
python -m venv .venv
.venv\Scripts\activate                      # macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt         # or requirements.txt for production

# 2. Configuration: copy and fill in (OpenAI key, database password, ...)
copy .env.example .env

# 3. Databases (Qdrant, PostgreSQL; add "redis" if you have no Redis yet)
docker compose up -d qdrant postgres
python -m alembic upgrade head              # create / update the database tables

# 4. First administrator (asks for a password)
python -m api.cli create-user --email admin@company.com --name "Admin" --role admin --tags internal external pii

# 5. Web app
cd frontend && npm install && npm run build && cd ..
python -m uvicorn api.app:app --port 8001
```

Open **http://127.0.0.1:8001** and sign in.

### Development

Run the API with `python -m uvicorn api.app:app --port 8001 --reload` and, in a second
terminal, `cd frontend && npm run dev`. Vite serves the app with live reload and forwards
`/api` to port 8001 (change with `VITE_API_TARGET`). API documentation: `/api/docs`.

---

## Users and permissions

Two independent checks decide what someone can do:

| Role | Can |
|---|---|
| **viewer** | ask questions, view and download documents they can access |
| **editor** | viewer + upload documents; replace/delete **their own** uploads |
| **admin** | editor + manage users; replace/delete **any** document they can access |

**Access tags** (`internal`, `external`, `pii`) decide *which* documents are visible:
a user sees a document only if they hold **every** tag on it. This applies to admins too.
Uploaders can only assign tags they hold themselves.

Permissions always come from the database - never from the browser. Qdrant searches are
filtered by the user's tags, results are checked again after retrieval, and a document a
user may not see behaves exactly like one that does not exist (HTTP 404).

User administration is available in the web app (Users page) and on the command line:
`python -m api.cli list-users | create-user | deactivate-user | cleanup-sessions`.

---

## How documents are processed

1. **Upload** - files are saved under random names; unsupported, empty or oversized files are rejected immediately.
2. **Duplicate check** - the content hash (SHA-256) is checked first, so identical content is never processed twice.
3. **Background processing** - a pool of `INGESTION_MAX_WORKERS` workers (default 2) extracts, normalises, OCRs, chunks (structure-aware, 1200 characters / 150 overlap), embeds (`nomic-embed-text-v2-moe`, 768 dimensions) and stores each document. Status: `queued → processing → ready | duplicate | rejected | failed`.
4. **Replace** keeps the previous version searchable until the new one is ready; if it fails, the old version stays.
5. **Delete** removes the searchable chunks, files and extracted images, and clears the cache.

Documents left unfinished by a restart are resumed automatically on startup.

---

## Testing

```bash
python -m pytest                            # 104 unit and API tests (isolated: no real services needed)

# Browser end-to-end test against a running app (real services, uses installed Chrome)
set RAG_E2E_URL=http://127.0.0.1:8001       # macOS/Linux: export RAG_E2E_URL=...
python -m pytest tests/e2e -m e2e

# Retrieval quality (indexes data/input into a separate "rag_evaluation" collection)
python -m eval.evaluate_retrieval
```

Retrieval evaluation (24 questions, `eval/questions.json`), current results:

| Method | Hit@1 | Hit@3 | Hit@5 | MRR | Median time |
|---|---|---|---|---|---|
| Keyword (BM25 / identifiers) | 21% | 25% | 25% | 0.23 | 33 ms |
| Semantic (Nomic) | 83% | 100% | 100% | 0.90 | 275 ms |
| **Hybrid (used by the app)** | **83%** | **100%** | **100%** | **0.90** | 293 ms |

Run the evaluation after any change to chunking, embeddings or ranking. It exits with an
error if hybrid Hit@5 drops below 80% (`--min-hit-rate`), so it can be used in CI.

---

## Production checklist

- **HTTPS:** run behind a reverse proxy (e.g. nginx, IIS, a cloud load balancer) with TLS, and set `COOKIE_SECURE=true`. Allow uploads up to 1 GB at the proxy (20 files × 50 MB) or lower `MAX_FILES_PER_UPLOAD`.
- **Secrets:** long random `POSTGRES_PASSWORD`; set `REDIS_PASSWORD` and `QDRANT_API_KEY` (Docker Compose passes them to the services). Never commit `.env`.
- **One application process:** run a single Uvicorn process (no `--workers N`). Background processing and startup recovery run inside the process; scale document processing with `INGESTION_MAX_WORKERS`. Each extra process would load its own copy of the models.
- **Network:** the Docker services listen on `127.0.0.1` only. Keep it that way, or put them on a private network.
- **Backups:** PostgreSQL (`docker exec rag-postgres pg_dump -U rag_app enterprise_rag > backup.sql`), the `data/uploads/` folder, and Qdrant (`POST /collections/enterprise_documents/snapshots`). Qdrant can also be rebuilt by re-uploading the files.
- **Monitoring:** `GET /api/health` returns `ok`, `degraded` (cache down - searches still work) or HTTP 503 (database or Qdrant down).
- **Upgrades:** after pulling new code run `python -m alembic upgrade head` and `npm run build`.
- **Command-line tool:** `main.py` indexes files into the same Qdrant collection without database records (and therefore without per-document permissions in the web app). Use the web app or API for real documents.

## Known limitations

- Keyword search needs every word of the question to appear in a passage, so it mainly helps with identifiers (e.g. `EMP1048`, `SOP-CS-014`); semantic search does most of the work.
- OCR is configured for English.
- Accounts are local to the application (no single sign-on yet).
