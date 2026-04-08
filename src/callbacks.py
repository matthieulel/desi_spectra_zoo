"""Dash callbacks for DESI Spectra Zoo."""

import random
import threading
import uuid
import logging

import dash
from dash import Input, Output, State, ctx, html
from dash.exceptions import PreventUpdate

from src import annotations
from src.hf_logging import log_annotation_event
from src.spectrum_data import (
    ensure_plot, get_display_name, get_filtered_pool, find_by_object_id,
    is_plot_cached, fetch_spectra_for_indices, cancel_fetch,
    is_full_metadata_ready, get_full_metadata_count,
)
from src.components import (
    create_spectrum_display,
    create_annotation_buttons,
    create_stats_panel,
    create_recent_rows,
)
from src.config import ANNOTATION_CATEGORIES

logger = logging.getLogger(__name__)

# Build the list of annotation button IDs for callback inputs
_ANNOTATION_BTN_IDS = [f"annotation-btn-{cat['id']}" for cat in ANNOTATION_CATEGORIES]
_CAT_BY_BTN_ID = {f"annotation-btn-{cat['id']}": cat["id"] for cat in ANNOTATION_CATEGORIES}


def _parse_filters(z_range, ebv_max, exclude_zwarn, slider_bounds=None):
    """Build a filters dict from UI control values.

    Filters are only applied when the user has actually moved a slider
    away from its default (extreme) position.  *slider_bounds* comes
    from the dcc.Store set at layout creation so we compare against the
    actual slider min/max, not the (possibly wider) live metadata range.
    """
    filters = {}
    bounds = slider_bounds or {}

    if z_range and len(z_range) == 2:
        sb_z_min = bounds.get("z_min", z_range[0])
        sb_z_max = bounds.get("z_max", z_range[1])
        if z_range[0] > sb_z_min:
            filters["z_min"] = z_range[0]
        if z_range[1] < sb_z_max:
            filters["z_max"] = z_range[1]

    if ebv_max is not None:
        sb_ebv_max = bounds.get("ebv_max", ebv_max)
        if ebv_max < sb_ebv_max:
            filters["ebv_max"] = ebv_max

    if exclude_zwarn:
        filters["exclude_zwarn"] = True
    return filters


