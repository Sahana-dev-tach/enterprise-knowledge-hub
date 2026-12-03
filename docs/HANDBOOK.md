# Knowledge Hub Handbook

**Enterprise Document Retrieval System**

Knowledge Hub lets employees ask questions about company documents and get answers with citations. Every person only ever sees the documents their access tags allow. This handbook lists every feature, follows each workflow from the browser to the database and back, and gives the instructions to install, run, test and operate the system.

> A formatted version of this handbook is in [`handbook.html`](handbook.html). Open it in a browser.

**At a glance:** 5 document formats · 768-dimension Nomic embeddings · 3 roles × 3 access tags · 104 automated tests + browser tests · 100% Hit@3 on the retrieval benchmark

## Contents

**Understand**
1. [Features](#1-features)
2. [Architecture](#2-architecture)
3. [Who sees what](#3-who-sees-what)

**Workflows**

4. [Sign-in and sessions](#4-sign-in-and-sessions)
5. [Upload and processing](#5-upload-and-processing)
6. [Asking a question](#6-asking-a-question)
7. [Replace, delete and restart](#7-replace-delete-and-restart)
8. [Inside the browser](#8-inside-the-browser)

**Reference**

9. [How the code is organised](#9-how-the-code-is-organised)
10. [Data stores](#10-data-stores)
11. [API endpoints](#11-api-endpoints)
12. [Settings](#12-settings)

**Instructions**

13. [Install and run](#13-install-and-run)
14. [Day-to-day use](#14-day-to-day-use)
15. [Testing and quality](#15-testing-and-quality)
16. [Production checklist](#16-production-checklist)
17. [Troubleshooting](#17-troubleshooting)

---

## 1. Features

### Document ingestion
- PDF (digital and scanned), Word (.docx), Excel (.xlsx), CSV and text
- Upload up to 20 files at once, 50 MB each, by drag and drop
- Checks real file content, not just the extension
- Layout-aware PDF reading with tables, headings and pictures (Docling + RapidOCR)
- Text read from images inside PDFs (Tesseract OCR)
- Structure-aware chunking: headings stay with their paragraphs; tables and images stay whole
- Background processing with live status per document
- Duplicate, unchanged and updated documents detected by content hash
- One failing file never stops the rest of an upload

### Search and answers
- Hybrid retrieval: semantic (Nomic) + keyword (BM25) + exact identifiers such as `EMP1048`
- Results merged with Reciprocal Rank Fusion; exact ID matches ranked first
- Answers from OpenAI, grounded only in retrieved passages
- Citations with document name, page, section and excerpt
- Ask across all documents or only the ones you attach
- Conversation history per user
- Guardrails: question checks, prompt-injection detection, relevance threshold
- Redis cache for repeated searches (optional)

### Security and access
- Email and password sign-in, bcrypt-hashed passwords
- Server-side sessions in an httpOnly cookie; logout ends them at once
- CSRF protection on every change request
- Account lockout after 5 failed attempts for 15 minutes
- Roles: viewer, editor, admin
- Access tags (`internal`, `external`, `pii`) enforced in the API and inside Qdrant
- Forbidden documents look exactly like missing ones
- No server paths or stored file names ever reach the browser
- Security headers and a strict Content-Security-Policy

### Web application
- Dashboard with document statistics and recent documents
- Documents page: upload, progress, search, filter, download, replace, delete
- Knowledge Assistant chat with sources and document picker
- Profile with access summary and password change
- Users page for admins: create, change role and tags, enable or disable, reset password
- Works on phones and desktops

### Operations
- Health check reporting database, Qdrant and Redis
- Unfinished documents resumed automatically after a restart
- Database migrations with Alembic
- User administration from the command line
- Docker Compose for Qdrant, PostgreSQL and Redis
- All settings in one file, secrets in `.env`

### Quality
- 104 isolated unit and API tests
- Browser end-to-end tests against the real application
- Retrieval benchmark: 24 questions with known answers
- Reports Hit@1/3/5/10, MRR and search time per method

---

## 2. Architecture

Three layers. The browser only talks to the API. The API checks who you are, then calls the RAG pipelines, which talk to the data stores.

```
┌──────────────────────┐   /api    ┌──────────────────────────┐  calls  ┌─────────────────────────────────────┐
│ Browser              │ ───────►  │ FastAPI  (api/)          │ ──────► │ RAG pipelines  (src/)               │
│                      │  ◄─────── │                          │         │                                     │
│ React app            │   JSON    │ routes/                  │         │ ingestion/pipeline.py               │
│  (frontend/dist,     │           │  auth · documents · chat │         │  validate → extract → normalise →   │
│   served by FastAPI) │           │  users · health          │         │  OCR → chunk → embed → store        │
│ Pages: Login,        │           │ dependencies.py          │         │                                     │
│  Dashboard, Documents│           │  session → user, CSRF,   │         │ answer_generation/                  │
│  Assistant, Profile, │           │  role check              │         │  question_answering.py              │
│  Users               │           │ services/                │         │  guardrails → hybrid search → answer│
│ api/client.js        │           │  auth · access_control · │         │                                     │
│  CSRF header, errors │           │  document · chat · user ·│         │ retrieval · embeddings ·            │
│                      │           │  ingestion_worker        │         │ vector_store · cache · guardrails   │
└──────────────────────┘           └──────────────────────────┘         └─────────────────────────────────────┘
                                                 │                                       │
                    ┌────────────────────────────┼───────────────────────────────────────┤
                    ▼                            ▼                                       ▼
        PostgreSQL :5433               Qdrant :6333                            Redis :6379
        users, sessions, documents     chunks: vector + text +                 cached search results,
        and status, chat history       access tags + document ID               30 minutes (optional)
```

The command-line tool `main.py` uses the same two pipelines without the web layer.

---

## 3. Who sees what

Two separate checks decide what a person can do. The **role** controls actions. The **access tags** control which documents are visible.

### Roles: what you can do

| Action | Viewer | Editor | Admin |
|---|---|---|---|
| Ask questions, view and download documents | Yes | Yes | Yes |
| Upload documents | — | Yes | Yes |
| Replace or delete documents | — | Own uploads | Any it can see |
| Manage users, reset passwords | — | — | Yes |

### Access tags: what you can see

Every document carries one or more tags: `internal`, `external`, `pii`. A person sees a document only if they hold **every** tag on it. Documents without tags are never visible.

| Your tags | Document tags | Visible? |
|---|---|---|
| `internal` | `internal` | Yes |
| `internal` | `internal` + `pii` | No (missing `pii`) |
| `internal` + `pii` | `internal` + `pii` | Yes |
| `external` | `internal` | No |

> **The rule applies to admins too.** An admin without the `pii` tag cannot see PII documents. Uploaders can only give a document tags they hold themselves.

### Where the rule is enforced
- **From the database only.** The server reads your tags from your user record. The API rejects any request that tries to send its own permissions.
- **Inside Qdrant.** Every search filters on `access_tags`, so forbidden chunks are never returned.
- **After retrieval.** The guardrail checks every returned chunk again and blocks the request if one slipped through.
- **In the API.** Listing, viewing, downloading and attaching all use the same function, `can_access_document` in `api/services/access_control.py`.
- **In the cache.** Cache keys include your permission scope, so users with different tags never share cached results.

---

## 4. Sign-in and sessions

What happens from typing a password to every later request.

1. **Browser sends email and password.** The login form posts to `/api/auth/login`.
   *`frontend/src/pages/LoginPage.jsx`, `api/routes/auth.py · login`*
2. **Password is checked.** The bcrypt hash is compared. Unknown emails take the same time and give the same message, so valid addresses cannot be discovered. After 5 failures the account locks for 15 minutes.
   *`api/services/auth_service.py · authenticate`*
3. **A session is created.** A random token is generated. Only its SHA-256 hash is stored in `user_sessions`, with an 8-hour expiry.
   *`auth_service.create_session`*
4. **Two cookies are set.** `rag_session` holds the token (httpOnly, so scripts cannot read it). `rag_csrf` holds a CSRF token derived from the session, which the frontend copies into the `X-CSRF-Token` header on every change request.
   *`api/routes/auth.py · set_auth_cookies`*
5. **Every later request is checked.** The session cookie is looked up, expiry and account status are checked, and the user is loaded from the database. Changes (POST, PUT, PATCH, DELETE) must also carry the matching CSRF token.
   *`api/dependencies.py · current_user, verify_csrf`*
6. **Logout ends the session.** The session row is deleted, so the token stops working immediately. Changing a user's role, tags or password also ends their sessions.
   *`auth_service.logout`, `end_all_sessions`*

---

## 5. Upload and processing

The upload request returns in under a second. The heavy work runs in the background while the Documents page shows the status.

**Status:** `queued` → `processing` → `ready` | `duplicate` | `rejected` | `failed`

### Part A: the upload request

1. **Files are chosen in the browser.** Unsupported types, empty files and files over 50 MB are flagged before upload. The editor picks access tags from the tags they hold. The upload shows a progress bar.
   *`frontend/src/pages/DocumentsPage.jsx · UploadPanel`*
2. **The server checks permission and tags.** Only editors and admins may upload, and only with tags they hold. At most 20 files per request.
   *`api/routes/documents.py`, `access_control.validate_upload_tags`*
3. **Each file is saved safely.** Folder parts are removed from the name. The file is streamed to `data/uploads/` under a random name, stopping if it exceeds the size limit, and its SHA-256 hash is computed on the way.
   *`document_service.safe_display_name`, `save_upload`*
4. **Duplicates are caught immediately.** If an active document already has the same hash, the file is reported as a duplicate and not stored.
   *`document_service.find_active_document_with_content`*
5. **A database record is created and queued.** The document row is saved with status `queued`, then handed to the background worker pool (2 workers by default). The response lists each file's result.
   *`document_service.upload_documents`, `ingestion_worker.submit`*

### Part B: the ingestion pipeline (background)

The same pipeline runs for every document, whether it comes from the web app or the command line.

1. **Validate.** The file must exist, have a supported extension, be between 1 byte and 50 MB, and its content must match its extension (a PDF renamed to .docx is rejected).
   *`src/ingestion/file_validator.py · validate_file`*
2. **Check whether it is already stored.** The content hash is the document ID. If Qdrant already holds it, the result is `unchanged` or `duplicate` and no extraction or embedding happens.
   *`src/ingestion/pipeline.py · check_already_stored`*
3. **Extract.** The extractor is chosen by file type. PDFs go through Docling (reading order, headings, tables, pictures, OCR for scanned pages); pictures are saved as PNG. DOCX keeps paragraphs, heading styles and tables in order. Each XLSX sheet and each CSV becomes a table.
   *`src/ingestion/document_extractor.py · extract_document`*
4. **Normalise.** Every format becomes the same record shape: document ID, source, file type, content type, text, access tags and metadata (file name, page, section).
   *`src/ingestion/document_normalizer.py`*
5. **Read text from images.** Tesseract OCR reads each extracted picture after enhancing it. One unreadable image is marked `failed` without stopping the document.
   *`src/image_processing/image_analyser.py`*
6. **Chunk by structure.** A heading starts a new group and the paragraphs below join it. Tables and images become their own chunks. Text over 1,200 characters is split with a 150-character overlap.
   *`src/chunking/document_chunker.py`*
7. **Embed.** Each chunk is encoded with `nomic-embed-text-v2-moe` using the `search_document:` prefix: 768 dimensions, normalised, in batches of 8.
   *`src/embeddings/embedding_generator.py`*
8. **Store in Qdrant.** Each chunk becomes a point with its vector and payload: text, access tags, document ID, metadata, and identifiers such as `EMP1001` or `CT-200` found by a regex. Indexes on these fields make filtering fast.
   *`src/vector_store/vector_store.py · store_embeddings`*
9. **Replace the old version, if any.** The previous version is deleted only after the new one is stored, so a failure never loses data.
   *`pipeline.ingest_file`*
10. **Record the status and clear the cache.** Each status change is saved to the document row with a user-friendly reason. Stored files of rejected or failed documents are removed. The search cache is cleared so new content is found.
    *`api/services/document_status.py`, `document_service.process_uploaded_document`*

> **Safe for parallel work.** Two documents are processed at once. Extraction and OCR run in parallel; the embedding model and the PDF converter are shared and take turns. Model loading always happens one model at a time (`src/model_loading.py`), because two simultaneous loads can crash.

---

## 6. Asking a question

From pressing Enter in the Knowledge Assistant to an answer with sources. A typical search takes about 0.3 seconds; generating the answer takes a few more.

1. **The browser sends the question,** with optional attached document IDs and the conversation ID.
   *`frontend/src/pages/AssistantPage.jsx`, `POST /api/chat/ask`*
2. **The server works out what may be searched.** Your tags come from the database. Attached documents must exist, be visible to you and be ready; they are turned into the content hashes Qdrant uses. A forbidden attachment returns 404.
   *`access_control.resolve_search_scope`*
3. **Input guardrails.** The question must be non-empty and under 5,000 characters. Common prompt-injection phrases ("ignore all previous instructions") are blocked.
   *`src/guardrails/guardrail.py · run_guardrails`*
4. **Keyword search.** If the question contains identifiers such as `EMP1048`, matching chunks are found exactly. Otherwise up to 100 full-text matches are ranked with BM25.
   *`src/retrieval/retriever.py · keyword_search`*
5. **Semantic search.** The Redis cache is checked first. On a miss the question is embedded with the `search_query:` prefix and Qdrant returns the 10 most similar chunks you may see. The result is cached for 30 minutes.
   *`retriever.retrieve_chunks`*
6. **Hybrid ranking.** Both lists are merged with Reciprocal Rank Fusion (score 1 ÷ (60 + rank)). Chunks that contain an identifier from the question are always ranked first. The top 10 are kept.
   *`retriever.rank_hybrid_results`*
7. **Access and relevance guardrails.** Every chunk is checked against your tags again. At least one chunk must have a similarity of 0.35 or more, or an exact identifier match; otherwise you get "I could not find relevant information".
   *`guardrail.validate_retrieved_documents`, `validate_relevance`*
8. **The answer is generated.** The language model receives numbered chunks with their original document names and an instruction to use only that context and cite document and page. The model is `gpt-5-mini`.
   *`src/answer_generation/question_answering.py`, `answer_generator.generate_answer`*
9. **Citations are built and saved.** One citation per document, page and section, with a 300-character excerpt and no server paths. The question and answer are saved to your chat history.
   *`api/services/chat_service.py · ask_question, build_citations`*

---

## 7. Replace, delete and restart

### Replace a document (new version)
- Allowed for the uploader (editor) or an admin who can see the document.
- The new file is saved and processed in the background. The old version stays searchable meanwhile.
- On success the document switches to the new file, the old chunks and files are removed and the cache is cleared.
- On failure the old version stays in use and the reason says "Replacement failed … The previous version is still in use."

*`document_service.replace_document` → `process_replacement`*

### Delete a document
- Removes its chunks from Qdrant, the stored file, extracted images and the database row, then clears the cache.
- Not possible while the document is still queued or processing.

*`document_service.delete_document_for_user`*

### Server restart
- On startup, documents left `queued` or `processing` are queued again. Content already indexed is recognised by its hash and not processed twice.
- If the uploaded file is missing, the document is marked failed with "Please upload it again".

*`api/app.py · lifespan` → `document_service.resume_unfinished_documents`*

---

## 8. Inside the browser

How the React app runs without its own server.

1. **Build once.** `npm run build` turns the React source into `frontend/dist/index.html` plus one JavaScript and one CSS file.
2. **FastAPI serves the files.** Paths starting with `/api` go to the API. `/assets/…` returns the JS and CSS. Every other path returns `index.html`.
   *`api/app.py · serve_frontend`*
3. **React runs in the tab.** The router in `App.jsx` reads the address and shows the matching page. Pages that need a login send you to the sign-in page and back afterwards.
   *`frontend/src/App.jsx`, `auth/AuthContext.jsx`*
4. **Pages call the API.** `api/client.js` sends the session cookie, adds the CSRF header, turns errors into readable messages, and returns you to the sign-in page if the session has ended.

> The frontend only hides buttons you cannot use. The backend checks every permission on every request.

| | Development | Production / normal use |
|---|---|---|
| Servers running | FastAPI **and** Vite (`npm run dev`) | **FastAPI only** |
| Open in browser | the Vite address (5173 or next free port) | `http://127.0.0.1:8001` |
| After changing React code | updates instantly | run `npm run build` again |

---

## 9. How the code is organised

Each layer only calls the layer below it. Routes stay thin; business rules live in services; the RAG logic lives in `src/` and knows nothing about the web.

```
config/settings.py                         # every setting; (env) values come from .env
src/                                       # RAG pipelines, no web code
  ingestion/pipeline.py                    # ingest_file, ingest_files, statuses
  ingestion/file_validator.py              # validate_file, compute_file_hash
  ingestion/document_extractor.py          # PDF, DOCX, XLSX, CSV, TXT
  ingestion/document_normalizer.py         # one record shape for every format
  image_processing/image_analyser.py       # Tesseract OCR
  chunking/document_chunker.py             # structure-aware chunks
  embeddings/embedding_generator.py        # Nomic model, encode_texts
  vector_store/vector_store.py             # Qdrant client, store, delete, filters
  retrieval/retriever.py                   # keyword, semantic, hybrid
  cache/redis_cache.py                     # optional cache
  guardrails/guardrail.py                  # input, access and relevance checks
  answer_generation/question_answering.py  # the question pipeline
  model_loading.py                         # one model loads at a time
api/                                       # FastAPI backend
  app.py                                   # startup, security headers, errors, frontend
  routes/                                  # auth, documents, chat, users, health
  services/                                # auth, access_control, document, chat, user, worker
  models.py  database.py  schemas.py  security.py  cli.py
frontend/src/                              # React: pages/, components/, api/client.js
migrations/                                # Alembic schema versions
eval/                                      # retrieval benchmark
tests/                                     # pytest + tests/e2e browser tests
main.py                                    # command-line version
```

### Reusable building blocks

| Function | Used by | Purpose |
|---|---|---|
| `pipeline.ingest_file` | API worker, CLI, eval | Full ingestion of one file; never raises, returns a status |
| `question_answering.answer_question` | Chat service, CLI | Guardrails, hybrid search and answer in one call |
| `access_control.resolve_search_scope` | Chat service | Turns a user and attachments into safe search filters |
| `retriever.build_access_filter` | Keyword and semantic search | The Qdrant filter that enforces access tags |
| `encode_texts` | Ingestion and search | Same embedding settings for documents and questions |
| `qdrant_connection`, `get_redis_client` | All Qdrant and Redis calls | One shared, reused connection each |

---

## 10. Data stores

### PostgreSQL tables

| Table | Holds |
|---|---|
| `users` | Email, bcrypt password hash, role, access tags, active flag, failed logins, lockout time |
| `user_sessions` | SHA-256 of each session token and its expiry. The token itself is never stored. |
| `documents` | Original name, stored path (never sent to browsers), size, content hash (link to Qdrant), tags, uploader, status and reason, chunk count |
| `chat_sessions` | Conversations per user |
| `chat_messages` | Questions and answers, attached documents, citations |

### Qdrant collection `enterprise_documents`
One point per chunk: a 768-dimension vector (cosine distance) plus a payload of `chunk_id`, `document_id` (content hash), `source`, `file_type`, `content_type`, `text`, `identifiers`, `access_tags` and `metadata` (page, section, image details). Indexed fields: text, document ID, source path, access tags, identifiers.

### Redis
Cached semantic search results under `rag_cache:<hash>`, where the hash covers the question, your permission scope, the number of results, any attached documents and a version number. Uploads and deletes bump the version, which retires every old entry. If Redis is down, searches still work without the cache.

### Files
- `data/uploads/`: uploaded files under random names
- `data/processed/images/<name>_<hash>/`: pictures extracted from PDFs

---

## 11. API endpoints

All under `/api`. Interactive documentation at `/api/docs`.

| Method and path | Who | Does |
|---|---|---|
| `POST /auth/login` | Anyone | Sign in, set cookies |
| `POST /auth/logout` | Signed in | End the session |
| `GET /auth/me` | Signed in | Your profile, tags and permissions |
| `POST /auth/change-password` | Signed in | Change your password, sign out other devices |
| `GET /documents` | Signed in | Documents you may see |
| `GET /documents/stats` | Signed in | Dashboard numbers |
| `POST /documents` | Editor, admin | Upload up to 20 files (multipart) |
| `GET /documents/{id}` | Signed in | Document details |
| `GET /documents/{id}/status` | Signed in | Processing status |
| `GET /documents/{id}/download` | Signed in | Original file |
| `PUT /documents/{id}/file` | Uploader, admin | Upload a new version |
| `DELETE /documents/{id}` | Uploader, admin | Delete everywhere |
| `POST /chat/ask` | Signed in | Ask a question, optional `document_ids` |
| `GET /chat/sessions` | Signed in | Your conversations |
| `GET`, `DELETE /chat/sessions/{id}` | Owner | Read or delete a conversation |
| `GET`, `POST /users` | Admin | List or create users |
| `PATCH /users/{id}` | Admin | Change role, tags, status or name |
| `POST /users/{id}/reset-password` | Admin | Set a new password, sign the user out |
| `GET /health` | Anyone | `ok`, `degraded` or HTTP 503 |

**Errors:** 400 invalid input · 401 not signed in · 403 not allowed or missing CSRF token · 404 not found or not visible · 413 upload too large · 422 invalid request format.

---

## 12. Settings

All in `config/settings.py`. Secrets and addresses go in `.env` (see `.env.example`).

| Setting | Value | Meaning |
|---|---|---|
| `OPENAI_API_KEY` | .env | Needed only for answering questions |
| `DATABASE_URL` | .env | PostgreSQL address, port 5433 |
| `QDRANT_URL` | .env | Qdrant server; empty means local files |
| `REDIS_HOST` / `REDIS_PASSWORD` | .env | Optional cache |
| `COOKIE_SECURE` | false | Set true in production (HTTPS) |
| `INGESTION_MAX_WORKERS` | 2 | Documents processed at once |
| `CHUNK_SIZE` / `CHUNK_OVERLAP` | 1200 / 150 | Characters per chunk and overlap |
| `DEFAULT_TOP_K` | 10 | Results per search |
| `RRF_K` | 60 | Rank fusion constant |
| `MIN_RELEVANCE_SCORE` | 0.35 | Minimum similarity to answer |
| `CACHE_TTL` | 1800 s | Cache lifetime |
| `SESSION_TTL_HOURS` | 8 | Session length |
| `MAX_FILE_SIZE_MB` / `MAX_FILES_PER_UPLOAD` | 50 / 20 | Upload limits |
| `MAX_FAILED_LOGINS` / `LOCKOUT_MINUTES` | 5 / 15 | Account lockout |
| `PASSWORD_MIN_LENGTH` | 12 | Letters mixed with numbers or symbols |
| `EMBEDDING_MODEL_NAME` | nomic-embed-text-v2-moe | Pinned to an exact model revision |
| `OPENAI_MODEL_NAME` | gpt-5-mini | Model that writes answers |

---

## 13. Install and run

Requirements: Python 3.11, Node.js 20 or later, Docker, and Tesseract OCR. Commands are for Windows; on macOS or Linux use `source .venv/bin/activate` and `cp`.

**1. Python packages**
```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt      # requirements.txt for production
```

**2. Configuration**
```bash
copy .env.example .env
# fill in OPENAI_API_KEY, POSTGRES_PASSWORD and DATABASE_URL
# use 127.0.0.1, not localhost, for the Docker services
```

**3. Databases**
```bash
docker compose up -d qdrant postgres     # add "redis" if you have no Redis yet
python -m alembic upgrade head           # create or update the tables
```

**4. First administrator (asks for a password)**
```bash
python -m api.cli create-user --email admin@company.com --name "Admin" --role admin --tags internal external pii
```

**5. Build the web app and start**
```bash
cd frontend
npm install
npm run build
cd ..
python -m uvicorn api.app:app --port 8001
```

Open `http://127.0.0.1:8001` in your browser and sign in.

### Development mode
```bash
python -m uvicorn api.app:app --port 8001 --reload   # terminal 1: API
cd frontend && npm run dev                           # terminal 2: live-reloading web app
```
Vite prints its address (5173, or the next free port) and forwards `/api` to port 8001. After changes, run `npm run build` so FastAPI serves the new version.

---

## 14. Day-to-day use

**Adding people.** Admins open **Users → Add user**, choose a role and tags, and give the person an initial password. They can change it on their **Profile**. From the command line: `python -m api.cli create-user`, `list-users`, `deactivate-user`, `cleanup-sessions`.

**Adding documents.** Editors open **Documents**, drop files on the upload area, choose who can see them and click **Upload**. Status updates automatically. Documents marked *ready* can be searched.

**Asking questions.** Open **Knowledge Assistant** and type a question. To search specific documents, click the paperclip, or use **Ask** on a document's row. Expand a source to read the passage or open the document.

**Forgotten passwords.** Admins use **Reset password** on the Users page. This also clears any lockout and signs the person out everywhere.

---

## 15. Testing and quality

```bash
python -m pytest                                # 104 tests, isolated from real services

set RAG_E2E_URL=http://127.0.0.1:8001           # browser tests against a running app
python -m pytest tests/e2e -m e2e

python -m eval.evaluate_retrieval               # retrieval benchmark (--rebuild to re-index)
```

The unit and API tests use a temporary SQLite database, temporary Qdrant storage, an in-memory Redis and a fake embedding model, so they never touch real data. The browser tests create temporary users and remove everything they create.

### Retrieval benchmark
24 questions with known answers (`eval/questions.json`). A result counts when it comes from the right document and contains the expected answer text. Indexing uses a separate `rag_evaluation` collection.

| Method | Hit@1 | Hit@3 | Hit@5 | MRR | Median time |
|---|---:|---:|---:|---:|---:|
| Keyword (BM25, identifiers) | 21% | 25% | 25% | 0.23 | 33 ms |
| Semantic (Nomic) | 83% | 100% | 100% | 0.90 | 275 ms |
| **Hybrid, used by the app** | **83%** | **100%** | **100%** | **0.90** | 293 ms |

Hit@k: share of questions with the right passage in the top k. MRR: 1.0 means always first. The script fails if hybrid Hit@5 drops below 80%.

---

## 16. Production checklist

| Area | What to do |
|---|---|
| HTTPS | Run behind a reverse proxy with TLS and set `COOKIE_SECURE=true`. Allow uploads up to 1 GB at the proxy, or lower `MAX_FILES_PER_UPLOAD`. |
| Secrets | Long random `POSTGRES_PASSWORD`; set `REDIS_PASSWORD` and `QDRANT_API_KEY`. Never commit `.env`. |
| Processes | Run one Uvicorn process. Background work and restart recovery live inside it. Scale processing with `INGESTION_MAX_WORKERS`. |
| Network | Docker services listen on 127.0.0.1 only. Keep them off public networks. |
| Backups | PostgreSQL (`pg_dump`), the `data/uploads/` folder, and Qdrant snapshots. Qdrant can also be rebuilt by re-uploading files. |
| Monitoring | Poll `/api/health`: `degraded` means only the cache is down; 503 means the database or Qdrant is down. |
| Upgrades | After pulling new code: `python -m alembic upgrade head` and `npm run build`. |

> **Command-line tool.** `main.py` writes to the same Qdrant collection without database records, so those documents have no per-document permissions in the web app. Use the web app or API for real documents.

---

## 17. Troubleshooting

| Symptom | Cause and fix |
|---|---|
| Every search or page takes seconds | An address uses `localhost`. On Windows it tries IPv6 first. Use `127.0.0.1` in `.env`. |
| Opening `/` shows "Not Found" | The frontend is not built. Run `npm run build` in `frontend/`. |
| Uvicorn cannot start on 8001 | Another program uses the port. Pick another with `--port`. |
| Health shows `degraded` | Redis is down. Searches still work without the cache. Start Redis to restore it. |
| Document *rejected* | Unsupported type, empty, over 50 MB, or content not matching the extension. The reason is shown on the row. |
| Document *failed* | The file is damaged or could not be read. Set `LOG_LEVEL=DEBUG` to see the full error in the server log. |
| No text from images | Tesseract is not installed or `TESSERACT_CMD` points to the wrong place. |
| "I could not find relevant information" | No visible document matches well enough. Check the document is ready and that your tags allow it. |
| Signed out unexpectedly | The 8-hour session ended, or an admin changed your role, tags or password. |

---

*Reflects the code after stage 7: FastAPI backend, React frontend, PostgreSQL, Qdrant 1.20 and Redis.*
