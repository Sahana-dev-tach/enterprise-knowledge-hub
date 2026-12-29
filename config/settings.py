from pathlib import Path
import os
from dotenv import load_dotenv

load_dotenv()

# Settings marked "(env)" can be overridden with an environment
# variable of the same name, e.g. in the .env file.

# --------------------------------
# LOGGING
# --------------------------------

LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")  # (env)

# --------------------------------
# OPENAI CONFIGURATION
# -------------------------------

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
OPENAI_MODEL_NAME = "gpt-6.1-terra"

# Chunk metadata fields left out of the LLM prompt because they are
# large and do not help answer questions (table_rows repeats the chunk text).
PROMPT_EXCLUDED_METADATA_KEYS = {"bbox", "table_rows"}

# --------------------------------
# PROJECT PATH CONFIGURATION
# --------------------------------

# Root directory of the project
PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Data directories
DATA_DIR = PROJECT_ROOT / "data"
INPUT_DIR = DATA_DIR / "input"

# Qdrant local storage (used only when QDRANT_URL is not set)
QDRANT_STORAGE_PATH = str(DATA_DIR / "qdrant_storage")

# Folder where images extracted from PDFs are saved.
PROCESSED_IMAGES_DIR = DATA_DIR / "processed" / "images"


# --------------------------------
# FILE VALIDATION CONFIGURATION
# --------------------------------

# Supported file extensions.
# Must match the extractors registered in
# src/ingestion/document_extractor.py (EXTRACTORS).
SUPPORTED_EXTENSIONS = {".txt", ".pdf", ".docx", ".xlsx", ".csv"}

# Maximum allowed file size.
MAX_FILE_SIZE_MB = 50
MAX_FILE_SIZE_BYTES = MAX_FILE_SIZE_MB * 1024 * 1024


# --------------------------------
# MULTIPLE-DOCUMENT INGESTION
# --------------------------------

# Number of documents processed at the same time. Extraction and OCR
# run in parallel; embedding and PDF conversion take turns, so a small
# number keeps CPU and memory use predictable. (env)
INGESTION_MAX_WORKERS = int(os.getenv("INGESTION_MAX_WORKERS", "2"))


# --------------------------------
# PDF EXTRACTION CONFIGURATION
# --------------------------------

PDF_DO_OCR = True
PDF_OCR_LANGUAGES = ["en"]
PDF_DO_TABLE_STRUCTURE = True
PDF_GENERATE_PICTURE_IMAGES = True
PDF_IMAGES_SCALE = 2.0


# --------------------------------
# IMAGE OCR CONFIGURATION (TESSERACT)
# --------------------------------

# Tesseract executable location. Can be overridden with the
# TESSERACT_CMD environment variable.
TESSERACT_CMD = os.getenv(
    "TESSERACT_CMD",
    r"C:\Program Files\Tesseract-OCR\tesseract.exe"
)

OCR_LANGUAGE = "eng"
OCR_CONFIG = "--oem 3 --psm 11"

# Image pre-processing before OCR.
OCR_RESIZE_FACTOR = 2
OCR_CONTRAST_FACTOR = 2
OCR_BINARY_THRESHOLD = 160

# Words with a confidence at or below this value are ignored.
OCR_MIN_CONFIDENCE = 0


# --------------------------------
# DOCUMENT CHUNKING CONFIGURATION
# --------------------------------

CHUNK_SIZE = 1200
CHUNK_OVERLAP = 150
CHUNK_SEPARATORS = ["\n\n", "\n", ". ", " ", ""]


# --------------------------------
# EMBEDDING MODEL CONFIGURATION
# --------------------------------

EMBEDDING_MODEL_NAME = "nomic-ai/nomic-embed-text-v2-moe"

# Exact model version (Hugging Face commit). The model runs custom
# code (trust_remote_code), so pinning prevents an unreviewed
# upstream change from being downloaded and executed.
EMBEDDING_MODEL_REVISION = "1066b6599d099fbb93dfcb64f9c37a7c9e503e85"

EMBEDDING_BATCH_SIZE = 8

# Task prefixes required by the nomic embedding model.
EMBEDDING_DOCUMENT_PREFIX = "search_document"
EMBEDDING_QUERY_PREFIX = "search_query"


# --------------------------------
# VECTOR DATABASE CONFIGURATION
# --------------------------------

QDRANT_COLLECTION_NAME = "enterprise_documents"

# Qdrant server address, e.g. "http://127.0.0.1:6333" (prefer 127.0.0.1
# over "localhost", see REDIS_HOST below). (env)
# When not set, the local file storage (QDRANT_STORAGE_PATH) is used.
QDRANT_URL = os.getenv("QDRANT_URL") or None
QDRANT_API_KEY = os.getenv("QDRANT_API_KEY") or None  # (env)


# --------------------------------
# RETRIEVAL CONFIGURATION
# --------------------------------

DEFAULT_TOP_K = 10

# Maximum candidate chunks fetched from Qdrant for keyword search.
KEYWORD_CANDIDATE_LIMIT = 100

# Reciprocal Rank Fusion constant used by hybrid ranking.
RRF_K = 60

# Extra relevance given when the full query phrase appears in a chunk.
PHRASE_MATCH_BOOST = 2


# --------------------------------
# RE-RANKING CONFIGURATION
# --------------------------------

# Re-rank hybrid search results with a cross-encoder before answering.
# False keeps the hybrid (RRF) order and DEFAULT_TOP_K chunks.
RERANKER_ENABLED = True

# Small English cross-encoder (about 90 MB), fast enough on a CPU.
RERANKER_MODEL_NAME = "cross-encoder/ms-marco-MiniLM-L-6-v2"

