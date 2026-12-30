"""The installed program (paths.py): data outside the read-only program folder, the bundled ffmpeg / UltraSinger /
models, the models list in the settings (karaoke/models.py) and the tray app's guard."""
import importlib
import os
from pathlib import Path

import pytest

from karaoke import config, paths


@pytest.fixture
def installed(tmp_path, monkeypatch):
    """config as the installed program sees it: data in tmp/data, Music in tmp/Music, the program in tmp/app."""
    app = tmp_path / "app"
    had = {k: os.environ.get(k) for k in ("HF_HOME", "TORCH_HOME")}
    monkeypatch.setenv("PATH", os.environ.get("PATH", ""))           # restored afterwards
    for k in had:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(paths, "INSTALLED", True)
    monkeypatch.setattr(paths, "DATA", tmp_path / "data")
    monkeypatch.setattr(paths, "music_dir", lambda: tmp_path / "Music")
    monkeypatch.setattr(paths, "BUNDLED_ULTRASINGER", app / "tools" / "UltraSinger")
    monkeypatch.setattr(paths, "BUNDLED_US_PYTHON", app / "tools" / "UltraSinger" / "runtime" / "python.exe")
    monkeypatch.setattr(paths, "BUNDLED_FFMPEG", app / "tools" / "ffmpeg")
    importlib.reload(config)
    yield config
    monkeypatch.undo()
    for k, v in had.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    importlib.reload(config)


def test_installed_keeps_data_outside_the_program(installed, tmp_path):
    cfg = installed
    assert cfg.SETTINGS_FILE == tmp_path / "data" / "settings.toml"
    s = cfg.load_settings()
    assert s.songs_dir == tmp_path / "Music" / "Cat RaOke" / "Songs"
    assert s.inbox_dir == tmp_path / "Music" / "Cat RaOke" / "Inbox"
    assert s.db_path == tmp_path / "data" / "karaoke.db"
    assert s.work_dir == tmp_path / "data" / "work" and s.models_dir == tmp_path / "data" / "models"
    assert s.songs_dir.is_dir() and s.work_dir.is_dir()
    assert s.ultrasinger_python == paths.BUNDLED_US_PYTHON and s.ultrasinger_dir == paths.BUNDLED_ULTRASINGER
    # the caches of Whisper and the alignment models go to the models folder
    assert os.environ["HF_HOME"] == str(tmp_path / "data" / "models" / "huggingface")
    assert os.environ["TORCH_HOME"] == str(tmp_path / "data" / "models" / "torch")
    # an old absolute UltraSinger path in the settings (the program folder of an earlier version) is not used
    s.raw["paths"]["ultrasinger_python"] = str(tmp_path / "old" / "python.exe")
    s.save()
    again = cfg.load_settings()
    assert again.ultrasinger_python == paths.BUNDLED_US_PYTHON
    assert again.songs_dir == tmp_path / "Music" / "Cat RaOke" / "Songs"


