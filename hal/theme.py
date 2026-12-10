"""Palette tokens and the single QSS template for the three themes (no Qt import).

Aero is glossy sky-blue glass, Matrix is terminal green on black, Hybrid keeps aero chrome but
confines the rain to the console. One template renders all three so a new widget inherits every
theme instead of drifting per stylesheet.
"""

from __future__ import annotations

import re

DEFAULT_THEME = "adastra"

# What people call the star field: the key is `adastra`, but "galaxy" is what it looks like.
ALIASES = {"galaxy": "adastra", "stars": "adastra", "ad_astra": "adastra"}


def resolve(name: str) -> str:
    """Map an alias onto a real theme key; unknown names fall back to the default."""
    key = (name or "").strip().lower().replace(" ", "_")
    key = ALIASES.get(key, key)
    return key if key in THEMES else DEFAULT_THEME

TOKEN_KEYS = (
    "bg",
    "bg_alt",
    "panel",
    "panel_alt",
    "border",
    "text",
    "text_dim",
    "accent",
    "accent_soft",
    "ok",
    "warn",
    "err",
    "console_bg",
    "console_fg",
    "rain_glyph",
    "title",
    "status_bg",
    "status_fg",
)

THEMES: dict[str, dict[str, str]] = {
    "aero": {
        "bg": "#08131f",
        "bg_alt": "#0b1a2a",
        "panel": "rgba(18, 44, 68, 232)",
        "panel_alt": "rgba(12, 32, 52, 232)",
        "border": "#1f4d6b",
        "text": "#e8f6ff",
        "text_dim": "#8fb6cd",
        "accent": "#38bdf8",
        "accent_soft": "#7dd3fc",
        "ok": "#4ade80",
        "warn": "#fbbf24",
        "err": "#f87171",
        "console_bg": "rgba(6, 20, 34, 236)",
        "console_fg": "#cdeaff",
        "rain_glyph": "#7dd3fc",
        "title": "#f8fbff",
        "status_bg": "#123a55",
        "status_fg": "#7dd3fc",
    },
    "matrix": {
        "bg": "#020502",
        "bg_alt": "#040a05",
        "panel": "rgba(3, 16, 6, 236)",
        "panel_alt": "rgba(2, 10, 4, 236)",
        "border": "#0f3d1d",
        "text": "#c8ffd4",
        "text_dim": "#5f9b6d",
        "accent": "#22c55e",
        "accent_soft": "#4ade80",
        "ok": "#4ade80",
        "warn": "#eab308",
        "err": "#ef4444",
        "console_bg": "rgba(1, 8, 3, 240)",
        "console_fg": "#7dffa1",
        "rain_glyph": "#22c55e",
        "title": "#d8ffe2",
        "status_bg": "#0b2e16",
        "status_fg": "#7dffa1",
    },
    "adastra": {
        "bg": "#04060f",
        "bg_alt": "#070b1a",
        "panel": "rgba(12, 18, 38, 236)",
        "panel_alt": "rgba(8, 12, 28, 236)",
        "border": "#1e2b52",
        "text": "#e8eeff",
        "text_dim": "#8fa0c8",
        "accent": "#ffd479",
        "accent_soft": "#9fc3ff",
        "ok": "#7ef2c2",
        "warn": "#ffcf6b",
        "err": "#ff7d9c",
        "console_bg": "rgba(3, 6, 16, 240)",
        "console_fg": "#cfe0ff",
        "rain_glyph": "#ffd479",
        "title": "#fff6df",
        "status_bg": "#141c38",
        "status_fg": "#ffd479",
    },
    "hybrid": {
        "bg": "#08131f",
        "bg_alt": "#0b1a2a",
        "panel": "rgba(18, 44, 68, 232)",
        "panel_alt": "rgba(12, 32, 52, 232)",
        "border": "#1f4d6b",
        "text": "#e8f6ff",
        "text_dim": "#8fb6cd",
        "accent": "#38bdf8",
        "accent_soft": "#4ade80",
        "ok": "#4ade80",
        "warn": "#fbbf24",
        "err": "#f87171",
        "console_bg": "rgba(3, 20, 12, 232)",
        "console_fg": "#9dffbe",
        "rain_glyph": "#34d399",
        "title": "#f8fbff",
        "status_bg": "#123a55",
        "status_fg": "#7dd3fc",
    },
}

