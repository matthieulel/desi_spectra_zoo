"""DESI Spectra Zoo UI – dark space theme with annotation interface."""

import random
from dash import dcc, html
import dash_bootstrap_components as dbc

from src.spectrum_data import get_display_name, get_display_info, get_metadata_ranges
from src.config import ANNOTATION_CATEGORIES


def get_app_theme() -> str:
    """Return the full HTML template with embedded CSS."""
    return '''
<!DOCTYPE html>
<html>
    <head>
        {%metas%}
        <title>DESI Spectra Zoo</title>
        {%favicon%}
        {%css%}
        <link rel="preconnect" href="https://fonts.googleapis.com">
        <link href="https://fonts.googleapis.com/css2?family=Outfit:wght@300;400;500;600;700;800&family=Playfair+Display:wght@600;700;800&display=swap" rel="stylesheet">
        <style>
            * {
                box-sizing: border-box;
                -webkit-font-smoothing: antialiased;
                -moz-osx-font-smoothing: grayscale;
            }

            body {
                font-family: 'Outfit', sans-serif;
                background: radial-gradient(ellipse at 30% 20%, #0b1a2e 0%, #050510 50%, #020208 100%);
                color: #F5F5F7;
                min-height: 100vh;
                margin: 0;
                overflow-x: hidden;
            }

            .container-fluid {
                background-color: transparent !important;
                max-width: 1400px;
                padding-left: 12px;
                padding-right: 12px;
            }

            @keyframes twinkle {
                0%, 100% { opacity: 0.2; }
                50% { opacity: 1; }
            }

            @keyframes fadeIn {
                from { opacity: 0; }
                to { opacity: 1; }
            }

            @keyframes fadeSlideUp {
                from { opacity: 0; transform: translateY(12px); }
                to { opacity: 1; transform: translateY(0); }
            }

            /* Header gradient – warm amber/gold for Zoo */
            .app-title {
                font-family: 'Playfair Display', serif;
                font-size: 2.8rem;
                font-weight: 800;
                background: linear-gradient(135deg, #ffd54f, #ff9800, #ffd54f);
                -webkit-background-clip: text;
                -webkit-text-fill-color: transparent;
                line-height: 1.1;
                letter-spacing: -0.5px;
            }

            .app-tagline {
                font-family: 'Outfit', sans-serif;
                font-size: 0.7rem;
                font-weight: 600;
                color: rgba(255,255,255,0.35);
                letter-spacing: 4px;
                text-transform: uppercase;
            }

            /* Spectrum display card */
            .spectrum-display {
                position: relative;
                border-radius: 16px;
                overflow: hidden;
                background: #0a0a1e;
                border: 2px solid rgba(255,255,255,0.08);
                margin-bottom: 16px;
            }

            .spectrum-display-image {
                width: 100%;
                aspect-ratio: 18 / 6;
                object-fit: contain;
                display: block;
                background: #0a0a1e;
            }

            .spectrum-display-name {
                font-family: 'Outfit', sans-serif;
                font-size: 1.05rem;
                font-weight: 600;
                color: #fff;
                letter-spacing: -0.2px;
                text-align: center;
                padding: 10px 12px 2px;
            }

            .spectrum-display-subtitle {
                font-family: 'Outfit', sans-serif;
                font-size: 0.75rem;
                font-weight: 400;
                color: rgba(255,255,255,0.4);
                text-align: center;
                padding: 0 12px 14px;
            }

            /* Annotation buttons */
            .annotation-btn {
                font-family: 'Outfit', sans-serif;
                font-size: 0.9rem;
                font-weight: 600;
                border-radius: 12px;
                padding: 12px 20px;
                border: 2px solid;
                cursor: pointer;
                transition: all 0.25s cubic-bezier(0.4, 0, 0.2, 1);
                display: flex;
                align-items: center;
                justify-content: center;
                gap: 8px;
                min-width: 120px;
                flex: 1;
            }

            .annotation-btn:hover {
                transform: translateY(-2px);
                box-shadow: 0 6px 20px rgba(0,0,0,0.3);
            }

            .annotation-btn:active {
                transform: scale(0.96);
            }

            /* Skip button */
            .skip-btn {
                font-family: 'Outfit', sans-serif;
                font-size: 0.75rem;
                font-weight: 500;
                color: rgba(255,255,255,0.35);
                background: transparent;
                border: 1px solid rgba(255,255,255,0.1);
                border-radius: 8px;
                padding: 6px 16px;
                cursor: pointer;
                transition: all 0.2s;
            }

            .skip-btn:hover {
                color: rgba(255,255,255,0.6);
                border-color: rgba(255,255,255,0.2);
            }

            /* Stats panel */
            .stats-panel {
                background: rgba(255,255,255,0.03);
                border: 1px solid rgba(255,255,255,0.08);
                border-radius: 16px;
                padding: 20px;
                backdrop-filter: blur(20px);
            }

            .stat-value {
                font-family: 'Playfair Display', serif;
                font-size: 1.6rem;
                font-weight: 700;
                color: #fff;
            }

            .stat-label {
                font-family: 'Outfit', sans-serif;
                font-size: 0.65rem;
                font-weight: 600;
                color: rgba(255,255,255,0.35);
                letter-spacing: 2px;
                text-transform: uppercase;
            }

            /* Recent annotations list */
            .recent-panel {
                background: rgba(255,255,255,0.03);
                border: 1px solid rgba(255,255,255,0.08);
                border-radius: 16px;
                overflow: hidden;
                backdrop-filter: blur(20px);
            }

            .recent-header {
                font-family: 'Outfit', sans-serif;
                font-size: 0.7rem;
                font-weight: 600;
                color: rgba(255,255,255,0.35);
                letter-spacing: 3px;
                text-transform: uppercase;
                padding: 16px;
                cursor: pointer;
                display: flex;
                align-items: center;
                justify-content: space-between;
                transition: color 0.2s;
            }

            .recent-header:hover {
                color: rgba(255,255,255,0.6);
            }

            .recent-row {
                display: flex;
                align-items: center;
                padding: 8px 16px;
                border-bottom: 1px solid rgba(255,255,255,0.05);
            }

            .recent-thumb {
                width: 64px;
                height: 26px;
                border-radius: 4px;
                object-fit: cover;
                margin: 0 12px;
                border: 1px solid rgba(255,255,255,0.1);
            }

            .recent-name {
                font-family: 'Outfit', sans-serif;
                font-size: 0.85rem;
                font-weight: 600;
                color: #fff;
                flex: 1;
            }

            .recent-category {
                font-family: 'Outfit', sans-serif;
                font-size: 0.75rem;
                font-weight: 500;
                padding: 2px 10px;
                border-radius: 10px;
            }

            /* Scrollbar */
            ::-webkit-scrollbar { width: 6px; }
            ::-webkit-scrollbar-track { background: transparent; }
            ::-webkit-scrollbar-thumb { background: rgba(255,255,255,0.1); border-radius: 3px; }
            ::-webkit-scrollbar-thumb:hover { background: rgba(255,255,255,0.2); }

            /* Filter panel */
            .filter-panel {
                background: rgba(255,255,255,0.03);
                border: 1px solid rgba(255,255,255,0.08);
                border-radius: 16px;
                padding: 20px;
                backdrop-filter: blur(20px);
                margin-bottom: 16px;
            }

            .filter-header {
                font-family: 'Outfit', sans-serif;
                font-size: 0.7rem;
                font-weight: 600;
                color: rgba(255,255,255,0.35);
                letter-spacing: 3px;
                text-transform: uppercase;
                cursor: pointer;
                display: flex;
                align-items: center;
                justify-content: space-between;
                transition: color 0.2s;
            }

            .filter-header:hover {
                color: rgba(255,255,255,0.6);
            }

            .filter-label {
                font-family: 'Outfit', sans-serif;
                font-size: 0.75rem;
                font-weight: 500;
                color: rgba(255,255,255,0.5);
                margin-bottom: 4px;
            }

            .filter-count {
                font-family: 'Outfit', sans-serif;
                font-size: 0.8rem;
                font-weight: 600;
                color: #ffd54f;
                text-align: center;
                padding: 8px 0 0;
            }

            /* Dash RangeSlider overrides for dark theme */
            .filter-panel .rc-slider-track {
                background-color: rgba(255, 213, 79, 0.6) !important;
            }
            .filter-panel .rc-slider-handle {
                border-color: #ffd54f !important;
                background-color: #1a1a2e !important;
            }
            .filter-panel .rc-slider-rail {
                background-color: rgba(255,255,255,0.1) !important;
            }
            .filter-panel .rc-slider-dot {
                display: none !important;
            }
            .filter-panel .rc-slider-mark-text {
                color: rgba(255,255,255,0.7) !important;
                font-size: 0.65rem !important;
            }
            /* Slider tooltip text on dark theme */
            .filter-panel .rc-slider-tooltip-inner {
                background-color: #1a1a2e !important;
                color: #ffd54f !important;
                font-size: 0.7rem !important;
                font-weight: 600 !important;
                border: 1px solid rgba(255,213,79,0.4) !important;
                box-shadow: none !important;
            }
            .filter-panel .rc-slider-tooltip-arrow {
                border-top-color: #1a1a2e !important;
            }
            /* All text inputs in filter panel — dark theme */
            .filter-panel input[type="text"],
            .filter-panel input[type="number"],
            input.id-search-input {
                background-color: rgba(255,255,255,0.06) !important;
                border: 1px solid rgba(255,255,255,0.15) !important;
                color: #fff !important;
                font-family: 'Outfit', sans-serif !important;
                font-size: 0.75rem !important;
                border-radius: 8px !important;
                padding: 6px 10px !important;
            }
            .filter-panel input::placeholder,
            input.id-search-input::placeholder {
                color: rgba(255,255,255,0.3) !important;
            }
            .filter-panel input:focus,
            input.id-search-input:focus {
                border-color: rgba(255,213,79,0.5) !important;
                box-shadow: 0 0 0 2px rgba(255,213,79,0.15) !important;
                outline: none !important;
            }
        </style>
    </head>
    <body>
        {%app_entry%}
        <footer>
            {%config%}
            {%scripts%}
            {%renderer%}
        </footer>
        <script>
            document.addEventListener('keydown', function(e) {
                var cats = ''' + str([c["id"] for c in ANNOTATION_CATEGORIES]) + ''';
                var keys = {'1':0,'2':1,'3':2,'4':3,'5':4,'6':5,'7':6,'8':7,'9':8};
                if (e.key in keys && keys[e.key] < cats.length) {
                    var btn = document.getElementById('annotation-btn-' + cats[keys[e.key]]);
                    if (btn) btn.click();
                }
                if (e.key === 's' || e.key === 'S') {
                    var skip = document.getElementById('skip-btn');
                    if (skip) skip.click();
                }
            });
        </script>
    </body>
</html>
'''