def test_from_source_everything_stays_in_the_project(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SETTINGS_FILE", tmp_path / "settings.toml")
    s = config.Settings()
    assert not paths.INSTALLED and config.DATA_DIR == config.ROOT
    assert s.songs_dir == config.ROOT / "songs" and s.models_dir == config.ROOT / "data" / "models"
    assert s.ultrasinger_python == config.ROOT / "tools" / "UltraSinger" / ".venv" / "Scripts" / "python.exe"
    before = os.environ.get("HF_HOME")
    paths.setup_env(tmp_path / "models")
    assert os.environ.get("HF_HOME") == before      # the user's shared caches are left alone


def test_bundled_ffmpeg_goes_first(tmp_path, monkeypatch):
    from karaoke.pipeline import common

    ff = tmp_path / "ffmpeg"
    ff.mkdir()
    (ff / "ffmpeg.exe").write_bytes(b"")
    monkeypatch.setattr(paths, "BUNDLED_FFMPEG", ff)
    monkeypatch.setenv("PATH", "C:\\elsewhere")
    assert common.ffmpeg_bin() == str(ff / "ffmpeg.exe")
    paths.setup_env(tmp_path / "models")
    paths.setup_env(tmp_path / "models")
    assert os.environ["PATH"].split(os.pathsep) == [str(ff), "C:\\elsewhere"]   # once, in front


def test_bundled_deno_goes_on_path_and_installed_uses_no_downloaded_code(tmp_path, monkeypatch):
    ff, deno = tmp_path / "ffmpeg", tmp_path / "deno"
    for d, exe in ((ff, "ffmpeg.exe"), (deno, "deno.exe")):
        d.mkdir()
        (d / exe).write_bytes(b"")
    monkeypatch.setattr(paths, "BUNDLED_FFMPEG", ff)
    monkeypatch.setattr(paths, "BUNDLED_DENO", deno)
    monkeypatch.setenv("PATH", "C:\\elsewhere")
    paths.setup_env(tmp_path / "models")
    assert set(os.environ["PATH"].split(os.pathsep)[:2]) == {str(ff), str(deno)}
    assert paths.ytdlp_remote_components() == ["ejs:github"]       # from the source: a newer solver from GitHub
    monkeypatch.setattr(paths, "INSTALLED", True)
    for var in ("HF_HOME", "TORCH_HOME", "NUMBA_CACHE_DIR"):     # setenv first: undone after the test
        monkeypatch.setenv(var, "")
        monkeypatch.delenv(var)
    paths.setup_env(tmp_path / "models")
    assert paths.ytdlp_remote_components() == []                   # installed: only the bundled yt_dlp_ejs
    assert os.environ["HF_HOME"] == str(tmp_path / "models" / "huggingface")
    assert os.environ["NUMBA_CACHE_DIR"] == str(paths.DATA / "cache" / "numba")


def test_bundled_models_are_copied_into_the_models_folder(tmp_path, monkeypatch):
    from karaoke.pipeline import separate

    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / "UVR-MDX-NET-Inst_HQ_4.onnx").write_bytes(b"model")
    (bundle / "other.onnx").write_bytes(b"new")
    models = tmp_path / "models"
    models.mkdir()
    (models / "other.onnx").write_bytes(b"mine")
    monkeypatch.setattr(paths, "BUNDLED_MODELS", bundle)
    monkeypatch.setattr(config, "SETTINGS_FILE", tmp_path / "settings.toml")
    s = config.Settings()
    s.raw["paths"].update(models=str(models), songs=str(tmp_path / "songs"), inbox=str(tmp_path / "inbox"),
                          work=str(tmp_path / "work"), db=str(tmp_path / "k.db"))
    s.save()
    assert separate.model_dir() == models
    assert (models / "UVR-MDX-NET-Inst_HQ_4.onnx").read_bytes() == b"model"
    assert (models / "other.onnx").read_bytes() == b"mine"            # never overwritten
    assert not list(models.glob("*.part"))


# --- Настройки → Модели ------------------------------------------------------------------------------

def _file(p: Path, size: int) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x" * size)
    return p


@pytest.fixture
def model_files(tmp_path, monkeypatch):
    sep, hub, torch = tmp_path / "models", tmp_path / "hub", tmp_path / "torch"
    _file(sep / "UVR-MDX-NET-Inst_HQ_4.onnx", 500)
    _file(sep / "model_bs_roformer_ep_317_sdr_12.9755.ckpt", 300)
    _file(sep / "model_bs_roformer_ep_317_sdr_12.9755.yaml", 7)
    (sep / "htdemucs_ft.yaml").write_text("models: ['f7e0c4bc', 'd12395a8']\n")
    _file(sep / "f7e0c4bc-ba3fe64a.th", 100)
    _file(sep / "d12395a8-e57c48e6.th", 100)
    _file(sep / "mdx_model_data.json", 50)
    _file(hub / "models--Systran--faster-whisper-small" / "blobs" / "a1", 1000)
    _file(hub / "models--Systran--faster-whisper-medium" / "blobs" / "b2", 3000)
    _file(hub / "models--jonatasgrosman--wav2vec2-large-xlsr-53-russian" / "blobs" / "c3", 2000)
    _file(hub / "models--kyutai--tts-voices" / "blobs" / "d4", 9)              # another program's: not ours
    _file(torch / "hub" / "checkpoints" / "wav2vec2_fairseq_base_ls960_asr_ls960.pth", 400)
    _file(torch / "hub" / "checkpoints" / "resnet50.pth", 9)                   # not ours either
    monkeypatch.setenv("HF_HUB_CACHE", str(hub))
    monkeypatch.setenv("TORCH_HOME", str(torch))
    s = config.Settings()
    s.raw["paths"]["models"] = str(sep)
    s.raw["pipeline"].update(separation_model="UVR-MDX-NET-Inst_HQ_4.onnx", whisper_model="small")
    return s, hub, torch