# Where the idle overlay draws: over the window, inside the console, or nowhere.
RAIN_MODE = {"aero": "background", "matrix": "background", "hybrid": "console", "adastra": "background"}
# And what it draws: soap bubbles read as Aero, glyph rain reads as Matrix.
OVERLAY_STYLE = {"aero": "bubbles", "matrix": "glyphs", "hybrid": "glyphs", "adastra": "sparkles"}

_TEMPLATE = """
QWidget {{
    background: {bg};
    color: {text};
    font-family: "Segoe UI", "Inter", sans-serif;
}}
QFrame#Card {{
    background: {panel};
    border: 1px solid {border};
    border-radius: 9px;
}}
QLabel#AppTitle {{
    color: {title};
    font-size: 15px;
    font-weight: 800;
    letter-spacing: 1px;
}}
QLabel#StatusPill {{
    background: {status_bg};
    color: {status_fg};
    padding: 3px 10px;
    border-radius: 10px;
    font-weight: 700;
}}
QLabel#SectionLabel {{
    color: {text_dim};
    font-weight: 700;
    font-size: 11px;
}}
QTabWidget::pane {{
    border: 1px solid {border};
    border-radius: 8px;
    background: {bg_alt};
}}
QTabBar::tab {{
    background: {panel_alt};
    color: {text_dim};
    padding: 6px 12px;
    border: 1px solid {border};
    border-bottom: none;
    border-top-left-radius: 7px;
    border-top-right-radius: 7px;
}}
QTabBar::tab:selected {{
    background: {panel};
    color: {accent};
}}
QPushButton {{
    background: {panel_alt};
    color: {text};
    border: 1px solid {border};
    border-radius: 6px;
    padding: 5px 12px;
}}
QPushButton:hover {{
    border-color: {accent};
    color: {accent_soft};
}}
QPushButton:disabled {{
    color: {text_dim};
    border-color: {border};
}}
QPushButton#PrimaryBtn {{
    background: {accent};
    color: {bg};
    font-weight: 700;
}}
QPushButton#DangerBtn {{
    background: transparent;
    border-color: {err};
    color: {err};
}}
QLineEdit, QPlainTextEdit, QComboBox, QSpinBox {{
    background: {console_bg};
    color: {text};
    border: 1px solid {border};
    border-radius: 6px;
    selection-background-color: {accent};
}}
QPlainTextEdit#Console {{
    color: {console_fg};
    background: {console_bg};
    font-family: Consolas, "Cascadia Mono", monospace;
}}
QPlainTextEdit#AnswerPane {{
    color: {accent_soft};
    background: {console_bg};
    font-family: Consolas, "Cascadia Mono", monospace;
}}
QListWidget {{
    background: {panel_alt};
    border: 1px solid {border};
    border-radius: 6px;
}}
QListWidget::item:selected {{
    background: {status_bg};
    color: {accent_soft};
}}
QCheckBox, QLabel {{
    color: {text};
}}
QSplitter::handle {{
    background: {border};
}}
QScrollBar:vertical {{
    background: {bg_alt};
    width: 10px;
}}
QScrollBar::handle:vertical {{
    background: {border};
    border-radius: 5px;
}}
"""


def tokens_for(name: str) -> dict[str, str]:
    return dict(THEMES[resolve(name)])


def theme_names() -> list[str]:
    return list(THEMES)


def rain_mode(name: str) -> str:
    return RAIN_MODE.get(resolve(name), "none")


def overlay_style(name: str) -> str:
    """What the idle overlay should paint for this theme."""
    return OVERLAY_STYLE.get(resolve(name), "glyphs")


_PX = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)px")


def scale_stylesheet(qss: str, scale: float = 1.0) -> str:
    """Scale every `Npx` in the template so UI zoom reaches padding and radii, not just fonts."""
    try:
        factor = float(scale)
    except (TypeError, ValueError):
        factor = 1.0
    if abs(factor - 1.0) < 0.001:
        return qss

    def repl(match: "re.Match[str]") -> str:
        value = float(match.group(1)) * factor
        rounded = round(value, 1)
        return f"{int(rounded) if rounded == int(rounded) else rounded}px"

    return _PX.sub(repl, qss)


def build_stylesheet(name: str, scale: float = 1.0) -> str:
    tokens = tokens_for(name)
    missing = [key for key in TOKEN_KEYS if key not in tokens]
    if missing:
        raise KeyError(f"theme '{name}' is missing tokens: {missing}")
    return scale_stylesheet(_TEMPLATE.format(**tokens), scale)