def _create_star_field(n=60):
    """Generate CSS star-field background as inline-styled divs."""
    stars = []
    for i in range(n):
        x = random.random() * 100
        y = random.random() * 100
        size = random.random() * 2 + 0.5
        delay = round(random.random() * 4, 1)
        duration = round(random.random() * 3 + 2, 1)
        stars.append(html.Div(style={
            "position": "absolute",
            "left": f"{x:.1f}%",
            "top": f"{y:.1f}%",
            "width": f"{size:.1f}px",
            "height": f"{size:.1f}px",
            "borderRadius": "50%",
            "background": "#fff",
            "animation": f"twinkle {duration}s {delay}s infinite ease-in-out",
        }))
    return html.Div(
        stars,
        style={
            "position": "fixed", "top": "0", "left": "0", "right": "0", "bottom": "0",
            "pointerEvents": "none", "zIndex": "0",
        },
    )


def create_spectrum_display(row_index: int):
    """Build the spectrum display card (read-only, not clickable)."""
    name = get_display_name(row_index)
    info = get_display_info(row_index)
    z = info.get("Z", 0)
    zerr = info.get("ZERR", 0)
    subtitle = f"z = {z:.4f} ± {zerr:.4f}"
    if info.get("ZWARN"):
        subtitle += "  •  ⚠ ZWARN"

    return html.Div(
        [
            html.Img(
                src=f"/spectrum-plots/{row_index}.png",
                className="spectrum-display-image",
            ),
            html.Div(name, className="spectrum-display-name"),
            html.Div(subtitle, className="spectrum-display-subtitle"),
        ],
        className="spectrum-display",
    )


