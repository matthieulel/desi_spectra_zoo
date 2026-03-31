"""DESI Spectra Zoo – Expert spectrum annotation app."""

import logging

import dash
import dash_bootstrap_components as dbc
from flask import send_file, abort

from src.components import get_app_theme, create_layout
from src.callbacks import register_callbacks
from src import annotations
from src.spectrum_data import sample_pool_streaming, register_metadata, get_plot_path
from src.config import POOL_SIZE, POOL_SEED, PLOT_PREFETCH_COUNT

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)


def create_app() -> dash.Dash:
    app = dash.Dash(
        __name__,
        external_stylesheets=[dbc.themes.BOOTSTRAP, dbc.icons.FONT_AWESOME],
        suppress_callback_exceptions=True,
    )
    app.title = "DESI Spectra Zoo"
    app.index_string = get_app_theme()

    server = app.server

    @server.route("/spectrum-plots/<int:row_index>.png")
    def serve_spectrum_plot(row_index):
        path = get_plot_path(row_index)
        if path is None:
            abort(404)
        return send_file(str(path.resolve()), mimetype="image/png")

    # Stream the spectrum pool with the fixed seed
    logger.info("Streaming pool of %d spectra (seed=%d)…", POOL_SIZE, POOL_SEED)
    pool, metadata_map, _ = sample_pool_streaming(
        POOL_SIZE, seed=POOL_SEED, prefetch_plots=PLOT_PREFETCH_COUNT
    )
    register_metadata(metadata_map)

    # Load persisted annotation state or start fresh
    if not annotations.load_state():
        logger.info("No saved annotation state — initializing fresh")
        annotations.initialize(pool)

    app.layout = create_layout()
    register_callbacks(app)

    logger.info("DESI Spectra Zoo ready!")
    return app


app = create_app()
server = app.server

if __name__ == "__main__":
    app.run(debug=False, host="0.0.0.0", port=7860)
