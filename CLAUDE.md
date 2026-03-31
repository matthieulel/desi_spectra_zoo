# DESI Spectra Zoo

Expert spectrum annotation tool for DESI. Users classify spectra one-by-one to build a Gold dataset of labelled astronomical objects.

## Tech Stack

- **Framework**: Dash (Plotly) with dash-bootstrap-components
- **Server**: Gunicorn (Flask under the hood via `app.server`)
- **Data**: HuggingFace datasets streaming (`MultimodalUniverse/desi`)
- **Plots**: Matplotlib (dark theme, spectral line annotations)
- **Persistence**: HuggingFace Hub `CommitScheduler` for annotation state and logs
- **Deployment**: Docker on HuggingFace Spaces (port 7860)
- **Python**: 3.9+

## Project Structure

```
app.py                      # Entry point, creates Dash app
dataset_config.yaml         # Dataset config, filters, annotation categories
src/
  config.py                 # Env vars, YAML config loading, constants
  annotations.py            # Annotation state management, spectrum selection
  callbacks.py              # Dash callbacks (annotation clicks, skip, recent panel)
  components.py             # UI layout, spectrum display, annotation buttons, CSS theme
  spectrum_data.py          # HF streaming loader, spectrum extraction, matplotlib plots
  hf_logging.py             # JSONL annotation event logging via CommitScheduler
```

## Running Locally

```bash
# Create .env with HF_TOKEN and HF_LOG_REPO_ID (optional, app works without)
python app.py
# Serves at http://localhost:7860
```

## Key Patterns

- **Annotation state** is thread-safe (`threading.Lock`) and saved to `state/annotations.json` on every annotation, synced to HF Hub periodically
- **Spectrum selection** picks random un-annotated spectra; prefers those with cached plots for instant display
- **Annotation categories** are configurable in `dataset_config.yaml` (Galaxy, Star, QSO, Interesting, Bad Data)
- **Spectrum filters** (redshift range, S/N, ZWARN) are configurable in `dataset_config.yaml`
- **Spectrum plots** are generated with matplotlib and cached as PNGs on disk (`cache/plots/`)
- **Background pre-fetch** thread downloads and renders remaining spectra after the app starts (first 4 are synchronous)
- **Callbacks** use Dash `ctx.triggered_id` to determine which annotation button was clicked
- **Plots** served via Flask route `/spectrum-plots/<idx>.png` from the cache directory

## Environment Variables

- `HF_TOKEN` - HuggingFace API token (read/write)
- `HF_LOG_REPO_ID` - Dataset repo for annotation state and logs (e.g. `username/desi-spectra-zoo-logs`)
- `HF_LOG_EVERY_MINUTES` - Sync interval (default: 10)