def create_annotation_buttons():
    """Build the annotation button row from config."""
    buttons = []
    for i, cat in enumerate(ANNOTATION_CATEGORIES):
        btn = html.Button(
            [
                html.I(className=f"fas {cat['icon']}"),
                html.Span(cat["label"]),
                html.Span(
                    f"[{i+1}]",
                    style={"fontSize": "0.65rem", "opacity": "0.4", "marginLeft": "4px"},
                ),
            ],
            id=f"annotation-btn-{cat['id']}",
            className="annotation-btn",
            n_clicks=0,
            style={
                "color": cat["color"],
                "borderColor": cat["color"],
                "background": f"rgba({_hex_to_rgb(cat['color'])}, 0.08)",
            },
        )
        buttons.append(btn)

    return html.Div(
        [
            html.Div(
                buttons,
                style={
                    "display": "flex",
                    "flexWrap": "wrap",
                    "gap": "10px",
                    "justifyContent": "center",
                },
            ),
            html.Div(
                html.Button(
                    [html.I(className="fas fa-forward", style={"marginRight": "6px"}), "Skip [S]"],
                    id="skip-btn",
                    className="skip-btn",
                    n_clicks=0,
                ),
                style={"textAlign": "center", "marginTop": "12px"},
            ),
        ],
    )


