"""DESI Spectra Zoo configuration."""

import os
from pathlib import Path

import yaml
from dotenv import load_dotenv

load_dotenv()

# HuggingFace secrets
HF_TOKEN = os.getenv("HF_TOKEN", "")
HF_LOG_REPO_ID = os.getenv("HF_LOG_REPO_ID", "")
HF_LOG_EVERY_MINUTES = int(os.getenv("HF_LOG_EVERY_MINUTES", "10"))

# Dataset
DATASET_ID = os.getenv("DATASET_ID", "MultimodalUniverse/desi")
DATASET_CONFIG = os.getenv("DATASET_CONFIG", "default")
DATASET_SPLIT = os.getenv("DATASET_SPLIT", "train")
ID_COLUMN = os.getenv("ID_COLUMN", "object_id")
SPECTRUM_COLUMN = os.getenv("SPECTRUM_COLUMN", "spectrum")

# Pool
POOL_SIZE = int(os.getenv("POOL_SIZE", "500"))
POOL_SEED = int(os.getenv("POOL_SEED", "42"))
PLOT_PREFETCH_COUNT = int(os.getenv("PLOT_PREFETCH_COUNT", "4"))

# Plot cache
PLOT_CACHE_DIR = os.getenv("PLOT_CACHE_DIR", "cache/plots")
PLOT_SMOOTH = int(os.getenv("PLOT_SMOOTH", "3"))

# ---------- YAML configuration ----------
_config_path = Path(__file__).parent.parent / "dataset_config.yaml"
_yaml_config: dict = {}
if _config_path.exists():
    with open(_config_path) as f:
        _yaml_config = yaml.safe_load(f) or {}

# Annotation categories (from YAML, with sensible defaults)
ANNOTATION_CATEGORIES: list[dict] = _yaml_config.get("annotation_categories", [
    {"id": "galaxy", "label": "Galaxy", "icon": "fa-circle", "color": "#42a5f5"},
    {"id": "star", "label": "Star", "icon": "fa-star", "color": "#ffd54f"},
    {"id": "qso", "label": "QSO", "icon": "fa-bolt", "color": "#ef5350"},
    {"id": "interesting", "label": "Interesting", "icon": "fa-gem", "color": "#ab47bc"},
    {"id": "bad_data", "label": "Bad Data", "icon": "fa-times-circle", "color": "#78909c"},
])

# Spectrum selection filters (null = disabled)
_filters: dict = _yaml_config.get("filters", {})
FILTER_MIN_REDSHIFT = _filters.get("min_redshift")
FILTER_MAX_REDSHIFT = _filters.get("max_redshift")
FILTER_MIN_SNR = _filters.get("min_snr")
FILTER_EXCLUDE_ZWARN = _filters.get("exclude_zwarn", False)
