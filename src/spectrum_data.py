"""DESI spectrum data: streaming loader, plot generation, and caching.

Two-pass streaming:
- Pass 1: metadata-only streaming (fast, all spectra)
- Pass 2: full spectrum streaming for plot generation (background)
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

# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------
_lock = threading.Lock()
_metadata_cache: dict[int, dict] = {}
_row_cache: dict[int, dict] = {}  # full row data for on-demand plot generation

_plot_dir = Path(PLOT_CACHE_DIR)


# ---------------------------------------------------------------------------
# Streaming dataset factory
# ---------------------------------------------------------------------------

def _make_dataset(seed: int, pool_size: int, with_spectrum: bool = True):
    """Return a shuffled, length-limited streaming dataset iterator.

    with_spectrum=False skips the spectrum column entirely at the Parquet level.
    Both modes use the same seed+buffer so row i is always the same spectrum.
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
        meta_cols = [c for c in [
            ID_COLUMN, "Z", "ZERR", "ZWARN", "EBV",
            "FLUX_G", "FLUX_R", "FLUX_Z",
            "FIBERFLUX_G", "FIBERFLUX_R", "FIBERFLUX_Z",
        ] if c in features]
        if meta_cols:
            ds = ds.select_columns(meta_cols)

    ds = ds.shuffle(seed=seed, buffer_size=_SHUFFLE_BUFFER)
    ds = ds.take(pool_size)
    return iter(ds)


# ---------------------------------------------------------------------------
# Metadata accessors
# ---------------------------------------------------------------------------

def register_metadata(metadata_map: dict[int, dict]):
    """Bulk-register row metadata from streaming init (keyed by sequential ID)."""
    with _lock:
        _metadata_cache.update(metadata_map)


def get_display_name(row_index: int) -> str:
    """Return a human-readable name for a spectrum."""
    with _lock:
        meta = _metadata_cache.get(row_index)
    if meta is not None:
        id_val = meta.get(ID_COLUMN)
        if id_val is not None:
            return str(id_val)
    return f"Spectrum #{row_index}"


def get_display_info(row_index: int) -> dict:
    """Return full metadata for display (object_id, Z, ZERR, ZWARN, EBV)."""
    with _lock:
        meta = _metadata_cache.get(row_index)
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
    """Find the pool index for a given object ID string. Returns None if not found."""
    search_id = search_id.strip()
    if not search_id:
        return None
    with _lock:
        for idx, meta in _metadata_cache.items():
            if str(meta.get(ID_COLUMN, "")) == search_id:
                return idx
    return None


def get_row_index_by_id(display_name: str) -> int | None:
    """Reverse-lookup: return the row index for a given display name, or None."""
    with _lock:
        for row_index, meta in _metadata_cache.items():
            if meta is not None and str(meta.get(ID_COLUMN)) == display_name:
                return row_index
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
    ax.set_xlabel("Wavelength (Å)", fontsize=12, color="#8899aa")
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
    """Build the spectrum pool, caching a small batch of plots before returning.

    Two-pass streaming approach:
    - Pass 1: metadata only (fast, all spectra) — no spectrum arrays downloaded
    - Pass 2: full rows for plot generation — first N sync, rest background

    Returns:
        ids: sequential ints 0..N-1
        metadata_map: {id -> metadata dict}
        seed: seed used
    """
    if seed is None:
        seed = random.randint(0, 2**32 - 1)

    _plot_dir.mkdir(parents=True, exist_ok=True)

    # Pass 1: metadata only — fast, no spectrum data downloaded
    logger.info("Streaming metadata for %d spectra (seed=%d)...", pool_size, seed)
    ids: list[int] = []
    metadata_map: dict[int, dict] = {}

    for i, row in enumerate(_make_dataset(seed, pool_size, with_spectrum=False)):
        metadata_map[i] = {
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
        ids.append(i)

    logger.info("All %d spectrum IDs ready", len(ids))

    # Pass 2: full rows for plot generation — same seed => same row order
    spec_it = _make_dataset(seed, pool_size, with_spectrum=True)
    sync_count = min(prefetch_plots, pool_size)

    for i in range(sync_count):
        row = next(spec_it)
        with _lock:
            _row_cache[i] = row
        if not is_plot_cached(i):
            try:
                png_bytes = _generate_plot(i, row)
                (_plot_dir / f"{i}.png").write_bytes(png_bytes)
            except Exception as e:
                logger.warning("Plot generation failed for spectrum %d: %s", i, e)
        logger.info("Pre-fetched plot %d/%d", i + 1, sync_count)

    logger.info("%d plots cached — app ready, %d remaining in background",
                sync_count, pool_size - sync_count)

    if sync_count < pool_size:
        def _bg():
            for i in range(sync_count, pool_size):
                try:
                    row = next(spec_it)
                    with _lock:
                        _row_cache[i] = row
                    if not is_plot_cached(i):
                        png_bytes = _generate_plot(i, row)
                        (_plot_dir / f"{i}.png").write_bytes(png_bytes)
                except StopIteration:
                    break
                except Exception as e:
                    logger.warning("Background plot error at spectrum %d: %s", i, e)
            logger.info("Background plot generation complete")

        threading.Thread(target=_bg, daemon=True).start()

    return ids, metadata_map, seed


def get_pool() -> list[int]:
    """Return the current pool indices."""
    with _lock:
        return sorted(_metadata_cache.keys())


def get_metadata_ranges() -> dict:
    """Compute min/max for numeric metadata across the pool.

    Used by the UI to set slider ranges.
    """
    with _lock:
        metas = list(_metadata_cache.values())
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
    """Return pool indices matching the given filters.

    filters is a dict with optional keys:
      z_min, z_max: redshift range
      exclude_zwarn: bool
      ebv_max: max EBV
      snr_min: minimum S/N (approximated from FLUX_R if available)
    """
    with _lock:
        metas = dict(_metadata_cache)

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
