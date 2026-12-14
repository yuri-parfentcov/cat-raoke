"""For every test: no PIN (whatever this computer's settings.toml says) and a fixed cookie key (no data/pin.key made).
tests/test_pin.py turns the PIN on itself, over a settings.toml of its own."""
import pytest


@pytest.fixture(autouse=True)
def _no_pin(request, monkeypatch):
    from karaoke.web import pin

    monkeypatch.setattr(pin, "_key", b"k" * 32)
    monkeypatch.setattr(pin, "_misses", {})
    if not request.module.__name__.endswith("test_pin"):
        monkeypatch.setattr(pin, "current_hash", lambda: "")