def test_models_listing_and_delete(model_files):
    from karaoke import models

    s, hub, torch = model_files
    items = {m.key: m for m in models.listing(s)}
    assert set(items) == {
        "separation:UVR-MDX-NET-Inst_HQ_4.onnx", "separation:model_bs_roformer_ep_317_sdr_12.9755.ckpt",
        "separation:htdemucs_ft.yaml", "whisper:Systran/faster-whisper-small", "whisper:Systran/faster-whisper-medium",
        "align:jonatasgrosman/wav2vec2-large-xlsr-53-russian", "align:wav2vec2_fairseq_base_ls960_asr_ls960.pth"}
    assert items["separation:UVR-MDX-NET-Inst_HQ_4.onnx"].in_use
    assert items["separation:model_bs_roformer_ep_317_sdr_12.9755.ckpt"].size == 307      # with its config
    assert items["separation:htdemucs_ft.yaml"].size > 200                                # with its two parts
    assert items["whisper:Systran/faster-whisper-small"].in_use
    assert not items["whisper:Systran/faster-whisper-medium"].in_use
    assert items["align:jonatasgrosman/wav2vec2-large-xlsr-53-russian"].size == 2000

    gone = models.delete(s, "separation:htdemucs_ft.yaml")
    assert gone and not (s.models_dir / "htdemucs_ft.yaml").exists() and not list(s.models_dir.glob("*.th"))
    assert models.delete(s, "whisper:Systran/faster-whisper-medium")
    assert not (hub / "models--Systran--faster-whisper-medium").exists()
    assert models.delete(s, "align:wav2vec2_fairseq_base_ls960_asr_ls960.pth")
    assert models.delete(s, "whisper:../../kyutai") is None                 # only what the list shows
    assert (hub / "models--kyutai--tts-voices").exists() and (torch / "hub" / "checkpoints" / "resnet50.pth").exists()


def test_installed_lists_the_bundled_model_before_it_is_copied(model_files, tmp_path, monkeypatch):
    from karaoke import models

    s, _hub, _torch = model_files
    bundle = tmp_path / "app" / "data" / "models"
    _file(bundle / "UVR-MDX-NET-Inst_HQ_4.onnx", 500)                 # already copied: listed once, as the copy
    _file(bundle / "UVR-MDX-NET-Voc_FT.onnx", 200)                   # not yet: "comes with the program"
    _file(bundle / "mdx_model_data.json", 9)
    monkeypatch.setattr(paths, "BUNDLED_MODELS", bundle)
    monkeypatch.setattr(paths, "INSTALLED", False)
    assert "separation:UVR-MDX-NET-Voc_FT.onnx" not in {m.key for m in models.listing(s)}   # the source: no bundle
    monkeypatch.setattr(paths, "INSTALLED", True)
    items = {m.key: m for m in models.listing(s)}
    copy, own = items["separation:UVR-MDX-NET-Inst_HQ_4.onnx"], items["separation:UVR-MDX-NET-Voc_FT.onnx"]
    assert not copy.bundled and copy.in_use and own.bundled and own.size == 200 and own.files == []
    assert models.delete(s, own.key) is None and (bundle / "UVR-MDX-NET-Voc_FT.onnx").exists()