def create_stats_panel(stats: dict):
    """Build the annotation statistics panel."""
    total = stats.get("total", 0)
    pool_size = stats.get("pool_size", 0)
    by_cat = stats.get("by_category", {})

    cat_chips = []
    for cat in ANNOTATION_CATEGORIES:
        count = by_cat.get(cat["id"], 0)
        if count > 0:
            cat_chips.append(
                html.Span(
                    f"{cat['label']}: {count}",
                    style={
                        "fontSize": "0.7rem",
                        "fontWeight": "500",
                        "color": cat["color"],
                        "padding": "2px 8px",
                        "borderRadius": "8px",
                        "border": f"1px solid {cat['color']}40",
                        "background": f"rgba({_hex_to_rgb(cat['color'])}, 0.08)",
                    },
                )
            )

    return html.Div(
        [
            dbc.Row([
                dbc.Col(html.Div([
                    html.Div(str(total), className="stat-value"),
                    html.Div("ANNOTATED", className="stat-label"),
                ], style={"textAlign": "center"}), width=6),
                dbc.Col(html.Div([
                    html.Div(str(pool_size), className="stat-value"),
                    html.Div("POOL SIZE", className="stat-label"),
                ], style={"textAlign": "center"}), width=6),
            ], className="mb-3"),
            html.Div(
                cat_chips,
                style={
                    "display": "flex",
                    "flexWrap": "wrap",
                    "gap": "6px",
                    "justifyContent": "center",
                },
            ) if cat_chips else html.Div(),
        ],
        className="stats-panel",
    )


def create_recent_rows(recent: list[dict]):
    """Build recent annotation rows."""
    rows = []
    # Mapping from category id to config for color/label
    cat_map = {c["id"]: c for c in ANNOTATION_CATEGORIES}
    for entry in recent:
        idx = entry.get("spectrum_index", 0)
        name = entry.get("spectrum_name", f"#{idx}")
        cat_id = entry.get("category", "unknown")
        cat = cat_map.get(cat_id, {"label": cat_id, "color": "#888"})

        rows.append(
            html.Div(
                [
                    html.Img(src=f"/spectrum-plots/{idx}.png",
                             className="recent-thumb"),
                    html.Span(name, className="recent-name"),
                    html.Span(
                        cat["label"],
                        className="recent-category",
                        style={
                            "color": cat["color"],
                            "border": f"1px solid {cat['color']}40",
                            "background": f"rgba({_hex_to_rgb(cat['color'])}, 0.1)",
                        },
                    ),
                ],
                className="recent-row",
            )
        )
    return rows


