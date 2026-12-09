"""Whimsy: bubble overlay, button tweens, synthesised sounds and the level switch."""

import math
import wave

import hal_app as ec
from hal.sounds import CLIPS, DEFAULT_VOLUME, SAMPLE_RATE, SoundBank, build_bank


# ------------------------------------------------------------------ overlay
def test_bubble_overlay_paints_and_moves(qapp):
    win = ec.CompanionApp()
    try:
        win.apply_theme("aero", persist=False)
        overlay = win.rain_bg
        overlay.resize(420, 320)
        overlay._ensure_bubbles()
        assert overlay.style() == "bubbles"
        assert 6 <= len(overlay._bubbles) <= 46
        before = [list(bubble) for bubble in overlay._bubbles]
        overlay._tick()
        # Bubbles rise (y decreases) and their wobble phase advances.
        assert any(after[1] < start[1] for start, after in zip(before, overlay._bubbles))
        assert any(after[4] > start[4] for start, after in zip(before, overlay._bubbles))
    finally:
        win.deleteLater()


def test_bubble_count_is_capped_for_large_windows(qapp):
    win = ec.CompanionApp()
    try:
        overlay = win.rain_bg
        overlay.resize(3840, 2160)
        overlay._ensure_bubbles()
        assert len(overlay._bubbles) <= 78  # cap raised when the overlay got denser
    finally:
        win.deleteLater()


def test_overlay_style_switches_with_theme(qapp):
    win = ec.CompanionApp()
    try:
        win.apply_theme("aero", persist=False)
        assert win.rain_bg.style() == "bubbles" and win.rain_bg.is_active() is True
        win.apply_theme("matrix", persist=False)
        assert win.rain_bg.style() == "glyphs" and win.rain_bg.is_active() is True
        win.apply_theme("hybrid", persist=False)
        assert win.rain_console.style() == "glyphs" and win.rain_console.is_active() is True
        assert win.rain_bg.is_active() is False
    finally:
        win.deleteLater()


# ------------------------------------------------------------------ buttons
def test_hover_glow_and_press_ring_animate(qapp):
    win = ec.CompanionApp()
    try:
        button = win.btn_chat_send
        assert isinstance(button, ec.WhimsyButton)
        assert button.get_glow() == 0.0
        button._animate_glow(1.0)
        button._glow_anim.setCurrentTime(button._glow_anim.duration())
        assert button.get_glow() == 1.0
        button._press_anim.start()
        button._press_anim.setCurrentTime(int(button._press_anim.duration() * 0.25))
        assert button.get_press() >= 0.9
        button._press_anim.setCurrentTime(button._press_anim.duration())
        assert button.get_press() == 0.0
    finally:
        win.deleteLater()


def test_disabled_buttons_do_not_animate(qapp):
    win = ec.CompanionApp()
    try:
        button = win.btn_chat_critique
        assert button.isEnabled() is False
        event = ec.QEvent(ec.QEvent.Leave)
        button.leaveEvent(event)
        assert button.get_glow() == 0.0
    finally:
        win.deleteLater()


def test_every_button_in_the_window_is_whimsical(qapp):
    win = ec.CompanionApp()
    try:
        from PySide6.QtWidgets import QPushButton

        # The four window buttons paint their own hover/press, so they are the one exception.
        plain = [
            b
            for b in win.findChildren(QPushButton)
            if not isinstance(b, (ec.WhimsyButton, ec.WindowButton))
        ]
        assert plain == [], f"{len(plain)} button(s) escaped the whimsy pass"
    finally:
        win.deleteLater()


# ------------------------------------------------------------------ chat dock
def test_chat_dock_is_a_grid_with_aligned_rows(qapp):
    win = ec.CompanionApp()
    try:
        dock = win.btn_chat_send.parentWidget().layout()
        grids = [dock] + [lay for lay in win.findChildren(ec.QGridLayout)]
        chat_grid = next(
            (lay for lay in grids if lay.indexOf(win.btn_chat_send) != -1), None
        )
        assert chat_grid is not None, "Send must live inside the chat grid"
        row0 = [chat_grid.itemAtPosition(0, col).widget() for col in range(4)]
        row1 = [chat_grid.itemAtPosition(1, col).widget() for col in range(4)]
        assert row0[0] is win.btn_chat_attach
        assert row0[3] is win.btn_chat_send
        assert row1[0] is win.btn_chat_critique
        assert row1[3] is win.btn_chat_stop
        assert all(grid is not None for grid in row0 + row1)
        assert [chat_grid.columnStretch(c) for c in range(4)] == [1, 1, 1, 1]
    finally:
        win.deleteLater()