# Exact model version (Hugging Face commit), pinned like the embedding model.
RERANKER_MODEL_REVISION = "233902d25c440f23af6f7d6e94d2946bac0bee0a"

# Maximum tokens of question + chunk the cross-encoder reads.
RERANKER_MAX_LENGTH = 512

# Chunks scored per model call. 1 is fastest on a CPU: batches are padded
# to their longest chunk, and chunk lengths vary a lot (same scores).
RERANKER_BATCH_SIZE = 1

# Hybrid search candidates passed to the cross-encoder.
RERANK_CANDIDATES = 20

# Chunks kept after re-ranking and sent to the language model.
RERANK_TOP_K = 5

# --------------------------------
# REDIS CONFIGURATION
# --------------------------------

# Use 127.0.0.1 rather than "localhost": on Windows "localhost" tries
# IPv6 first, which adds seconds per connection to Docker services
# that listen on IPv4 only.
REDIS_HOST = os.getenv("REDIS_HOST", "127.0.0.1")  # (env)
REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))  # (env)
REDIS_DB = int(os.getenv("REDIS_DB", "0"))  # (env)
REDIS_PASSWORD = os.getenv("REDIS_PASSWORD") or None  # (env)

# Seconds to wait for Redis before treating it as unavailable.
# The cache is optional: when Redis is down, searches still work.
REDIS_SOCKET_TIMEOUT = 2

CACHE_TTL = 1800  # 30 minutes

# Redis key holding the current cache version.
# Incrementing it makes all older cache keys unreachable.
CACHE_VERSION_KEY = "rag_cache_version"
CACHE_KEY_PREFIX = "rag_cache"


# --------------------------------
# GUARDRAIL SETTINGS
# --------------------------------

# Allowed document access categories.
VALID_ACCESS_TAGS = {"internal", "external", "pii"}

# Maximum user query length.
MAX_QUERY_LENGTH = 5000

# Minimum semantic similarity score for retrieved chunks.
MIN_RELEVANCE_SCORE = 0.35

# Regular expressions for common prompt injection attempts.
# This is a basic heuristic check, not a complete security solution.
PROMPT_INJECTION_PATTERNS = [
    r"ignore\s+(all\s+)?previous\s+instructions",
    r"ignore\s+(all\s+)?above\s+instructions",
    r"reveal\s+(your\s+)?system\s+prompt",
    r"show\s+(me\s+)?your\s+system\s+prompt",
    r"reveal\s+hidden\s+instructions",
    r"act\s+as\s+if\s+you\s+have\s+no\s+restrictions",
    r"bypass\s+(all\s+)?security",
    r"override\s+(all\s+)?instructions"
]


# --------------------------------
# DATABASE (users, permissions, documents, chat history)
# --------------------------------

# SQLAlchemy URL of the PostgreSQL database. (env)
DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg://rag_app:change-me@127.0.0.1:5433/enterprise_rag"
)

# Folder where uploaded files are stored (stage 5 API).
UPLOAD_DIR = DATA_DIR / "uploads"


# --------------------------------
# AUTHENTICATION AND ACCESS CONTROL
# --------------------------------

# Roles, from least to most privileged:
#   viewer - ask questions, view documents they are allowed to access
#   editor - viewer + upload documents and manage their own uploads
#   admin  - editor + manage users and all documents
USER_ROLES = ("viewer", "editor", "admin")

# Sessions expire this many hours after login.
SESSION_TTL_HOURS = int(os.getenv("SESSION_TTL_HOURS", "8"))  # (env)

# Password rules. bcrypt only uses the first 72 bytes of a password,
# so longer passwords are rejected rather than silently truncated.
PASSWORD_MIN_LENGTH = 12
PASSWORD_MAX_BYTES = 72

# Lock an account for LOCKOUT_MINUTES after this many failed logins.
MAX_FAILED_LOGINS = 5
LOCKOUT_MINUTES = 15


# --------------------------------
# WEB API
# --------------------------------

# Browser cookies. The session cookie is httpOnly (JavaScript cannot
# read it). The CSRF cookie is readable by the frontend, which sends
# its value back in the X-CSRF-Token header on every change request.
SESSION_COOKIE_NAME = "rag_session"
CSRF_COOKIE_NAME = "rag_csrf"
CSRF_HEADER_NAME = "X-CSRF-Token"

# Send cookies over HTTPS only. Must be true in production;
# false allows local development over http://localhost. (env)
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "false").lower() == "true"

# Browser origins allowed to call the API from another address,
# comma separated, e.g. "https://rag.company.com". Not needed when the
# frontend is served from the same address (or the Vite dev proxy). (env)
CORS_ORIGINS = [
    origin.strip()
    for origin in os.getenv("CORS_ORIGINS", "").split(",")
    if origin.strip()
]

# Upload limits per request.
MAX_FILES_PER_UPLOAD = 20
MAX_UPLOAD_REQUEST_BYTES = MAX_FILES_PER_UPLOAD * MAX_FILE_SIZE_BYTES


# --------------------------------
# APPLICATION RUN SETTINGS (main.py)
# --------------------------------

# Documents ingested when main.py runs.
# Supported formats: .txt, .pdf, .docx, .xlsx, .csv
INGESTION_FILE_PATHS = [
    "data/input/employees_sample.csv"
]

# Access tags assigned to newly ingested documents.
DEFAULT_DOCUMENT_ACCESS_TAGS = ["internal"]

# Permissions of the user asking questions.
DEFAULT_USER_PERMISSIONS = ["internal"]

# Set to True to delete the Qdrant collection and clear the
# search cache before ingesting (forces a full re-index).
RESET_COLLECTION_ON_START = False
