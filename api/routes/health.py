"""Health check for monitoring and load balancers."""

import logging

from fastapi import APIRouter, Response
from sqlalchemy import text

from api.database import get_db
from api.schemas import HealthOut
from src.cache.redis_cache import is_redis_available
from src.vector_store.vector_store import qdrant_connection

router = APIRouter(tags=["health"])
logger = logging.getLogger(__name__)


def check(name: str, test) -> str:
    try:
        test()
        return "ok"
    except Exception as error:
        logger.warning("Health check %s failed: %s", name, error)
        return "unavailable"


def check_database():
    with get_db() as db:
        db.execute(text("select 1"))


def check_qdrant():
    with qdrant_connection() as client:
        client.get_collections()


@router.get("/health", response_model=HealthOut)
def health(response: Response):
    """
    "ok": everything works. "degraded": only the optional Redis cache is
    down. "unavailable" (HTTP 503): the database or Qdrant is down.
    No internal details are returned.
    """

    checks = {
        "database": check("database", check_database),
        "qdrant": check("qdrant", check_qdrant),
        "redis": "ok" if is_redis_available() else "unavailable",
    }

    if checks["database"] != "ok" or checks["qdrant"] != "ok":
        status = "unavailable"
        response.status_code = 503
    elif checks["redis"] != "ok":
        status = "degraded"
    else:
        status = "ok"

    return {"status": status, "checks": checks}
