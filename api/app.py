"""
FastAPI application.

Run:
    python -m uvicorn api.app:app --port 8001

All API routes are under /api (interactive documentation: /api/docs).
If the frontend has been built (frontend/dist), it is served at "/".
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from api.errors import (
    AuthenticationError,
    InvalidInputError,
    NotFoundError,
    PermissionDeniedError
)
from api.routes import auth, chat, documents, health, users
from api.services import ingestion_worker
from api.services.document_service import resume_unfinished_documents
from config.settings import (
    CORS_ORIGINS,
    LOG_LEVEL,
    MAX_UPLOAD_REQUEST_BYTES,
    CSRF_HEADER_NAME,
    PROJECT_ROOT
)

logger = logging.getLogger(__name__)

API_PREFIX = "/api"

# Built React app (created by "npm run build" in frontend/).
FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"

# Extra room for multipart headers around the files themselves.
MAX_REQUEST_BYTES = MAX_UPLOAD_REQUEST_BYTES + 1024 * 1024


@asynccontextmanager
async def lifespan(app: FastAPI):
    logging.basicConfig(
        level=LOG_LEVEL,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )

    try:
        resume_unfinished_documents()
    except Exception:
        logger.exception("Could not resume unfinished documents (is the database running?)")

    yield

    ingestion_worker.shutdown()


def create_app() -> FastAPI:

    app = FastAPI(
        title="Enterprise Document Retrieval API",
        lifespan=lifespan,
        docs_url=f"{API_PREFIX}/docs",
        openapi_url=f"{API_PREFIX}/openapi.json",
        redoc_url=None
    )

    # --- Cross-origin requests (only if the frontend runs elsewhere) ---
    if CORS_ORIGINS:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=CORS_ORIGINS,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
            allow_headers=["Content-Type", CSRF_HEADER_NAME],
        )

    # --- Request size limit and security headers ---
    @app.middleware("http")
    async def security_middleware(request: Request, call_next):

        content_length = request.headers.get("content-length")

        if content_length and content_length.isdigit() and int(content_length) > MAX_REQUEST_BYTES:
            return JSONResponse({"detail": "Upload is too large."}, status_code=413)

        response = await call_next(request)

        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"

        if request.url.path.startswith(API_PREFIX) and not request.url.path.startswith(
            f"{API_PREFIX}/docs"
        ):
            # API responses can contain confidential data: never cache them.
            # (Keep a stricter value a route already set, e.g. for streaming.)
            if "no-store" not in response.headers.get("Cache-Control", ""):
                response.headers["Cache-Control"] = "no-store"

        return response

    # --- Service errors -> HTTP status codes ---
    def error_handler(status_code: int):
        async def handle(request: Request, error: Exception):
            return JSONResponse({"detail": str(error)}, status_code=status_code)
        return handle

    app.add_exception_handler(InvalidInputError, error_handler(400))
    app.add_exception_handler(AuthenticationError, error_handler(401))
    app.add_exception_handler(PermissionDeniedError, error_handler(403))
    app.add_exception_handler(NotFoundError, error_handler(404))

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, error: RequestValidationError):
        # Report which fields are wrong without echoing submitted values
        # (they could be passwords).
        problems = [
            {"field": ".".join(str(part) for part in item["loc"][1:]), "message": item["msg"]}
            for item in error.errors()
        ]
        return JSONResponse({"detail": "Invalid request.", "errors": problems}, status_code=422)

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, error: Exception):
        logger.exception("Unexpected error on %s %s", request.method, request.url.path)
        return JSONResponse({"detail": "An unexpected error occurred."}, status_code=500)

    # --- Routes ---
    for router in (health.router, auth.router, documents.router, chat.router, users.router):
        app.include_router(router, prefix=API_PREFIX)

    serve_frontend(app)

    return app


# Content-Security-Policy for the web pages: only this server's own
# scripts, styles and API may be used (blocks injected scripts).
FRONTEND_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; "
    "base-uri 'self'; form-action 'self'"
)


def serve_frontend(app: FastAPI):
    """
    Serve the built React app (frontend/dist) from the same address as
    the API, so production needs a single server and no CORS.
    Skipped if the frontend has not been built (npm run build).
    """

    if not FRONTEND_DIST.is_dir():
        logger.info("Frontend build not found at %s; serving the API only.", FRONTEND_DIST)
        return

    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def frontend(path: str):
        if path.startswith("api/") or path == "api":
            return JSONResponse({"detail": "Not Found"}, status_code=404)

        # Real files (e.g. favicon) are served directly; every other path
        # is a page of the single-page app and gets index.html.
        requested = (FRONTEND_DIST / path).resolve()
        if path and requested.is_file() and FRONTEND_DIST.resolve() in requested.parents:
            return FileResponse(requested)

        return FileResponse(
            FRONTEND_DIST / "index.html",
            headers={"Content-Security-Policy": FRONTEND_CSP, "Cache-Control": "no-cache"}
        )


app = create_app()
