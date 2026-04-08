"""DESI spectrum data: streaming loader, plot generation, and caching.

Architecture:
- Full metadata index: ALL rows' metadata loaded at startup (no spectrum arrays).
  Enables filtering across the entire dataset.
- On-demand spectrum fetch: when filters select new spectra, their spectrum data
  is downloaded in background and plots generated progressively.
- Initial quick pool: a small batch of spectra with full data for immediate display.
"""

from __future__ import annotations

import io
import logging
import random
import threading
import time
from pathlib import Path

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from src.config import (
    DATASET_ID,
    DATASET_CONFIG,
    DATASET_SPLIT,
    HF_TOKEN,
    ID_COLUMN,
    SPECTRUM_COLUMN,
    PLOT_CACHE_DIR,
    PLOT_SMOOTH,
)

logger = logging.getLogger(__name__)

# Rest-frame spectral lines (Angstroms)
LINES = {
    "Lyα": 1216, "CIV": 1549, "CIII]": 1909, "MgII": 2798,
    "[OII]": 3727, "CaK": 3934, "CaH": 3969,
    "Hδ": 4102, "Hγ": 4340, "Hβ": 4861,
    "[OIII]4959": 4959, "[OIII]5007": 5007,
    "MgI": 5175, "NaD": 5893,
    "Hα": 6563, "[NII]": 6584, "[SII]6717": 6717, "[SII]6731": 6731,
}

_BG_COLOR = "#0a0a1e"
_SHUFFLE_BUFFER = 200

_META_COLUMNS = [
    ID_COLUMN, "Z", "ZERR", "ZWARN", "EBV",
    "FLUX_G", "FLUX_R", "FLUX_Z",
    "FIBERFLUX_G", "FIBERFLUX_R", "FIBERFLUX_Z",
]

# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------
_lock = threading.Lock()
_metadata_cache: dict[int, dict] = {}  # active pool metadata (initial + fetched)
_row_cache: dict[int, dict] = {}       # full row data for plot generation

# Full metadata index: ALL dataset rows (dataset-order index → metadata)
_full_metadata: dict[int, dict] = {}
_full_metadata_ready = threading.Event()
_full_metadata_total: int = 0  # total rows in dataset

# Background fetch control
_fetch_cancel = threading.Event()

_plot_dir = Path(PLOT_CACHE_DIR)


# ---------------------------------------------------------------------------
# Streaming dataset factory
# ---------------------------------------------------------------------------

def _make_streaming_dataset(with_spectrum: bool = True):
    """Return a sequential streaming dataset iterator over ALL rows.

    with_spectrum=False skips the spectrum column at the Parquet level.
    """
    from datasets import load_dataset

    ds = load_dataset(
        DATASET_ID,
        DATASET_CONFIG,
        split=DATASET_SPLIT,
        streaming=True,
        token=HF_TOKEN if HF_TOKEN else None,
    )

    features = getattr(ds, "features", None) or {}

    if not with_spectrum:
        meta_cols = [c for c in _META_COLUMNS if c in features]
        if meta_cols:
            ds = ds.select_columns(meta_cols)

    return ds


def _row_to_meta(row: dict) -> dict:
    """Extract metadata fields from a dataset row."""
    return {
        ID_COLUMN: row.get(ID_COLUMN),
        "Z": row.get("Z", 0),
        "ZERR": row.get("ZERR", 0),
        "ZWARN": row.get("ZWARN", False),
        "EBV": row.get("EBV", 0),
        "FLUX_G": row.get("FLUX_G", 0),
        "FLUX_R": row.get("FLUX_R", 0),
        "FLUX_Z": row.get("FLUX_Z", 0),
        "FIBERFLUX_G": row.get("FIBERFLUX_G", 0),
        "FIBERFLUX_R": row.get("FIBERFLUX_R", 0),
        "FIBERFLUX_Z": row.get("FIBERFLUX_Z", 0),
    }


# ---------------------------------------------------------------------------
# Metadata accessors
# ---------------------------------------------------------------------------

def register_metadata(metadata_map: dict[int, dict]):
    """Bulk-register row metadata from streaming init (keyed by sequential ID)."""
    with _lock:
        _metadata_cache.update(metadata_map)


