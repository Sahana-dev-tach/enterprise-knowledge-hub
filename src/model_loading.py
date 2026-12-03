"""
Shared lock for loading machine-learning models.

Loading models with PyTorch/transformers temporarily changes global
library state, so two models must never be loaded at the same time in
one process (e.g. the embedding model by one ingestion worker while
another worker's Docling loads its PDF models). Doing so can fail with
"Cannot copy out of meta tensor". Every model loader takes this lock.
"""

import threading

MODEL_LOAD_LOCK = threading.RLock()
