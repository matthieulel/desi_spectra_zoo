"""Annotation state management for DESI Spectra Zoo."""

from __future__ import annotations

import json
import random
import time
import threading
import logging
from datetime import datetime
from pathlib import Path

from huggingface_hub import CommitScheduler, hf_hub_download

from src.config import (
    DATASET_ID,
    HF_LOG_EVERY_MINUTES,
    HF_LOG_REPO_ID,
    HF_TOKEN,
)

logger = logging.getLogger(__name__)

STATE_DIR = Path("state")
STATE_FILE = STATE_DIR / "annotations.json"

_RESERVATION_TIMEOUT = 120  # seconds before a reservation expires

_lock = threading.Lock()
_state: AnnotationState | None = None
_state_scheduler = None
# {spectrum_index: (session_id, timestamp)}  — transient, not persisted
_reservations: dict[int, tuple[str, float]] = {}


def _get_display_name(row_index: int) -> str:
    try:
        from src.spectrum_data import get_display_name
        return get_display_name(row_index)
    except Exception:
        return str(row_index)


class AnnotationState:
    """Manages the collection of spectrum annotations."""

    def __init__(
        self,
        pool: list[int],
        annotations: list[dict] | None = None,
        dataset_id: str = "",
    ):
        self.pool = list(pool)
        self.annotations = annotations or []
        self.dataset_id = dataset_id

    def add(self, annotation: dict):
        self.annotations.append(annotation)

    def get_annotated_indices(self) -> set[int]:
        return {a["spectrum_index"] for a in self.annotations}

    def get_stats(self) -> dict:
        by_category: dict[str, int] = {}
        for a in self.annotations:
            cat = a.get("category", "unknown")
            by_category[cat] = by_category.get(cat, 0) + 1
        return {
            "total": len(self.annotations),
            "by_category": by_category,
            "pool_size": len(self.pool),
        }

    def get_recent(self, n: int = 8) -> list[dict]:
        return list(reversed(self.annotations[-n:]))

    def to_dict(self) -> dict:
        return {
            "dataset_id": self.dataset_id,
            "pool": self.pool,
            "annotations": self.annotations,
            "total": len(self.annotations),
        }

    @classmethod
    def from_dict(cls, d: dict) -> AnnotationState:
        return cls(
            pool=d.get("pool", []),
            annotations=d.get("annotations", []),
            dataset_id=d.get("dataset_id", ""),
        )


# ---------------------------------------------------------------------------
# Scheduler
# ---------------------------------------------------------------------------

def _init_scheduler():
    global _state_scheduler
    if not HF_LOG_REPO_ID:
        return
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    _state_scheduler = CommitScheduler(
        repo_id=HF_LOG_REPO_ID,
        repo_type="dataset",
        folder_path=STATE_DIR,
        path_in_repo=".state",
        every=HF_LOG_EVERY_MINUTES,
        token=HF_TOKEN if HF_TOKEN else None,
    )
    logger.info("Annotation state scheduler initialized (repo=%s)", HF_LOG_REPO_ID)


# ---------------------------------------------------------------------------
# Init / Load / Save
# ---------------------------------------------------------------------------

def initialize(pool_indices: list[int]):
    """Create fresh annotation state for the given pool."""
    global _state
    with _lock:
        _state = AnnotationState(pool=pool_indices, dataset_id=DATASET_ID)
    _save_state()
    _init_scheduler()
    logger.info("Annotation state initialized with %d spectra", len(pool_indices))