def _get_meta(row_index: int) -> dict | None:
    """Get metadata for a row, preferring full index, falling back to active cache."""
    with _lock:
        meta = _full_metadata.get(row_index)
        if meta is None:
            meta = _metadata_cache.get(row_index)
    return meta


def get_display_name(row_index: int) -> str:
    """Return a human-readable name for a spectrum."""
    meta = _get_meta(row_index)
    if meta is not None:
        id_val = meta.get(ID_COLUMN)
        if id_val is not None:
            return str(id_val)
    return f"Spectrum #{row_index}"


def get_display_info(row_index: int) -> dict:
    """Return full metadata for display (object_id, Z, ZERR, ZWARN, EBV)."""
    meta = _get_meta(row_index)
    if meta:
        return {
            "object_id": str(meta.get(ID_COLUMN, f"Spectrum #{row_index}")),
            "Z": float(meta.get("Z", 0)),
            "ZERR": float(meta.get("ZERR", 0)),
            "ZWARN": meta.get("ZWARN", False),
            "EBV": float(meta.get("EBV", 0)),
        }
    return {"object_id": f"Spectrum #{row_index}", "Z": 0, "ZERR": 0,
            "ZWARN": False, "EBV": 0}


def find_by_object_id(search_id: str) -> int | None:
    """Find the dataset index for a given object ID string."""
    search_id = search_id.strip()
    if not search_id:
        return None
    # Search full index first, then active cache
    with _lock:
        source = _full_metadata if _full_metadata else _metadata_cache
        for idx, meta in source.items():
            if str(meta.get(ID_COLUMN, "")) == search_id:
                return idx
    return None


# ---------------------------------------------------------------------------
# Plot cache (PNG files on disk)
# ---------------------------------------------------------------------------

def get_plot_path(idx: int) -> Path | None:
    """Public API: return the filesystem path to a spectrum plot PNG.

    If the plot is not cached yet but the row data is available,
    generate the plot on-the-fly.
    """
    path = _plot_dir / f"{idx}.png"
    if path.exists():
        return path
    # Try to generate on-the-fly from row cache
    with _lock:
        row = _row_cache.get(idx)
    if row is not None:
        try:
            png_bytes = _generate_plot(idx, row)
            _plot_dir.mkdir(parents=True, exist_ok=True)
            path.write_bytes(png_bytes)
            return path
        except Exception:
            pass
    return None


def is_plot_cached(idx: int) -> bool:
    """Return True if the plot for *idx* is already on disk."""
    return (_plot_dir / f"{idx}.png").exists()


def ensure_pair_plots(a: int, b: int) -> None:
    """Ensure plots for a pair exist. Generate on-the-fly from row cache if needed."""
    _ensure_plot(a)
    _ensure_plot(b)


def ensure_plot(idx: int) -> None:
    """Ensure a single spectrum plot exists. Generate from row cache if needed."""
    _ensure_plot(idx)


def _ensure_plot(idx: int) -> Path | None:
    """Return path to cached plot PNG, generating from row cache if possible."""
    path = _plot_dir / f"{idx}.png"
    if path.exists():
        return path
    with _lock:
        row = _row_cache.get(idx)
    if row is None:
        return None
    png_bytes = _generate_plot(idx, row)
    path.write_bytes(png_bytes)
    return path


# ---------------------------------------------------------------------------
# Spectrum extraction
# ---------------------------------------------------------------------------

def _extract(row: dict):
    """Extract flux, wavelength, ivar, mask arrays from a dataset row."""
    spec = row.get(SPECTRUM_COLUMN, {})
    if isinstance(spec, dict):
        flux = np.array(spec.get("flux", []), dtype=np.float64)
        lam = np.array(
            spec.get("lambda", spec.get("lambda_", spec.get("wavelength", []))),
            dtype=np.float64,
        )
        ivar = np.array(spec.get("ivar", []), dtype=np.float64)
        mask = np.array(spec.get("mask", np.zeros(len(flux))), dtype=np.float64)
    else:
        flux = np.array(spec if isinstance(spec, list) else [], dtype=np.float64)
        lam, ivar, mask = np.array([]), np.array([]), np.array([])

    if len(lam) == 0 or np.all(lam == 0):
        lam = np.linspace(3600, 9800, max(len(flux), 7781))
    if len(ivar) == 0:
        ivar = np.ones_like(flux)
    if len(mask) == 0:
        mask = np.zeros_like(flux)
    return flux, lam, ivar, mask


