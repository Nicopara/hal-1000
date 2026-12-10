import re

import pytest

from hal.theme import (
    overlay_style,
    DEFAULT_THEME,
    RAIN_MODE,
    THEMES,
    TOKEN_KEYS,
    build_stylesheet,
    rain_mode,
    scale_stylesheet,
    theme_names,
    tokens_for,
)


def test_every_theme_defines_every_token():
    for name in theme_names():
        tokens = tokens_for(name)
        missing = [key for key in TOKEN_KEYS if key not in tokens]
        assert not missing, f"{name} missing {missing}"


def test_stylesheet_renders_all_themes_without_placeholders():
    for name in theme_names():
        qss = build_stylesheet(name)
        for key in TOKEN_KEYS:
            assert "{" + key + "}" not in qss, f"{name} left the {key} placeholder unrendered"
        assert tokens_for(name)["accent"] in qss


def test_themes_are_visually_distinct():
    assert build_stylesheet("aero") != build_stylesheet("matrix")
    assert tokens_for("aero")["accent"] != tokens_for("matrix")["accent"]


def test_unknown_theme_falls_back_to_default():
    assert tokens_for("nonsense") == tokens_for(DEFAULT_THEME)
    assert rain_mode("nonsense") == rain_mode(DEFAULT_THEME)


def test_overlay_modes_per_theme():
    # Aero now draws soap bubbles in the background; Matrix keeps glyph rain; Hybrid is console-only.
    assert rain_mode("aero") == "background"
    assert rain_mode("matrix") == "background"
    assert rain_mode("hybrid") == "console"
    assert set(RAIN_MODE) == set(THEMES)
    assert overlay_style("aero") == "bubbles"
    assert overlay_style("matrix") == "glyphs"
    assert overlay_style("hybrid") == "glyphs"
    # an unknown name is not a theme: it resolves to the default (Ad Astra), overlay and all
    assert overlay_style("nonsense") == overlay_style(DEFAULT_THEME)


def test_hybrid_keeps_aero_chrome_but_green_rain():
    aero, hybrid = tokens_for("aero"), tokens_for("hybrid")
    assert hybrid["bg"] == aero["bg"]
    assert hybrid["rain_glyph"] != aero["rain_glyph"]


def test_stylesheet_scales_every_pixel_value():
    import re

    base = build_stylesheet("aero")
    scaled = build_stylesheet("aero", 1.5)
    px = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)px")
    base_values = [float(value) for value in px.findall(base)]
    scaled_values = [float(value) for value in px.findall(scaled)]
    assert base_values and len(base_values) == len(scaled_values)
    for before, after in zip(base_values, scaled_values):
        assert after == pytest.approx(before * 1.5, rel=0.02)


def test_scale_of_one_is_the_identity():
    assert build_stylesheet("matrix", 1.0) == build_stylesheet("matrix")


def test_scale_stylesheet_is_tolerant_of_junk_scales():
    qss = "QLabel { padding: 4px 8px; }"
    assert scale_stylesheet(qss, "nonsense") == qss
    assert scale_stylesheet(qss, 0.75) == "QLabel { padding: 3px 6px; }"
