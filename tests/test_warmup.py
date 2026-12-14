"""Распевка: history and settings per singer (the phone's name; '' = this computer's microphone)."""
import json
import re
import sqlite3
from pathlib import Path

import pytest

from karaoke.db import Database


def test_old_warmups_get_the_singer_column(tmp_path: Path):
    old = sqlite3.connect(tmp_path / "k.db")
    old.execute("CREATE TABLE warmups (id INTEGER PRIMARY KEY AUTOINCREMENT, started_at TEXT NOT NULL, seconds REAL "
                "DEFAULT 0, accuracy REAL, cents REAL, breath REAL, low INTEGER, high INTEGER, details TEXT DEFAULT '')")
    old.execute("INSERT INTO warmups (started_at, seconds, accuracy) VALUES ('2026-12-01T10:00:00', 600, 35)")
    old.commit()
    old.close()
    db = Database(tmp_path / "k.db")
    rows = db.warmups(singer="")
    assert len(rows) == 1 and rows[0]["singer"] == "" and rows[0]["accuracy"] == 35
    assert db.warmups(singer="Риппер") == [] and db.warmup_profiles() == {}


@pytest.fixture
def client(tmp_path: Path, monkeypatch):
    from fastapi.testclient import TestClient

    from karaoke.web import app as web

    monkeypatch.setattr(web.state, "db", Database(tmp_path / "k.db"), raising=False)
    return TestClient(web.app), web.state.db


def page_data(html: str) -> dict:
    return json.loads(re.search(r'<script type="application/json" id="wuData">(.*?)</script>', html, re.S).group(1))


def test_history_and_settings_are_kept_per_singer(client):
    c, db = client
    log = {"seconds": 420, "accuracy": 71.5, "cents": -12, "breath": 14.2, "low": 45, "high": 65,
           "details": [{"key": "hum", "acc": 71.5}]}
    assert c.post("/warmup/log", json={**log, "singer": "  Риппер \n"}).status_code == 200
    assert c.post("/warmup/log", json={**log, "accuracy": 40}).status_code == 200          # this computer's microphone
    assert [r["accuracy"] for r in db.warmups(singer="Риппер")] == [71.5]
    assert [r["accuracy"] for r in db.warmups(singer="")] == [40]

    r = c.post("/warmup/profile", json={"singer": "Риппер", "settings": {
        "low": 43, "high": 62, "mode": "together", "tol": 25, "tempo": 0.8, "ex": {"hum": True, "breath": 0},
        "dev": "x", "vol": 5}})
    assert r.status_code == 200
    r = c.post("/warmup/profile", json={"singer": "Маша", "settings": {"low": "<b>", "mode": "loud", "tempo": 9}})
    assert r.status_code == 200
    prof = db.warmup_profiles()
    assert prof["Риппер"] == {"low": 43, "high": 62, "mode": "together", "tol": 25, "tempo": 0.8,
                              "ex": {"hum": True, "breath": False}}               # nothing of the computer's (dev, vol)
    assert prof["Маша"] == {"low": None, "high": None, "mode": None, "tol": None, "tempo": None, "ex": None}
    assert c.post("/warmup/profile", json={"singer": "x"}).status_code == 400

    html = c.get("/warmup").text
    data = page_data(html)
    assert data["singers"] == ["", "Риппер"] and data["profiles"]["Риппер"]["low"] == 43
    assert html.count('data-singer="Риппер"') == 2                                 # its history row and its last line
    assert '<tr data-singer="">' in html and 'id="wuWho"' in html and 'id="phoneList"' in html


def test_history_shows_twelve_per_singer(client):
    c, db = client
    for i in range(15):
        db.warmup_add(started_at=f"2026-12-{i + 1:02d}T10:00:00", seconds=300, singer="А")
    db.warmup_add(started_at="2026-11-01T10:00:00", seconds=300, singer="Б")   # older than all of А's: still shown
    html = c.get("/warmup").text
    assert html.count('<tr data-singer="А">') == 12 and html.count('<tr data-singer="Б">') == 1
    assert page_data(html)["singers"] == ["А", "Б"]