# ---------------------------------------------------------------------------
# Dark-themed plot generation
# ---------------------------------------------------------------------------

def _generate_plot(idx: int, row: dict) -> bytes:
    """Generate a dark-themed spectrum plot and return PNG bytes."""
    flux, lam, ivar, mask = _extract(row)

    z = float(row.get("Z", 0))
    zerr = float(row.get("ZERR", 0))
    oid = str(row.get(ID_COLUMN, "?"))
    zwarn = row.get("ZWARN", False)

    fig, ax = plt.subplots(figsize=(18, 6), facecolor=_BG_COLOR)
    ax.set_facecolor(_BG_COLOR)

    if len(flux) == 0:
        ax.text(0.5, 0.5, f"No data for spectrum #{idx}",
                transform=ax.transAxes, ha="center", fontsize=14, color="white")
        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=150, facecolor=_BG_COLOR)
        plt.close(fig)
        buf.seek(0)
        return buf.getvalue()

    good = np.isfinite(flux) & np.isfinite(lam)
    if len(mask) == len(flux):
        good &= mask == 0

    # Optional smoothing
    fp = flux.copy()
    smooth = PLOT_SMOOTH
    if smooth > 1:
        fp = np.convolve(flux, np.ones(smooth) / smooth, mode="same")
        ax.plot(lam[good], flux[good], color="#4fc3f7", alpha=0.15, lw=0.3,
                rasterized=True)

    ax.plot(lam[good], fp[good], color="#4fc3f7", lw=0.6, alpha=0.9,
            rasterized=True)

    # Masked pixels
    if len(mask) == len(flux):
        bad = np.isfinite(flux) & np.isfinite(lam) & (mask != 0)
        if np.sum(bad) > 0:
            ax.scatter(lam[bad], flux[bad], c="#ff5252", s=1, alpha=0.3, zorder=0)

    ax.axhline(0, color="gray", ls="-", alpha=0.2, lw=0.5)

    # Spectral lines at observed wavelengths
    line_colors = plt.cm.Set2(np.linspace(0, 1, len(LINES)))
    for i, (name, rest_lam) in enumerate(LINES.items()):
        obs_lam = rest_lam * (1 + z)
        if lam.min() <= obs_lam <= lam.max():
            ax.axvline(obs_lam, color=line_colors[i], alpha=0.35, ls="--", lw=0.6)
            ax.text(obs_lam + 5, 0.95, name, rotation=90, fontsize=7,
                    color="#e8e8d8", ha="left", va="top",
                    transform=ax.get_xaxis_transform(), alpha=0.85)

    # Title
    title = f"{oid}   •   z = {z:.4f} ± {zerr:.4f}"
    if zwarn:
        title += "   •   ⚠ ZWARN"
    ax.set_title(title, fontsize=14, fontweight="bold", color="white", pad=10)

    # Axes styling
    ax.set_xlabel("Observed Wavelength (Å)", fontsize=12, color="#8899aa")
    ax.set_ylabel("Flux", fontsize=12, color="#8899aa")
    ax.tick_params(colors="#667788", labelsize=9)
    ax.grid(True, alpha=0.08, color="white")

    for spine in ax.spines.values():
        spine.set_color((1, 1, 1, 0.1))

    # S/N annotation
    vs = good & (ivar > 0)
    if np.sum(vs) > 10:
        snr = np.nanmedian(np.abs(flux[vs]) * np.sqrt(ivar[vs]))
        ax.text(0.02, 0.93, f"S/N ≈ {snr:.1f}", transform=ax.transAxes,
                fontsize=10, va="top", color="#aabbcc",
                bbox=dict(boxstyle="round,pad=0.3", fc="#151525",
                          ec="#334455", alpha=0.9))

    # Y-axis limits
    if np.sum(good) > 100:
        p1, p99 = np.nanpercentile(fp[good], [1, 99])
        margin = (p99 - p1) * 0.3
        ax.set_ylim(p1 - margin, p99 + margin)

    plt.tight_layout()

    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=200, facecolor=_BG_COLOR,
                bbox_inches="tight")
    plt.close(fig)
    buf.seek(0)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Pool initialisation
# ---------------------------------------------------------------------------

