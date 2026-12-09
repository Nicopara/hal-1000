"""ntfy sender: configurable endpoint, alert headers, and the env fallback."""

from __future__ import annotations

import base64

import pytest

from hal.notify import DEFAULT_BASE_URL, Notifier, _header_value, post_ntfy


class _Response:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


@pytest.fixture
def captured(monkeypatch):
    seen: dict = {}

    def fake_urlopen(request, timeout=0):
        seen["url"] = request.full_url
        seen["headers"] = {key.lower(): value for key, value in request.header_items()}
        seen["body"] = request.data
        return _Response()

    monkeypatch.setattr("hal.notify.urllib.request.urlopen", fake_urlopen)
    return seen


def test_default_endpoint_is_the_public_server(captured):
    assert post_ntfy("topic", "hello") is True
    assert captured["url"] == f"{DEFAULT_BASE_URL}/topic"
    assert captured["body"] == b"hello"


def test_server_and_headers_are_configurable(captured):
    assert (
        post_ntfy(
            "my topic",
            "HAL: converged",
            base_url="https://ntfy.example.net/",
            title="HAL-1000",
            priority="high",
            tags="white_check_mark,robot",
        )
        is True
    )
    assert captured["url"] == "https://ntfy.example.net/my%20topic"
    assert captured["headers"]["title"] == "HAL-1000"
    assert captured["headers"]["priority"] == "high"
    assert captured["headers"]["tags"] == "white_check_mark,robot"


def test_blank_headers_are_omitted(captured):
    post_ntfy("topic", "x", title="", priority="", tags="")
    assert "title" not in captured["headers"]
    assert "priority" not in captured["headers"]
    assert "tags" not in captured["headers"]


def test_non_ascii_title_is_rfc2047_encoded(captured):
    post_ntfy("topic", "x", title="HAL – fertig")
    assert captured["headers"]["title"].startswith("=?UTF-8?B?")
    encoded = captured["headers"]["title"][len("=?UTF-8?B?") : -2]
    assert base64.b64decode(encoded).decode("utf-8") == "HAL – fertig"
    assert _header_value("plain") == "plain"


def test_notifier_uses_the_env_server_and_fields(monkeypatch):
    monkeypatch.setenv("NTFY_SERVER", "https://self.hosted.example")
    notifier = Notifier("topic", title="HAL-1000", priority="urgent", tags="rotating_light")
    assert notifier.base_url == "https://self.hosted.example"
    assert notifier.title == "HAL-1000"
    assert notifier.priority == "urgent"
    assert notifier.tags == "rotating_light"


def test_explicit_server_beats_the_environment(monkeypatch):
    monkeypatch.setenv("NTFY_SERVER", "https://from.env")
    notifier = Notifier("topic", base_url="https://explicit")
    assert notifier.base_url == "https://explicit"


def test_default_endpoint_applies_without_configuration(monkeypatch):
    monkeypatch.delenv("NTFY_SERVER", raising=False)
    assert Notifier("topic").base_url == DEFAULT_BASE_URL