def register_callbacks(app):
    """Register all Dash callbacks."""

    # ---------- Initial load ----------
    @app.callback(
        [
            Output("spectrum-container", "children"),
            Output("annotation-buttons-container", "children"),
            Output("current-spectrum", "data"),
            Output("stats-container", "children"),
            Output("session-id", "data"),
            Output("stats-data", "data"),
            Output("recent-body", "children"),
            Output("filter-match-count", "children"),
        ],
        Input("spectrum-container", "id"),
    )
    def initial_load(_):
        session_id = uuid.uuid4().hex
        idx = annotations.select_next_spectrum(session_id=session_id)
        ensure_plot(idx)
        stats = annotations.get_stats()
        recent = annotations.get_recent()
        pool_count = len(get_filtered_pool({}))
        total = get_full_metadata_count()
        if is_full_metadata_ready() and total:
            count_label = f"{pool_count} / {total} spectra"
        else:
            count_label = f"{pool_count} spectra"
        return (
            create_spectrum_display(idx),
            create_annotation_buttons(),
            idx,
            create_stats_panel(stats),
            session_id,
            stats,
            create_recent_rows(recent),
            count_label,
        )

    # ---------- Annotation click ----------
    @app.callback(
        [
            Output("spectrum-container", "children", allow_duplicate=True),
            Output("current-spectrum", "data", allow_duplicate=True),
            Output("annotation-count", "data", allow_duplicate=True),
            Output("stats-container", "children", allow_duplicate=True),
            Output("stats-data", "data", allow_duplicate=True),
            Output("recent-body", "children", allow_duplicate=True),
        ],
        [Input(btn_id, "n_clicks") for btn_id in _ANNOTATION_BTN_IDS],
        [
            State("current-spectrum", "data"),
            State("annotation-count", "data"),
            State("session-id", "data"),
            State("active-filters", "data"),
        ],
        prevent_initial_call=True,
    )
    def handle_annotation(*args):
        if not ctx.triggered_id:
            raise PreventUpdate

        # The last 4 args are States
        n_cats = len(_ANNOTATION_BTN_IDS)
        clicks = args[:n_cats]
        current_idx = args[n_cats]
        ann_count = args[n_cats + 1]
        session_id = args[n_cats + 2]
        active_filters = args[n_cats + 3] or {}

        if all(c in [0, None] for c in clicks):
            raise PreventUpdate
        if current_idx is None:
            raise PreventUpdate
        if ann_count is None:
            ann_count = 0

        category = _CAT_BY_BTN_ID.get(ctx.triggered_id)
        if category is None:
            raise PreventUpdate

        # Record annotation
        annotations.record_annotation(
            spectrum_index=current_idx,
            category=category,
            session_id=session_id,
        )

        log_annotation_event({
            "log_type": "annotation",
            "session_id": session_id,
            "spectrum_index": current_idx,
            "spectrum_name": get_display_name(current_idx),
            "category": category,
        })

        # Next spectrum (with filters)
        next_idx = annotations.select_next_spectrum(filters=active_filters, session_id=session_id)
        ensure_plot(next_idx)
        stats = annotations.get_stats()
        recent = annotations.get_recent()

        if not is_plot_cached(next_idx):
            # Spectrum data not yet downloaded — trigger background fetch
            threading.Thread(
                target=fetch_spectra_for_indices,
                args=([next_idx],),
                daemon=True,
            ).start()
            return (
                html.Div(
                    "Fetching next spectrum... Click Skip to retry.",
                    style={
                        "textAlign": "center",
                        "padding": "40px",
                        "color": "rgba(255,213,79,0.6)",
                        "fontFamily": "'Outfit', sans-serif",
                    },
                ),
                next_idx,
                ann_count + 1,
                create_stats_panel(stats),
                stats,
                create_recent_rows(recent),
            )

        return (
            create_spectrum_display(next_idx),
            next_idx,
            ann_count + 1,
            create_stats_panel(stats),
            stats,
            create_recent_rows(recent),
        )

    # ---------- Skip button ----------
    @app.callback(
        [
            Output("spectrum-container", "children", allow_duplicate=True),
            Output("current-spectrum", "data", allow_duplicate=True),
        ],
        Input("skip-btn", "n_clicks"),
        [
            State("current-spectrum", "data"),
            State("active-filters", "data"),
            State("session-id", "data"),
        ],
        prevent_initial_call=True,
    )
    def handle_skip(n_clicks, current_idx, active_filters, session_id):
        if not n_clicks:
            raise PreventUpdate
        next_idx = annotations.select_next_spectrum(filters=active_filters or {}, session_id=session_id or "")
        ensure_plot(next_idx)
        if not is_plot_cached(next_idx):
            threading.Thread(
                target=fetch_spectra_for_indices,
                args=([next_idx],),
                daemon=True,
            ).start()
            return (
                html.Div(
                    "Fetching next spectrum... Click Skip to retry.",
                    style={
                        "textAlign": "center",
                        "padding": "40px",
                        "color": "rgba(255,213,79,0.6)",
                        "fontFamily": "'Outfit', sans-serif",
                    },
                ),
                next_idx,
            )
        return create_spectrum_display(next_idx), next_idx

    # ---------- Apply filters ----------
    @app.callback(
        [
            Output("active-filters", "data"),
            Output("filter-match-count", "children", allow_duplicate=True),
            Output("spectrum-container", "children", allow_duplicate=True),
            Output("current-spectrum", "data", allow_duplicate=True),
        ],
        Input("apply-filters-btn", "n_clicks"),
        [
            State("filter-z-range", "value"),
            State("filter-ebv-max", "value"),
            State("filter-exclude-zwarn", "value"),
            State("slider-bounds-data", "data"),
        ],
        prevent_initial_call=True,
    )
    def apply_filters(n_clicks, z_range, ebv_max, exclude_zwarn, slider_bounds):
        if not n_clicks:
            raise PreventUpdate

        filters = _parse_filters(z_range, ebv_max, exclude_zwarn, slider_bounds)
        matched = get_filtered_pool(filters)
        count = len(matched)

        full_ready = is_full_metadata_ready()
        total = get_full_metadata_count()
        if full_ready and total:
            source_label = f" / {total}"
        else:
            source_label = ""

        if count == 0:
            return (
                filters,
                f"0{source_label} spectra — try relaxing filters",
                html.Div(
                    "No spectra match these filters. Try adjusting the ranges.",
                    style={
                        "textAlign": "center",
                        "padding": "40px",
                        "color": "rgba(255,255,255,0.4)",
                        "fontFamily": "'Outfit', sans-serif",
                    },
                ),
                dash.no_update,
            )

        # Pick a random sample of up to 500 to fetch spectra for
        MAX_FETCH = 500
        to_fetch = random.sample(matched, min(MAX_FETCH, len(matched)))

        # Start background download for spectra not yet cached
        cancel_fetch()  # cancel any in-progress fetch
        threading.Thread(
            target=fetch_spectra_for_indices,
            args=(to_fetch,),
            daemon=True,
        ).start()

        # Show a spectrum that's already cached, or the first one to fetch
        next_idx = annotations.select_next_spectrum(filters=filters, session_id="")
        ensure_plot(next_idx)

        count_label = f"{count}{source_label} spectra"
        if not is_plot_cached(next_idx):
            return (
                filters,
                count_label + " (fetching...)",
                html.Div(
                    f"Fetching spectrum data... ({count} match). "
                    "Try again in a few seconds.",
                    style={
                        "textAlign": "center",
                        "padding": "40px",
                        "color": "rgba(255,213,79,0.6)",
                        "fontFamily": "'Outfit', sans-serif",
                    },
                ),
                dash.no_update,
            )

        return (
            filters,
            count_label,
            create_spectrum_display(next_idx),
            next_idx,
        )

    # ---------- Go to Object ID ----------
    @app.callback(
        [
            Output("spectrum-container", "children", allow_duplicate=True),
            Output("current-spectrum", "data", allow_duplicate=True),
        ],
        Input("go-to-id-btn", "n_clicks"),
        State("filter-object-id", "value"),
        prevent_initial_call=True,
    )
    def go_to_object_id(n_clicks, object_id_value):
        if not n_clicks or not object_id_value:
            raise PreventUpdate
        idx = find_by_object_id(object_id_value)
        if idx is None:
            raise PreventUpdate
        # If not cached, fetch on-demand in background then show loading msg
        if not is_plot_cached(idx):
            threading.Thread(
                target=fetch_spectra_for_indices,
                args=([idx],),
                daemon=True,
            ).start()
            return (
                html.Div(
                    f"Fetching spectrum {object_id_value}... Click Skip or retry in a few seconds.",
                    style={
                        "textAlign": "center",
                        "padding": "40px",
                        "color": "rgba(255,213,79,0.6)",
                        "fontFamily": "'Outfit', sans-serif",
                    },
                ),
                idx,
            )
        ensure_plot(idx)
        return create_spectrum_display(idx), idx

    # ---------- Filter panel toggle ----------
    @app.callback(
        [Output("filter-body", "style"), Output("filter-arrow", "style")],
        Input("filter-toggle", "n_clicks"),
        State("filter-body", "style"),
        prevent_initial_call=True,
    )
    def toggle_filter_panel(n_clicks, current_style):
        if current_style and current_style.get("display") == "none":
            return (
                {"display": "block", "animation": "fadeSlideUp 0.3s ease"},
                {"transition": "transform 0.3s", "fontSize": "0.65rem",
                 "transform": "rotate(180deg)"},
            )
        return (
            {"display": "none"},
            {"transition": "transform 0.3s", "fontSize": "0.65rem",
             "transform": "rotate(0deg)"},
        )

    # ---------- Recent toggle ----------
    @app.callback(
        [Output("recent-body", "style"), Output("recent-arrow", "style")],
        Input("recent-toggle", "n_clicks"),
        State("recent-body", "style"),
        prevent_initial_call=True,
    )
    def toggle_recent(n_clicks, current_style):
        if current_style and current_style.get("display") == "none":
            return (
                {"display": "block", "animation": "fadeSlideUp 0.3s ease"},
                {"transition": "transform 0.3s", "fontSize": "0.65rem",
                 "transform": "rotate(180deg)"},
            )
        return (
            {"display": "none"},
            {"transition": "transform 0.3s", "fontSize": "0.65rem",
             "transform": "rotate(0deg)"},
        )
