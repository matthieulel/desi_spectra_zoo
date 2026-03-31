"""Dash callbacks for DESI Spectra Zoo."""

import uuid
import logging

import dash
from dash import Input, Output, State, ctx, html
from dash.exceptions import PreventUpdate

from src import annotations
from src.hf_logging import log_annotation_event
from src.spectrum_data import ensure_plot, get_filtered_pool, find_by_object_id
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


def _parse_filters(z_range, ebv_max, exclude_zwarn):
    """Build a filters dict from UI control values."""
    filters = {}
    if z_range and len(z_range) == 2:
        filters["z_min"] = z_range[0]
        filters["z_max"] = z_range[1]
    if ebv_max is not None:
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
        idx = annotations.select_next_spectrum()
        ensure_plot(idx)
        stats = annotations.get_stats()
        recent = annotations.get_recent()
        pool_count = len(get_filtered_pool({}))
        return (
            create_spectrum_display(idx),
            create_annotation_buttons(),
            idx,
            create_stats_panel(stats),
            session_id,
            stats,
            create_recent_rows(recent),
            f"{pool_count} spectra",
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
            "category": category,
        })

        # Next spectrum (with filters)
        next_idx = annotations.select_next_spectrum(filters=active_filters)
        ensure_plot(next_idx)
        stats = annotations.get_stats()
        recent = annotations.get_recent()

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
        ],
        prevent_initial_call=True,
    )
    def handle_skip(n_clicks, current_idx, active_filters):
        if not n_clicks:
            raise PreventUpdate
        next_idx = annotations.select_next_spectrum(filters=active_filters or {})
        ensure_plot(next_idx)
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
        ],
        prevent_initial_call=True,
    )
    def apply_filters(n_clicks, z_range, ebv_max, exclude_zwarn):
        if not n_clicks:
            raise PreventUpdate

        filters = _parse_filters(z_range, ebv_max, exclude_zwarn)
        matched = get_filtered_pool(filters)
        count = len(matched)

        if count == 0:
            return (
                filters,
                "0 spectra — try relaxing filters",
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

        next_idx = annotations.select_next_spectrum(filters=filters)
        ensure_plot(next_idx)
        return (
            filters,
            f"{count} spectra",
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
