"""
Background processing of uploaded documents.

Upload requests return immediately; documents are processed here by a
small pool of worker threads (INGESTION_MAX_WORKERS), shared by all
requests, so CPU and memory use stay bounded however many files are
uploaded at once.
"""

import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from config.settings import INGESTION_MAX_WORKERS

logger = logging.getLogger(__name__)

_executor: ThreadPoolExecutor | None = None


def submit(task: Callable, *args):
    """Run task(*args) on a background worker."""

    global _executor

    if _executor is None:
        _executor = ThreadPoolExecutor(
            max_workers=max(1, INGESTION_MAX_WORKERS),
            thread_name_prefix="ingestion"
        )

    future = _executor.submit(task, *args)
    future.add_done_callback(_log_unexpected_error)

    return future


def _log_unexpected_error(future):
    error = future.exception()
    if error is not None:
        logger.error("Background ingestion task failed", exc_info=error)


def shutdown():
    """
    Stop the workers when the application stops. Documents that were
    still queued or processing are picked up again on the next start
    (see document_service.resume_unfinished_documents).
    """

    global _executor

    if _executor is not None:
        _executor.shutdown(wait=False, cancel_futures=True)
        _executor = None
