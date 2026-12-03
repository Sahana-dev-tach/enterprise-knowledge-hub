<div align="center">

# Knowledge Hub

### Ask your company's documents a question. Get a cited answer in seconds.

An enterprise **Retrieval-Augmented Generation (RAG)** platform that searches PDFs, Word files and spreadsheets,<br>
answers in plain language with page-level citations, and never shows anyone a document they aren't allowed to see.

![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.162-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=black)
![Qdrant](https://img.shields.io/badge/Qdrant-1.20-DC244C)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-17-4169E1?logo=postgresql&logoColor=white)
![OpenAI](https://img.shields.io/badge/OpenAI-GPT--5--mini-412991?logo=openai&logoColor=white)
![Tests](https://img.shields.io/badge/tests-104%20passing-2EA44F)

[Highlights](#highlights) · [Screenshots](#screenshots) · [How it works](#how-it-works) · [Tech stack](#tech-stack) · [Quick start](#quick-start) · [Full documentation](docs/HANDBOOK.md)

<br>

<img src="docs/images/assistant.png" alt="The Knowledge Assistant answering a question about the returns policy, with a cited source" width="900">

</div>

---

## The problem it solves

Companies keep their knowledge in thousands of policies, handbooks, manuals and spreadsheets. Finding one answer means opening file after file, and generic AI chatbots either make things up or can't be trusted with confidential data.

**Knowledge Hub** fixes both:

- **Ask in plain English:** *"How long do customers have to return unopened products?"*
- **Get an answer you can verify:** every answer cites the document, page and section it came from.
- **Stay secure:** HR, finance or personal data is only ever searched for people cleared to see it.

---

## Highlights

| | What it shows |
|---|---|
| **Measured retrieval quality** | **100% Hit@3** and **0.90 MRR** on a 24-question benchmark with known answers, about **0.3 s** per search |
| **Hybrid search** | Semantic vectors, keyword BM25 and exact-ID matching (e.g. `EMP1048`), combined with Reciprocal Rank Fusion |
| **Security built in** | Role-based access plus per-document access tags, enforced in the API **and** inside the vector database |
| **Production patterns** | Background processing with live status, restart recovery, health checks, database migrations |
| **Thoroughly tested** | 104 automated tests plus browser end-to-end tests that drive the real app in Chrome |
| **Real problems solved** | Found and fixed a model-loading race condition and a 29× search slowdown with measurements |

---

## Screenshots

<table>
  <tr>
    <td width="50%"><img src="docs/images/dashboard.png" alt="Dashboard with document statistics"><br><sub><b>Dashboard:</b> what you can search, at a glance</sub></td>
    <td width="50%"><img src="docs/images/documents.png" alt="Documents page with drag-and-drop upload"><br><sub><b>Documents:</b> drag-and-drop upload with live processing status</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/images/users.png" alt="User management with roles and access tags"><br><sub><b>Users:</b> roles and document access managed by admins</sub></td>
    <td width="50%"><img src="docs/images/login.png" alt="Sign-in page"><br><sub><b>Sign-in:</b> secure server-side sessions</sub></td>
  </tr>
</table>

<p align="center">
  <img src="docs/images/mobile.png" alt="Knowledge Assistant on a phone" width="260"><br>
  <sub>Fully responsive: the Knowledge Assistant on a phone</sub>
</p>

---

## Features

**For employees**
- Ask questions in plain language and get answers with numbered, expandable sources
- Search everything you're allowed to see, or only the documents you attach
- Conversation history, and a clean interface that works on desktop and mobile

**For document owners**
- Upload up to 20 files at once by drag and drop: **PDF** (including scanned pages and images), **Word**, **Excel**, **CSV** and **text**
- Watch each file move from *queued* to *processing* to *ready*
- Replace a document with a new version; the old one stays searchable until the new one is ready
- Duplicates are detected automatically by content, so nothing is processed twice

**For administrators**
- Three roles (viewer, editor, admin) and three access tags (`internal`, `external`, `pii`)
- Create users, change access, reset passwords and disable accounts from the web app
- Health endpoint for monitoring; unfinished work resumes after a restart

---

## How it works

### 1. Turning documents into searchable knowledge

```mermaid
flowchart LR
    A[Upload] --> B[Validate<br>type, size, content]
    B --> C{Seen this<br>content before?}
    C -- yes --> D[Skip:<br>duplicate]
    C -- no --> E[Extract<br>text, tables, images]
    E --> F[OCR text<br>in images]
    F --> G[Split into chunks<br>by document structure]
    G --> H[Create embeddings<br>Nomic, 768-d]
    H --> I[(Qdrant<br>vectors + access tags)]
```

Files are processed in the background by a small worker pool, so uploads return instantly and the page updates as each document becomes ready.

### 2. Answering a question

```mermaid
flowchart LR
    Q[Question] --> S[Safety checks<br>prompt-injection filter]
    S --> P[Load user's<br>permissions from DB]
    P --> K[Keyword search<br>BM25 + exact IDs]
    P --> V[Semantic search<br>vector similarity]
    K --> R[Merge with<br>Reciprocal Rank Fusion]
    V --> R
    R --> C[Re-check access<br>and relevance]
    C --> L[LLM writes answer<br>from sources only]
    L --> A[Answer +<br>citations]
```

Permissions come only from the database, never from the browser, and are applied inside the vector search itself, so restricted text can't leak into an answer.

### Architecture

```mermaid
flowchart TB
    subgraph Browser
        UI[React + Vite + Tailwind]
    end
    subgraph Backend [FastAPI backend]
        R[Routes: auth, documents, chat, users, health]
        SV[Services: access control, documents, chat]
        W[Background ingestion workers]
    end
    subgraph RAG [RAG pipelines]
        ING[Ingestion pipeline]
        QA[Question-answering pipeline]
    end
    UI -- "/api (JSON, cookies, CSRF)" --> R
    R --> SV
    SV --> W --> ING
    SV --> QA
    SV --> PG[(PostgreSQL<br>users, documents, chats)]
    ING --> QD[(Qdrant<br>vector search)]
    QA --> QD
    QA --> RD[(Redis<br>search cache)]
    QA --> OAI[OpenAI<br>answer generation]
```

---

## Tech stack

| Area | Technologies |
|---|---|
| **AI and search** | Nomic `nomic-embed-text-v2-moe` embeddings, OpenAI GPT-5-mini, BM25 (`rank-bm25`), Reciprocal Rank Fusion |
| **Document processing** | Docling (layout-aware PDF parsing), RapidOCR, Tesseract, python-docx, openpyxl, LangChain text splitters |
| **Backend** | Python 3.11, FastAPI, SQLAlchemy 2, Alembic, Pydantic, bcrypt |
| **Data** | Qdrant (vector database), PostgreSQL (users, documents, chat history), Redis (cache) |
| **Frontend** | React 18, React Router, Vite, Tailwind CSS |
| **Infrastructure** | Docker Compose |
| **Quality** | pytest, Playwright (browser tests), custom retrieval benchmark |

---

## Results

Measured with the included benchmark ([`eval/`](eval/)): 24 questions with known answers across policies, a handbook, a returns procedure, a product catalogue and an employee table.

| Search method | Hit@1 | Hit@3 | MRR | Median time |
|---|---:|---:|---:|---:|
| Keyword only | 21% | 25% | 0.23 | 33 ms |
| Semantic only | 83% | 100% | 0.90 | 275 ms |
| **Hybrid (used by the app)** | **83%** | **100%** | **0.90** | **293 ms** |

*Hit@3: the correct passage is in the top 3 results. MRR 1.0 means it is always ranked first.*

---

## Key engineering decisions

- **Access control in the vector database, not just the UI.** Every search is filtered by the user's access tags inside Qdrant and checked again afterwards. Forbidden documents behave exactly like missing ones (HTTP 404), so their existence never leaks.
- **Hybrid retrieval.** Semantic search understands meaning; keyword and exact-ID matching catch codes like `SOP-CS-014` that embeddings miss.
- **Content hashing for identity.** Each document's SHA-256 is its ID, which makes duplicate detection and safe re-processing trivial.
- **Server-side sessions over JWTs.** Logout and permission changes take effect immediately. Tokens are stored only as hashes, and CSRF tokens are tied to each session.
- **Measured, not guessed.** A retrieval benchmark guards quality; it caught a 29× slowdown (an IPv6 `localhost` delay on Windows) and a thread-safety crash when two ML models loaded at once.

---

## Quick start

**You need:** Python 3.11, Node.js 20+, Docker, [Tesseract OCR](https://github.com/UB-Mannheim/tesseract/wiki) and an OpenAI API key.

```bash
# 1. Install
git clone https://github.com/Sahana-dev-tach/enterprise-knowledge-hub.git
cd enterprise-knowledge-hub
python -m venv .venv && .venv\Scripts\activate        # macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt

# 2. Configure: copy the template, then add your OpenAI key and a database password
copy .env.example .env                                  # macOS/Linux: cp .env.example .env

# 3. Start the databases and create the tables
docker compose up -d qdrant postgres redis
python -m alembic upgrade head

# 4. Create the first admin (you'll be asked for a password)
python -m api.cli create-user --email admin@company.com --name "Admin" --role admin --tags internal external pii

# 5. Build the web app and start
cd frontend && npm install && npm run build && cd ..
python -m uvicorn api.app:app --port 8001
```

Open **http://127.0.0.1:8001**, sign in, upload a few documents and ask a question.

---

## Testing

```bash
python -m pytest                      # 104 unit and API tests, no external services needed
python -m eval.evaluate_retrieval     # retrieval benchmark (Hit@k, MRR, latency)
```

The benchmark reads its sample documents from `data/input/`, which is not included in this repository. Place the files listed in [`eval/questions.json`](eval/questions.json) there to run it.

Browser end-to-end tests run against a live app: set `RAG_E2E_URL=http://127.0.0.1:8001`, then run `python -m pytest tests/e2e -m e2e`.

---

## Project structure

```
src/            RAG pipelines: ingestion, chunking, embeddings, retrieval, guardrails, answers
api/            FastAPI backend: routes, services, database models, security, admin CLI
frontend/       React web app
config/         All settings in one place (secrets come from .env)
migrations/     Database schema versions (Alembic)
eval/           Retrieval benchmark
tests/          pytest suite and browser end-to-end tests
docs/           Handbook and screenshots
```

---

## Documentation

The **[Knowledge Hub Handbook](docs/HANDBOOK.md)** explains every feature, each workflow step by step (with the exact file and function), the data model, every API endpoint, all settings, a production checklist and troubleshooting.

---

## Roadmap

- Single sign-on (Microsoft Entra ID / Google Workspace)
- Streaming answers as they are generated
- Keyword search that matches any word of the question, not only all of them
- Audit log of who searched and opened which documents
- One-click cloud deployment

---

<div align="center">

Built by **Sahana** · [GitHub @Sahana-dev-tach](https://github.com/Sahana-dev-tach)

</div>