def sample_pool_streaming(
    pool_size: int,
    seed: int | None = None,
    prefetch_plots: int = 4,
) -> tuple[list[int], dict[int, dict], int]:
    """Build the initial quick pool and start full metadata loading in background.

    Uses **sequential dataset-order** indexing (no shuffle) so that the initial
    pool indices are consistent with the full metadata index loaded later.

    1. Streams metadata for first `pool_size` rows (sequential, fast).
    2. Streams spectrum data for the first `prefetch_plots` synchronously.
    3. Continues spectrum data for the rest in background.
    4. Starts a background thread to load ALL metadata (full dataset index).

    Returns:
        ids: dataset-order ints 0..pool_size-1
        metadata_map: {id -> metadata dict}
        seed: kept for API compat
    """
    if seed is None:
        seed = random.randint(0, 2**32 - 1)

    _plot_dir.mkdir(parents=True, exist_ok=True)

    # --- Phase 1: metadata for first pool_size rows (sequential, fast) ---
    logger.info("Streaming metadata for initial pool of %d spectra (sequential)...",
                pool_size)

    ds_meta = _make_streaming_dataset(with_spectrum=False)

    ids: list[int] = []
    metadata_map: dict[int, dict] = {}
    for i, row in enumerate(ds_meta):
        if i >= pool_size:
            break
        metadata_map[i] = _row_to_meta(row)
        ids.append(i)

    logger.info("All %d initial spectrum IDs ready", len(ids))

    # --- Phase 2: spectrum data for first N plots (synchronous) ---
    ds_full = _make_streaming_dataset(with_spectrum=True)
    spec_it = iter(ds_full)
    sync_count = min(prefetch_plots, pool_size)

    for i in range(sync_count):
        try:
            row = next(spec_it)
        except StopIteration:
            break
        with _lock:
            _row_cache[i] = row
        if not is_plot_cached(i):
            try:
                png_bytes = _generate_plot(i, row)
                (_plot_dir / f"{i}.png").write_bytes(png_bytes)
            except Exception as e:
                logger.warning("Plot generation failed for spectrum %d: %s", i, e)
        logger.info("Pre-fetched plot %d/%d", i + 1, sync_count)

    logger.info("%d plots cached — app ready, %d remaining after metadata load",
                sync_count, pool_size - sync_count)

    # --- Background: full metadata FIRST, then remaining initial pool spectra ---
    # Serializing avoids bandwidth competition between two concurrent streams.
    _pool_size_for_bg = pool_size
    _sync_count_for_bg = sync_count

    def _bg_metadata_then_spectra():
        # 1) Load full metadata index (metadata-only, fast)
        _load_full_metadata_index()

        # 2) Load remaining initial pool spectra (with spectrum data)
        logger.info("Now loading remaining initial pool spectra %d-%d...",
                     _sync_count_for_bg, _pool_size_for_bg - 1)
        ds = _make_streaming_dataset(with_spectrum=True)
        for i, row in enumerate(ds):
            if _fetch_cancel.is_set():
                logger.info("Initial pool loading cancelled by fetch_cancel")
                break
            if i < _sync_count_for_bg:
                continue
            if i >= _pool_size_for_bg:
                break
            with _lock:
                _row_cache[i] = row
            if not is_plot_cached(i):
                try:
                    png_bytes = _generate_plot(i, row)
                    (_plot_dir / f"{i}.png").write_bytes(png_bytes)
                except Exception as e:
                    logger.warning("Background plot error at spectrum %d: %s", i, e)
        logger.info("Initial pool plot generation complete")

    threading.Thread(target=_bg_metadata_then_spectra, daemon=True).start()

    return ids, metadata_map, seed


# ---------------------------------------------------------------------------
# Full metadata index (all dataset rows)
# ---------------------------------------------------------------------------

def _load_full_metadata_index():
    """Stream ALL dataset rows (metadata-only) to build the full index.

    Runs in background at startup. Updates _full_metadata incrementally
    every 10K rows so filters can work on partial data during loading.
    """
    global _full_metadata, _full_metadata_total

    logger.info("Loading full metadata index (all rows, metadata-only)...")

    try:
        ds = _make_streaming_dataset(with_spectrum=False)
        temp: dict[int, dict] = {}
        for i, row in enumerate(ds):
            temp[i] = _row_to_meta(row)
            if (i + 1) % 10000 == 0:
                logger.info("Metadata indexed: %d rows...", i + 1)
                # Publish partial index so filters work on available data
                with _lock:
                    _full_metadata = dict(temp)
                    _full_metadata_total = len(temp)

        with _lock:
            _full_metadata = temp
            _full_metadata_total = len(temp)
        _full_metadata_ready.set()
        logger.info("Full metadata index ready: %d rows", len(temp))

    except Exception as e:
        logger.error("Failed to load full metadata index: %s", e)
        _full_metadata_ready.set()  # unblock waiters even on failure