def create_filter_panel():
    """Build the interactive filter panel with sliders and toggles."""
    ranges = get_metadata_ranges()
    z_range = ranges.get("Z", (0, 5))
    ebv_range = ranges.get("EBV", (0, 1))

    import math
    # Use floor/ceil so slider bounds always cover ALL data values
    z_min_val = math.floor(z_range[0] * 100) / 100   # e.g. -0.003 → -0.01
    z_max_val = math.ceil(z_range[1] * 100) / 100     # e.g. 6.437 → 6.44
    ebv_max_val = math.ceil(ebv_range[1] * 1000) / 1000  # e.g. 0.876 → 0.876

    return html.Div([
        # Store slider bounds so callbacks can compare against them
        dcc.Store(id="slider-bounds-data", data={
            "z_min": z_min_val, "z_max": z_max_val, "ebv_max": ebv_max_val,
        }),
        # Collapsible header
        html.Div(
            [
                html.Span([
                    html.I(className="fas fa-filter", style={"marginRight": "8px"}),
                    "FILTERS",
                ]),
                html.Div([
                    html.Span(id="filter-match-count", className="filter-count",
                              style={"marginRight": "12px", "padding": "0"}),
                    html.I(className="fas fa-chevron-down",
                           id="filter-arrow",
                           style={"transition": "transform 0.3s",
                                  "fontSize": "0.65rem"}),
                ], style={"display": "flex", "alignItems": "center"}),
            ],
            className="filter-header",
            id="filter-toggle",
            n_clicks=0,
        ),

        # Filter controls (collapsed by default)
        html.Div(
            [
                html.Div(style={"height": "12px"}),

                # Redshift range
                html.Div([
                    html.Div("Redshift range (z)", className="filter-label"),
                    html.Div(
                        "Select spectra within this redshift range",
                        style={
                            "fontSize": "0.65rem",
                            "color": "rgba(255,255,255,0.3)",
                            "marginBottom": "6px",
                        },
                    ),
                    dcc.RangeSlider(
                        id="filter-z-range",
                        min=z_min_val,
                        max=z_max_val,
                        step=0.01,
                        value=[z_min_val, z_max_val],
                        marks={
                            z_min_val: f"{z_min_val:.1f}",
                            z_max_val: f"{z_max_val:.1f}",
                        },
                        tooltip={"placement": "bottom", "always_visible": False},
                        allowCross=False,
                    ),
                ], style={"marginBottom": "16px"}),

                # EBV range
                html.Div([
                    html.Div("Max E(B-V) extinction", className="filter-label"),
                    dcc.Slider(
                        id="filter-ebv-max",
                        min=0,
                        max=ebv_max_val,
                        step=0.001,
                        value=ebv_max_val,
                        marks={
                            0: "0",
                            ebv_max_val: f"{ebv_max_val:.3f}",
                        },
                        tooltip={"placement": "bottom", "always_visible": False},
                    ),
                ], style={"marginBottom": "16px"}),

                # ZWARN toggle + Object ID search (same row)
                # ZWARN toggle + Object ID search (same row, visually separated)
                html.Div([
                    html.Div([
                        dbc.Switch(
                            id="filter-exclude-zwarn",
                            label="Exclude ZWARN flagged spectra",
                            value=False,
                            style={
                                "fontSize": "0.75rem",
                                "color": "rgba(255,255,255,0.5)",
                                "marginBottom": "0",
                            },
                        ),
                    ], style={"flex": "0 0 auto", "display": "flex",
                              "alignItems": "center"}),
                    html.Div(style={
                        "width": "1px",
                        "alignSelf": "stretch",
                        "background": "rgba(255,255,255,0.12)",
                        "margin": "0 16px",
                    }),
                    html.Div([
                        html.Div("Go to ID", className="filter-label",
                                 style={"marginBottom": "0", "marginRight": "8px",
                                        "whiteSpace": "nowrap"}),
                        dcc.Input(
                            id="filter-object-id",
                            type="text",
                            placeholder="Object ID...",
                            debounce=True,
                            className="id-search-input",
                            style={"width": "100%"},
                        ),
                        dbc.Button(
                            html.I(className="fas fa-search"),
                            id="go-to-id-btn",
                            color="warning",
                            size="sm",
                            n_clicks=0,
                            style={
                                "marginLeft": "6px",
                                "borderRadius": "8px",
                                "minWidth": "32px",
                                "padding": "4px 8px",
                            },
                        ),
                    ], style={"flex": "1 1 auto", "display": "flex",
                              "alignItems": "center"}),
                ], style={"display": "flex", "alignItems": "center",
                          "marginBottom": "12px"}),

                # Apply button
                html.Div(
                    dbc.Button(
                        [html.I(className="fas fa-check", style={"marginRight": "6px"}),
                         "Apply Filters"],
                        id="apply-filters-btn",
                        color="warning",
                        size="sm",
                        n_clicks=0,
                        style={
                            "fontFamily": "'Outfit', sans-serif",
                            "fontWeight": "600",
                            "fontSize": "0.75rem",
                            "letterSpacing": "1px",
                            "borderRadius": "8px",
                        },
                    ),
                    style={"textAlign": "center", "marginTop": "8px"},
                ),
            ],
            id="filter-body",
            style={"display": "none"},
        ),
    ], className="filter-panel")