def load_state() -> bool:
    """Try to restore annotation state from HF Hub or local file."""
    global _state
    raw = None

    if HF_LOG_REPO_ID:
        try:
            local_path = hf_hub_download(
                repo_id=HF_LOG_REPO_ID,
                repo_type="dataset",
                filename=".state/annotations.json",
                token=HF_TOKEN if HF_TOKEN else None,
                force_download=True,
            )
            with open(local_path) as f:
                raw = json.load(f)
            logger.info("Loaded annotation state from HF Hub")
        except Exception as e:
            logger.warning("Could not load state from HF: %s", e)

    if raw is None and STATE_FILE.exists():
        try:
            with open(STATE_FILE) as f:
                raw = json.load(f)
            logger.info("Loaded annotation state from local file")
        except Exception as e:
            logger.warning("Could not load local state: %s", e)

    if raw is None:
        return False

    saved_dataset = raw.get("dataset_id", "")
    if saved_dataset and saved_dataset != DATASET_ID:
        logger.info(
            "Saved state is for dataset '%s', current is '%s' — starting fresh",
            saved_dataset, DATASET_ID,
        )
        return False

    with _lock:
        _state = AnnotationState.from_dict(raw)
    _init_scheduler()
    _save_state()
    logger.info("Restored annotation state: %d annotations", len(_state.annotations))
    return True


def _save_state():
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with _lock:
        if _state is None:
            return
        data = _state.to_dict()
    if _state_scheduler is not None:
        with _state_scheduler.lock:
            with open(STATE_FILE, "w") as f:
                json.dump(data, f, indent=2)
    else:
        with open(STATE_FILE, "w") as f:
            json.dump(data, f, indent=2)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def record_annotation(
    spectrum_index: int,
    category: str,
    session_id: str,
    comment: str = "",
) -> dict:
    """Record one annotation and persist state."""
    annotation = {
        "spectrum_index": spectrum_index,
        "spectrum_name": _get_display_name(spectrum_index),
        "category": category,
        "session_id": session_id,
        "comment": comment,
        "timestamp": datetime.utcnow().isoformat(),
    }
    with _lock:
        if _state is None:
            raise RuntimeError("Annotation state not initialized")
        if spectrum_index in _state.get_annotated_indices():
            logger.info("Spectrum %d already annotated — skipping", spectrum_index)
            _reservations.pop(spectrum_index, None)
            return annotation
        _state.add(annotation)
        _reservations.pop(spectrum_index, None)
    _save_state()
    return annotation


def select_next_spectrum(filters: dict | None = None, session_id: str = "") -> int:
    """Pick the next spectrum to annotate.

    Prefers un-annotated spectra; favours those whose plots are already cached.
    If filters is provided, restricts to matching spectra.
    Reserves the chosen spectrum so other sessions won't get it.
    """
    from src.spectrum_data import get_filtered_pool, is_plot_cached

    now = time.time()

    with _lock:
        if _state is None:
            return 0
        pool = list(_state.pool)
        annotated = _state.get_annotated_indices()

        # Expire stale reservations
        expired = [idx for idx, (_, ts) in _reservations.items()
                   if now - ts > _RESERVATION_TIMEOUT]
        for idx in expired:
            del _reservations[idx]

        # Indices reserved by *other* sessions
        reserved_by_others = {
            idx for idx, (sid, _) in _reservations.items()
            if sid != session_id
        }

    # Apply filters if any
    if filters:
        pool = get_filtered_pool(filters)
        if not pool:
            with _lock:
                pool = list(_state.pool) if _state else [0]

    unavailable = annotated | reserved_by_others
    unannotated = [idx for idx in pool if idx not in unavailable]
    if not unannotated:
        # All reserved or annotated — fall back to unreserved-but-annotated
        unannotated = [idx for idx in pool if idx not in annotated]
    if not unannotated:
        # Entire pool is annotated — nothing left
        logger.info("All %d spectra in pool have been annotated!", len(pool))
        return pool[0] if pool else 0

    # Prefer spectra whose plots are already generated
    cached = [idx for idx in unannotated if is_plot_cached(idx)]
    source = cached if cached else unannotated
    chosen = random.choice(source)

    # Reserve the chosen spectrum for this session
    with _lock:
        _reservations[chosen] = (session_id, now)

    return chosen


def get_stats() -> dict:
    with _lock:
        if _state is None:
            return {"total": 0, "by_category": {}, "pool_size": 0}
        return _state.get_stats()


def get_recent(n: int = 8) -> list[dict]:
    with _lock:
        if _state is None:
            return []
        return _state.get_recent(n)