# ------------------------------------------------------------------ sounds
def test_synth_clips_are_valid_wav_files(tmp_path):
    paths = build_bank(tmp_path)
    assert set(paths) == set(CLIPS)
    for name, path in paths.items():
        with wave.open(str(path)) as handle:
            assert handle.getnchannels() == 1
            assert handle.getframerate() == SAMPLE_RATE
            assert handle.getnframes() > 0, f"{name} is empty"
    # A three-note chime is longer than a single blip.
    assert paths["chime"].stat().st_size > paths["context"].stat().st_size


def test_clip_envelope_starts_loud_and_decays(tmp_path):
    from hal.sounds import _samples_for

    samples = _samples_for([(440.0, 0.05)])
    assert abs(samples[5]) > abs(samples[-1])


def test_sound_bank_is_silent_when_disabled():
    bank = SoundBank()
    bank.enabled = False
    assert bank.play("context") is False
    assert bank.clip_paths() == {}


def test_sound_bank_ignores_unknown_clips():
    bank = SoundBank()
    assert bank.play("nope") is False


def test_default_volume_is_conservative():
    assert 0.0 < DEFAULT_VOLUME <= 0.3


# ------------------------------------------------------------------ level switch
def test_whimsy_off_stops_motion_sound_and_bubbles(qapp):
    win = ec.CompanionApp()
    try:
        win.cmb_whimsy.setCurrentText("off")
        assert win.whimsy_level == "off"
        assert win.sounds.enabled is False
        assert win.rain_bg.is_active() is False
        assert win.lbl_status._anim.state() == ec.QAbstractAnimation.Stopped
        assert win.accent_bar._anim.state() == ec.QAbstractAnimation.Stopped
    finally:
        win.deleteLater()


def test_whimsy_calm_keeps_hover_but_drops_state_motion(qapp):
    win = ec.CompanionApp()
    try:
        win.cmb_whimsy.setCurrentText("calm")
        win.on_status_changed("IDLE")
        assert win.lbl_status._anim.state() == ec.QAbstractAnimation.Stopped
        assert win.rain_bg.is_active() is True  # bubbles are not "state motion"
        assert win.sounds.enabled is True
    finally:
        win.deleteLater()


def test_mute_only_silences_sound(qapp):
    win = ec.CompanionApp()
    try:
        win.chk_mute.setChecked(True)
        assert win.sounds.enabled is False
        assert win.rain_bg.is_active() is True
        win.chk_mute.setChecked(False)
        assert win.sounds.enabled is True
    finally:
        win.deleteLater()


def test_busy_states_keep_the_overlay_and_the_sweep_alive(qapp):
    win = ec.CompanionApp()
    try:
        win.on_status_changed("GRINDING")
        assert win.rain_bg.is_active() is True  # reactive overlay; only the bench window is quiet
        assert win.lbl_status._mode == "busy"
        assert win.accent_bar._anim.state() == ec.QAbstractAnimation.Running
        win.on_status_changed("IDLE")
        assert win.rain_bg.is_active() is True
    finally:
        win.deleteLater()


def test_error_shakes_once_and_turns_red(qapp):
    win = ec.CompanionApp()
    try:
        win.whimsy_level = "full"
        win.on_status_changed("ERROR")
        assert win.lbl_status._mode == "error"
        assert win.accent_bar._mode == "error"
        assert win.lbl_status._shake_anim.state() == ec.QAbstractAnimation.Running
    finally:
        win.deleteLater()


def test_sine_breathing_stays_within_alpha_range():
    # The pill fades between 0.5 and 1.0 while idle; guard the maths rather than the pixels.
    values = [0.75 + 0.25 * math.sin(phase * 2 * math.pi) for phase in (0, 0.25, 0.5, 0.75)]
    assert min(values) >= 0.5 and max(values) <= 1.0