def create_layout():
    """Assemble the complete app layout."""
    # Build IDs for annotation buttons for callback discovery
    annotation_stores = [
        dcc.Store(id=f"annotation-btn-{cat['id']}-store", data=0)
        for cat in ANNOTATION_CATEGORIES
    ]

    return dbc.Container(
        [
            _create_star_field(60),

            # Header
            html.Div(
                [
                    html.Div("DESI Spectra Zoo", className="app-title text-center"),
                    html.Div("EXPERT SPECTRUM ANNOTATION",
                             className="app-tagline text-center mt-1"),
                    html.Div(
                        "Select representative & interesting spectra to build a Gold dataset across all populations. Skip ordinary or featureless spectra — keep the exceptional ones.",
                        style={
                            "fontFamily": "'Outfit', sans-serif",
                            "fontSize": "0.75rem",
                            "fontWeight": "400",
                            "color": "rgba(255,213,79,0.55)",
                            "letterSpacing": "0.5px",
                            "marginTop": "8px",
                            "maxWidth": "600px",
                            "marginLeft": "auto",
                            "marginRight": "auto",
                        },
                    ),
                    html.Div(
                        "Classify each spectrum  •  Keys 1-5 to annotate  •  S to skip",
                        style={
                            "fontFamily": "'Outfit', sans-serif",
                            "fontSize": "0.65rem",
                            "fontWeight": "400",
                            "color": "rgba(255,255,255,0.2)",
                            "letterSpacing": "1px",
                            "marginTop": "8px",
                        },
                    ),
                ],
                className="text-center pt-4 pb-3",
                style={"position": "relative", "zIndex": "10"},
            ),

            # Main arena: spectrum display + annotation buttons
            dcc.Loading(
                html.Div(
                    html.Div(
                        [
                            dbc.Spinner(
                                color="warning",
                                spinner_style={"width": "3rem", "height": "3rem"},
                            ),
                            html.Div(
                                "Loading first spectrum...",
                                style={
                                    "marginTop": "16px",
                                    "fontFamily": "'Outfit', sans-serif",
                                    "fontSize": "0.85rem",
                                    "color": "rgba(255,255,255,0.4)",
                                },
                            ),
                        ],
                        style={
                            "display": "flex",
                            "flexDirection": "column",
                            "alignItems": "center",
                            "justifyContent": "center",
                            "padding": "60px 0",
                        },
                    ),
                    id="spectrum-container",
                    style={"position": "relative", "zIndex": "10"},
                ),
                type="circle",
                color="#FFD54F",
                style={"minHeight": "200px"},
            ),

            html.Div(id="annotation-buttons-container",
                     style={
                         "position": "relative", "zIndex": "10",
                         "marginTop": "4px", "marginBottom": "20px",
                     }),

            # Filter panel
            html.Div(
                id="filter-panel-container",
                children=create_filter_panel(),
                style={"position": "relative", "zIndex": "10"},
            ),

            # Stats panel
            html.Div(id="stats-container",
                     style={"position": "relative", "zIndex": "10"}),

            html.Div(style={"height": "16px"}),

            # Recent annotations
            html.Div(
                [
                    html.Div(
                        [
                            html.Span("RECENT ANNOTATIONS"),
                            html.I(className="fas fa-chevron-down",
                                   id="recent-arrow",
                                   style={"transition": "transform 0.3s",
                                          "fontSize": "0.65rem"}),
                        ],
                        className="recent-header",
                        id="recent-toggle",
                        n_clicks=0,
                    ),
                    html.Div(id="recent-body", style={"display": "none"}),
                ],
                className="recent-panel mb-4",
                style={"position": "relative", "zIndex": "10"},
            ),

            # Stores
            dcc.Store(id="current-spectrum", data=None),
            dcc.Store(id="annotation-count", data=0),
            dcc.Store(id="session-id", data=""),
            dcc.Store(id="stats-data", data={}),
            dcc.Store(id="active-filters", data={}),
        ],
        fluid=True,
        className="py-0",
    )


def _hex_to_rgb(hex_color: str) -> str:
    """Convert #RRGGBB to 'R, G, B' string for rgba()."""
    h = hex_color.lstrip("#")
    return f"{int(h[0:2], 16)}, {int(h[2:4], 16)}, {int(h[4:6], 16)}"