@pytest.fixture
def client(tmp_path, monkeypatch, model_files):
    from fastapi.testclient import TestClient

    from karaoke.db import Database
    from karaoke.web import app as web

    s, _hub, _torch = model_files
    monkeypatch.setattr(config, "SETTINGS_FILE", tmp_path / "settings.toml")
    s.raw["paths"].update(songs=str(tmp_path / "songs"), inbox=str(tmp_path / "inbox"), work=str(tmp_path / "work"),
                          db=str(tmp_path / "k.db"))
    s.save()
    db = Database(tmp_path / "k.db")
    monkeypatch.setattr(web.state, "db", db, raising=False)
    return TestClient(web.app), db


def test_settings_models_page(client, monkeypatch):
    from karaoke import models

    c, db = client
    html = c.get("/settings/models").text
    assert "Whisper small" in html and "выбрана в настройках" in html and "2000" not in html
    assert "jonatasgrosman/wav2vec2-large-xlsr-53-russian" in html and "kyutai" not in html
    r = c.post("/settings/models/delete", data={"key": "whisper:Systran/faster-whisper-medium"})
    assert "Удалено: Whisper medium" in r.text and "faster-whisper-medium" not in r.text

    started = []
    monkeypatch.setattr(models.DOWNLOADER, "start", lambda s, lang="": started.append(lang) or True)
    c.post("/settings/models/download", data={"language": "ru"})
    assert started == ["ru"]
    db.exec("INSERT INTO jobs (kind, ref, status, created_at) VALUES ('url', 'x', 'running', '2026-12-29')")
    r = c.post("/settings/models/download", data={"language": "ru"})
    assert started == ["ru"] and "скачайте модели, когда она закончится" in r.text
    r = c.post("/settings/models/delete", data={"key": "whisper:Systran/faster-whisper-small"})
    assert "удалите модель, когда она закончится" in r.text


def test_settings_models_page_shows_the_bundled_model(client, tmp_path, monkeypatch):
    c, _db = client
    bundle = tmp_path / "app" / "data" / "models"
    _file(bundle / "UVR-MDX-NET-Voc_FT.onnx", 2 * 10**7)
    monkeypatch.setattr(paths, "BUNDLED_MODELS", bundle)
    monkeypatch.setattr(paths, "INSTALLED", True)
    html = c.get("/settings/models").text
    assert "входит в программу" in html and "Всего: 0.0 МБ." in html      # the program's 20 MB are not the data's
    assert html.count("/settings/models/delete") == 7          # the seven downloaded ones; the bundled one has none


def test_settings_page_has_the_models_card(client):
    c, _db = client
    assert 'hx-get="/settings/models"' in c.get("/settings").text


# --- the tray app's guard (installed: no scheduled task) -----------------------------------------------------

def test_guard_restarts_the_tray_app_after_a_crash(tmp_path, monkeypatch):
    from karaoke.control import tray

    monkeypatch.setattr(config, "SETTINGS_FILE", tmp_path / "settings.toml")
    s = config.Settings()
    s.raw["paths"].update(songs=str(tmp_path / "songs"), inbox=str(tmp_path / "inbox"), work=str(tmp_path / "work"),
                          db=str(tmp_path / "k.db"))
    s.save()
    calls, codes = [], iter([1, 3221225477, 0])
    monkeypatch.setattr(tray.subprocess, "call", lambda cmd, **kw: calls.append(cmd[1:]) or next(codes))
    monkeypatch.setattr(tray.time, "sleep", lambda s: None)
    assert tray.guard(open_now=True) == 0
    assert calls == [["-m", "karaoke", "control", "--open"], ["-m", "karaoke", "control"],
                     ["-m", "karaoke", "control"]]
    assert (tmp_path / "work" / "serve.log").read_text(encoding="utf-8").count("restarting in 5 s") == 2

    monkeypatch.setattr(tray.paths, "INSTALLED", True)
    monkeypatch.setattr(tray, "set_language", lambda s: "ru")      # the process language would leak into other tests
    monkeypatch.setattr(tray, "port_busy", lambda port: False)
    monkeypatch.setattr(tray, "start_task", lambda: pytest.fail("installed: no scheduled task"))
    monkeypatch.setattr(tray, "guard", lambda open_now=False: 7 if open_now else 8)
    assert tray.launch() == 7 and tray.background() == 8
    monkeypatch.setattr(tray, "port_busy", lambda port: True)
    assert tray.background() == 0