def is_full_metadata_ready() -> bool:
    """Check if the full metadata index has finished loading."""
    return _full_metadata_ready.is_set()


def get_full_metadata_count() -> int:
    """Return total number of rows in the full metadata index (0 if not ready)."""
    with _lock:
        return _full_metadata_total


# ---------------------------------------------------------------------------
# On-demand spectrum fetching
# ---------------------------------------------------------------------------

def fetch_spectra_for_indices(indices: list[int]) -> None:
    """Download spectrum data + generate plots for given dataset-order indices.

    Streams through the dataset sequentially, collecting only the needed rows.
    Called in a background thread when filters select new spectra.
    """
    # Only fetch indices that aren't already cached
    needed = [i for i in indices if not is_plot_cached(i) and i not in _row_cache]
    if not needed:
        return

    _fetch_cancel.clear()
    target_set = set(needed)
    max_idx = max(needed)

    logger.info("Fetching spectrum data for %d spectra (up to idx %d)...",
                len(target_set), max_idx)

    try:
        ds = _make_streaming_dataset(with_spectrum=True)
        for i, row in enumerate(ds):
            if _fetch_cancel.is_set():
                logger.info("Spectrum fetch cancelled")
                return
            if i in target_set:
                with _lock:
                    _row_cache[i] = row
                    _metadata_cache[i] = _row_to_meta(row)
                if not is_plot_cached(i):
                    try:
                        png_bytes = _generate_plot(i, row)
                        _plot_dir.mkdir(parents=True, exist_ok=True)
                        (_plot_dir / f"{i}.png").write_bytes(png_bytes)
                    except Exception as e:
                        logger.warning("Plot error for spectrum %d: %s", i, e)
                target_set.discard(i)
                if not target_set:
                    break
            if i > max_idx:
                break

        logger.info("Spectrum fetch complete (%d remaining)", len(target_set))

    except Exception as e:
        logger.error("Spectrum fetch failed: %s", e)


def cancel_fetch():
    """Signal the background fetch thread to stop."""
    _fetch_cancel.set()


def get_pool() -> list[int]:
    """Return the current pool indices (all indices with metadata)."""
    with _lock:
        if _full_metadata:
            return sorted(_full_metadata.keys())
        return sorted(_metadata_cache.keys())


def get_metadata_ranges() -> dict:
    """Compute min/max for numeric metadata.

    Uses full index if available, else falls back to active pool.
    """
    with _lock:
        metas = list(_full_metadata.values()) if _full_metadata else list(_metadata_cache.values())
    if not metas:
        return {}

    def _range(key):
        vals = [float(m.get(key, 0)) for m in metas if m.get(key) is not None]
        if not vals:
            return (0, 0)
        return (min(vals), max(vals))

    return {
        "Z": _range("Z"),
        "EBV": _range("EBV"),
        "FLUX_G": _range("FLUX_G"),
        "FLUX_R": _range("FLUX_R"),
        "FLUX_Z": _range("FLUX_Z"),
    }


def get_filtered_pool(filters: dict) -> list[int]:
    """Return dataset indices matching the given filters.

    Uses full metadata index if available, otherwise the active pool.
    """
    with _lock:
        metas = dict(_full_metadata) if _full_metadata else dict(_metadata_cache)

    z_min = filters.get("z_min")
    z_max = filters.get("z_max")
    exclude_zwarn = filters.get("exclude_zwarn", False)
    ebv_max = filters.get("ebv_max")

    result = []
    for idx, meta in metas.items():
        z = float(meta.get("Z", 0))
        if z_min is not None and z < z_min:
            continue
        if z_max is not None and z > z_max:
            continue
        if exclude_zwarn and meta.get("ZWARN"):
            continue
        if ebv_max is not None and float(meta.get("EBV", 0)) > ebv_max:
            continue
        result.append(idx)

    return result
