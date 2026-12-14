"""Screenshots for the README: docs/img/<page>.<lang>.png.

A demo library of made-up songs — own lyrics, synthesized music and singing, drawn covers — is served by a throwaway
server on 127.0.0.1:8097 (no job worker; its own settings, songs and database in a temporary folder) and photographed
in headless, muted Chrome in every interface language. Nothing of the real library, settings or database is used.
For the player shot tools/virtual_phone.py sings along through the phone-as-microphone path.

    .venv\\Scripts\\python tools\\readme_screens.py [--keep]

Needs Google Chrome and ffmpeg."""
from __future__ import annotations

import argparse
import asyncio
import base64
import io
import json
import os
import random
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
import wave
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "img"
PORT = 8097
BASE = f"http://127.0.0.1:{PORT}"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
DEBUG_PORT = 9351
SR = 22050
BEAT = 0.05          # #BPM:300 — one UltraStar beat = 60 / (300 * 4) s
GAP = 4.0            # s of intro before the first note

# "|" splits syllables, "!" starts a chorus line (higher tune, golden last note)
EN = """Up on the roof where the ci|ty lights glow
I hum to the moon and it hums back low
Tail in the wind and the stars in my eyes
Nine lit|tle lives un|der vel|vet skies
!Come on and purr, come on and sing
!Moon|light is a ma|gic thing
!Paws on the beat, the night is young
!E|very song is a song un|sung
Down in the street all the neigh|bours a|sleep
But the rhy|thm of the night is a se|cret we keep
Whis|kers that shi|ver at the ve|ry first note
A me|lo|dy of ho|ney in a mid|night throat
!Come on and purr, come on and sing
!Moon|light is a ma|gic thing
!Paws on the beat, the night is young
!E|very song is a song un|sung"""

RU = """Мы на кры|ше до ут|ра,
Нам не спит|ся, дет|во|ра,
Март по|ёт нам о вес|не,
Звёз|ды све|тят в ти|ши|не.
!Мя|у-мя|у, вы|ше крыш,
!Ты со мной по|ёшь, ма|лыш,
!Пусть весь го|род креп|ко спит,
!На|ша пес|ня не мол|чит.
Пах|нет ве|тер мо|ло|ком,
Ме|сяц ка|тит|ся клуб|ком,
Хвост тру|бой и ус ду|гой,
Спой е|щё раз, до|ро|гой!
!Мя|у-мя|у, вы|ше крыш,
!Ты со мной по|ёшь, ма|лыш,
!Пусть весь го|род креп|ко спит,
!На|ша пес|ня не мол|чит."""

# artist, title, sung language, lyrics, notes source (the library badge), times sung
SONGS = [
    ("Мартовский Квартет", "Весна на крыше", "Russian", RU, "lyrics", 14),
    ("The Whiskers", "Moonlight Purr", "English", EN, "usdb", 11),
    ("Lady Mittens", "Nine Lives", "English", EN, "usdb", 6),
    ("Мурлыка и Ко", "Тёплый подоконник", "Russian", RU, "lyrics", 4),
    ("Kitty Disco", "Saturday Paws", "English", EN, "auto", 9),
    ("Пушистый Джаз", "Сметана", "Russian", RU, "scan", 2),
    ("Sir Tabby", "Velvet Tail", "English", EN, "lyrics", 0),
    ("Котофей", "Колыбельная для луны", "Russian", RU, "auto", 1),
    ("Los Gatos de la Luna", "Bailando en el tejado", "Spanish", EN, "usdb", 3),
    ("Purrfect Strangers", "Tuna Tuesday", "English", EN, "lyrics", 5),
    ("Барсик Бэнд", "Рыбный день", "Russian", RU, "lyrics", 0),
    ("Bossa Miau", "Café da manhã", "Portuguese", EN, "auto", 2),
]
PLAYER_SONG = {"ru": "Весна на крыше", "en": "Moonlight Purr"}
SINGERS = {"ru": ["Аня", "Макс", "Оля"], "en": ["Anna", "Max", "Olivia"]}
QUEUE_SONGS = ["Nine Lives", "Сметана", "Tuna Tuesday"]


# ---------------------------------------------------------------- the demo library

def syllables(line: str) -> list[str]:
    out = []
    for word in line.split():
        parts = word.split("|")
        out += parts[:-1] + [parts[-1] + " "]
    out[-1] = out[-1].rstrip()
    return out


def melody(lyrics: str, seed: int) -> list[tuple]:
    """[(":"|"*", beat, length, pitch, syllable) | ("-", beat)] — a tune that rises in the chorus."""
    rng = random.Random(seed)
    verse, chorus = [0, 2, 4, 4, 2, 0, -1, 0, 2, 4, 5, 4], [4, 5, 7, 7, 9, 7, 5, 4, 5, 7, 9, 7]
    out, beat = [], 0
    for li, raw in enumerate(lyrics.splitlines()):
        is_chorus = raw.startswith("!")
        syls = syllables(raw.lstrip("!"))
        shape, shift = (chorus if is_chorus else verse), rng.choice([0, 0, 2, -2])
        for i, s in enumerate(syls):
            last = i == len(syls) - 1
            length = 10 if last else rng.choice([4, 4, 5, 6])
            pitch = (4 if is_chorus else 0) if last else shape[(i + li) % len(shape)] + shift
            out.append(("*" if is_chorus and last else ":", beat, length - 1, pitch, s))
            beat += length
        out.append(("-", beat + 2))
        beat += 14
    return out[:-1]


def ultrastar(artist: str, title: str, language: str, base: str, notes: list[tuple]) -> str:
    head = [("VERSION", "1.1.0"), ("TITLE", title), ("ARTIST", artist), ("MP3", f"{base}.mp3"),
            ("AUDIO", f"{base}.mp3"), ("VOCALS", f"{base} [VOC].mp3"), ("INSTRUMENTAL", f"{base} [INSTR].mp3"),
            ("COVER", f"{base} [CO].jpg"), ("BPM", "300"), ("GAP", str(int(GAP * 1000))), ("LANGUAGE", language),
            ("CREATOR", "Cat RaOke demo")]
    body = [f"#{k}:{v}" for k, v in head]
    for n in notes:
        body.append(f"- {n[1]}" if n[0] == "-" else f"{n[0]} {n[1]} {n[2]} {n[3]} {n[4]}")
    return "\n".join(body + ["E", ""])


def hz(midi: float) -> float:
    return 440.0 * 2 ** ((midi - 69) / 12)


def synth(notes: list[tuple], seconds: float, seed: int) -> tuple[np.ndarray, np.ndarray]:
    """(instrumental, vocals): a chord pad, bass and drums (fresh noise in every hit, so the phone's sync has
    something unique to lock on to) and a sung tune with vibrato."""
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    instr, voc = np.zeros(n), np.zeros(n)

    def put(buf, start, sig):
        i = int(start * SR)
        if i < n:
            buf[i:i + len(sig)] += sig[: n - i]

    chords = [([57, 60, 64], 45), ([53, 57, 60], 41), ([55, 60, 64], 48), ([55, 59, 62], 43)]
    t2 = np.arange(int(2.0 * SR)) / SR
    env2 = np.minimum(1, np.minimum(t2 / 0.15, (2.0 - t2) / 0.3))
    for k, start in enumerate(np.arange(0, seconds, 2.0)):
        tones, root = chords[k % 4]
        put(instr, start, sum(0.05 * np.sin(2 * np.pi * hz(m) * t2) + 0.02 * np.sin(2 * np.pi * hz(m) * 1.003 * t2)
                              for m in tones) * env2)
        for b in range(4):
            tb = t2[: int(0.45 * SR)]
            put(instr, start + b * 0.5, 0.22 * np.sin(2 * np.pi * hz(root) * tb) * np.exp(-tb * 6))
    tk = np.arange(int(0.15 * SR)) / SR
    kick = 0.55 * np.sin(2 * np.pi * np.cumsum(np.linspace(110, 45, len(tk))) / SR) * np.exp(-tk * 18)
    for start in np.arange(0, seconds, 0.5):
        if round(start / 0.5) % 2 == 0:
            put(instr, start, kick)
        else:
            ts = np.arange(int(0.12 * SR)) / SR
            put(instr, start, 0.22 * rng.standard_normal(len(ts)) * np.exp(-ts * 25))
        for half in (0.0, 0.25):
            th = np.arange(int(0.04 * SR)) / SR
            put(instr, start + half, rng.uniform(0.04, 0.12) * np.diff(rng.standard_normal(len(th) + 1)) * np.exp(-th * 80))

    for kind, beat, length, pitch, _s in (x for x in notes if x[0] != "-"):
        dur = length * BEAT
        t = np.arange(int(dur * SR)) / SR
        f = hz(60 + pitch)
        phase = 2 * np.pi * f * t + (f * 0.015 / 5.5) * np.sin(2 * np.pi * 5.5 * t) * np.minimum(1, t / 0.25)
        env = np.minimum(1, np.minimum(t / 0.03, (dur - t) / 0.06)).clip(0)
        put(voc, GAP + beat * BEAT, env * sum(a * np.sin(h * phase) for h, a in ((1, 0.5), (2, 0.22), (3, 0.1), (4, 0.05))))
    return instr / np.abs(instr).max() * 0.6, voc / np.abs(voc).max() * 0.6


def mp3(path: Path, sig: np.ndarray) -> None:
    wav = path.with_suffix(".wav")
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(sig, -1, 1) * 32767).astype("<i2").tobytes())
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(wav), "-b:a", "128k", str(path)], check=True)
    wav.unlink()


def font(size: int) -> ImageFont.FreeTypeFont:
    for name in ("segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def cover(path: Path, title: str, k: int) -> None:
    """A night roof with a cat looking at the moon, in the song's own colours."""
    rng = random.Random(k)
    hue = (k * 0.083 + 0.62) % 1
    import colorsys

    def rgb(h, s, v):
        return tuple(int(c * 255) for c in colorsys.hsv_to_rgb(h % 1, s, v))

    W = 600
    top, bottom = np.array(rgb(hue, 0.75, 0.30)), np.array(rgb(hue + 0.08, 0.65, 0.78))
    y = np.linspace(0, 1, W)[:, None, None]
    img = Image.fromarray(np.repeat(top * (1 - y) + bottom * y, W, axis=1).astype(np.uint8))
    d = ImageDraw.Draw(img)
    for _ in range(45):
        x, yy, r = rng.randrange(W), rng.randrange(320), rng.choice([1, 1, 2, 2, 3])
        d.ellipse((x - r, yy - r, x + r, yy + r), fill=(255, 255, 240))
    mx, my, mr = rng.randrange(330, 470), rng.randrange(110, 190), rng.randrange(60, 85)
    glow = Image.new("L", (W, W), 0)
    ImageDraw.Draw(glow).ellipse((mx - mr * 1.8, my - mr * 1.8, mx + mr * 1.8, my + mr * 1.8), fill=110)
    img.paste(Image.new("RGB", (W, W), rgb(hue + 0.15, 0.25, 1.0)), (0, 0), glow.filter(ImageFilter.GaussianBlur(40)))
    d = ImageDraw.Draw(img)
    d.ellipse((mx - mr, my - mr, mx + mr, my + mr), fill=rgb(hue + 0.13, 0.18, 1.0))
    dark = rgb(hue, 0.6, 0.12)
    roof = rng.randrange(440, 480)
    d.polygon([(0, roof + 30), (W, roof - 20), (W, W), (0, W)], fill=dark)
    cx, base = rng.randrange(150, 260), roof + 14
    d.ellipse((cx - 62, base - 140, cx + 62, base + 10), fill=dark)                      # body
    d.ellipse((cx - 44, base - 205, cx + 44, base - 120), fill=dark)                     # head
    d.polygon([(cx - 42, base - 170), (cx - 36, base - 232), (cx - 8, base - 200)], fill=dark)   # ears
    d.polygon([(cx + 42, base - 170), (cx + 36, base - 232), (cx + 8, base - 200)], fill=dark)
    d.arc((cx + 30, base - 90, cx + 150, base + 30), 200, 350, fill=dark, width=16)     # tail
    f = font(46 if len(title) < 16 else 36)
    d.text((W - 36, W - 40), title, font=f, fill=(255, 255, 255), anchor="rs")
    img.save(path, quality=90)


def build_library(root: Path) -> None:
    from karaoke import ultrastar as us

    for k, (artist, title, language, lyrics, _src, _plays) in enumerate(SONGS):
        base = us.song_basename(artist, title)
        folder = root / "songs" / base
        folder.mkdir(parents=True)
        notes = melody(lyrics, seed=k)
        (folder / f"{base}.txt").write_text(ultrastar(artist, title, language, base, notes), encoding="utf-8")
        last = max(x[1] + x[2] for x in notes if x[0] != "-")
        instr, voc = synth(notes, GAP + last * BEAT + 4.0, seed=k)
        mp3(folder / f"{base} [INSTR].mp3", instr)
        mp3(folder / f"{base} [VOC].mp3", voc)
        mp3(folder / f"{base}.mp3", (instr + 0.8 * voc) / 1.4)
        cover(folder / f"{base} [CO].jpg", title, k)
    (root / "inbox").mkdir()
    (root / "work").mkdir()
    p = lambda x: (root / x).as_posix()  # noqa: E731
    (root / "settings.toml").write_text(
        f'[paths]\nsongs = "{p("songs")}"\ninbox = "{p("inbox")}"\nwork = "{p("work")}"\ndb = "{p("k.db")}"\n'
        f'ultrasinger_dir = "{(ROOT / "tools" / "UltraSinger").as_posix()}"\n\n'
        '[usdb]\nuser = "demo"\npassword = "demo"\n\n[server]\nport = 80\npublic_url = "karaoke.home"\n\n'
        '[player]\nbackground = "aurora"\n', encoding="utf-8")


# ---------------------------------------------------------------- the throwaway server

def serve(root: Path) -> None:
    import uvicorn

    from karaoke import config

    config.SETTINGS_FILE = root / "settings.toml"
    from karaoke.control import addresses
    from karaoke.web import app as web
    from karaoke.web import pin

    pin._key = b"demo" * 8
    demo = addresses.Addresses(port=80, name_url="http://karaoke.home", ips=[("192.168.1.20", "Wi-Fi")])
    web.site_addresses = lambda request: demo
    uvicorn.run(web.app, host="127.0.0.1", port=PORT, log_level="warning")


def post(path: str, data: dict | None = None) -> None:
    req = urllib.request.Request(BASE + path, data=urllib.parse.urlencode(data or {}).encode(), method="POST",
                                 headers={"Origin": BASE, "Content-Type": "application/x-www-form-urlencoded"})
    urllib.request.urlopen(req, timeout=30).read()


def seed_db(root: Path) -> dict[str, int]:
    post("/library/rescan")
    db = sqlite3.connect(root / "k.db")
    ids = {t: i for i, t in db.execute("SELECT id, title FROM songs")}
    now = datetime.now()
    for k, (_a, title, _l, _ly, src, plays) in enumerate(SONGS):
        db.execute("UPDATE songs SET notes_source=?, video_id='' WHERE id=?", (src, ids[title]))
        for j in range(plays):
            when = (now - timedelta(days=j * 3 + k, hours=j)).isoformat(timespec="seconds")
            db.execute("INSERT INTO plays(song_id, started_at, seconds, completed) VALUES (?,?,?,1)",
                       (ids[title], when, 70))
    db.commit()
    db.close()
    return ids


# ---------------------------------------------------------------- Chrome

class Tab:
    def __init__(self, ws):
        self.ws, self.n = ws, 0

    async def call(self, method: str, **params):
        self.n += 1
        my = self.n
        await self.ws.send(json.dumps({"id": my, "method": method, "params": params}))
        while True:
            msg = json.loads(await self.ws.recv())
            if msg.get("id") == my:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get("result", {})

    async def js(self, expr: str):
        r = await self.call("Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=True,
                            userGesture=True)
        return r.get("result", {}).get("value")

    async def size(self, w: int, h: int, scale: float = 1, mobile: bool = False):
        await self.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=scale,
                        mobile=mobile)

    async def goto(self, path: str, settle: float = 1.5):
        await self.call("Page.navigate", url=BASE + path)
        for _ in range(100):
            await asyncio.sleep(0.1)
            if await self.js("document.readyState") == "complete":
                break
        await asyncio.sleep(settle)

    async def shot(self, name: str):
        data = base64.b64decode((await self.call("Page.captureScreenshot", format="png"))["data"])
        OUT.mkdir(parents=True, exist_ok=True)
        Image.open(io.BytesIO(data)).save(OUT / f"{name}.png", optimize=True)
        print("  ", f"{name}.png", f"{(OUT / f'{name}.png').stat().st_size // 1024} KB")


async def player(tab: Tab, sid: int, lang: str, root: Path) -> None:
    """The player while two virtual phones sing along: their voice lines over the notes, their scores. The second
    sings a little late, so its line (in its own colour; the first one's is the colour of sung notes) stands out."""
    await tab.size(1280, 720)
    await tab.goto(f"/play/{sid}", settle=2.0)
    await tab.js("document.getElementById('playbtn').click()")
    log = open(root / f"phone.{lang}.log", "w", encoding="utf-8")
    phones = [subprocess.Popen([sys.executable, str(ROOT / "tools" / "virtual_phone.py"), "--url", BASE, "--follow",
                                "--seconds", "40", "--name", name, "--sing-late", late],
                               stdout=log, stderr=subprocess.STDOUT, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
              for name, late in ((SINGERS[lang][0], "0"), (SINGERS[lang][1], "0.12"))]
    try:
        # the moment: two thirds into the 6th line, so the voice lines lie over the notes just sung
        k = next(i for i, x in enumerate(SONGS) if x[1] == PLAYER_SONG[lang])
        lines, cur = [], []
        for n in melody(SONGS[k][3], seed=k):
            if n[0] == "-":
                lines.append(cur)
                cur = []
            else:
                cur.append(n)
        line = lines[5]
        t0, t1 = GAP + line[0][1] * BEAT, GAP + (line[-1][1] + line[-1][2]) * BEAT
        target = t0 + 0.65 * (t1 - t0)
        while True:
            live = json.loads(urllib.request.urlopen(BASE + "/api/live", timeout=5).read())
            pb = live.get("playback") or {}
            now = pb.get("pos", 0) + (pb.get("age_s", 0) if pb.get("playing") else 0)
            if now >= target - 1.5:
                break
            await asyncio.sleep(0.5)
        await tab.call("Input.dispatchMouseEvent", type="mouseMoved", x=640, y=300)    # show the controls
        await asyncio.sleep(max(0.0, target - now - 0.1))
        await tab.shot(f"player.{lang}")
        print("   phones:", json.dumps(live.get("phones"))[:200])
    finally:
        for phone in phones:
            phone.kill()
            phone.wait()
        log.close()
    await tab.js("document.getElementById('playbtn').click()")


async def photograph(ids: dict[str, int], root: Path, only: set[str]) -> None:
    import websockets

    def want(page: str) -> bool:
        return not only or page in only

    prof = tempfile.mkdtemp(prefix="readme-chrome-")
    chrome = subprocess.Popen([CHROME, "--headless=new", f"--remote-debugging-port={DEBUG_PORT}", "--mute-audio",
                               "--autoplay-policy=no-user-gesture-required", "--hide-scrollbars",
                               f"--user-data-dir={prof}", "about:blank"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                tabs = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{DEBUG_PORT}/json", timeout=1).read())
                page = next(t for t in tabs if t["type"] == "page")
                break
            except Exception:  # noqa: BLE001
                time.sleep(0.2)
        async with websockets.connect(page["webSocketDebuggerUrl"], max_size=2 ** 27) as ws:
            tab = Tab(ws)
            await tab.call("Page.enable")
            await tab.call("Network.enable")
            for lang in ("ru", "en"):
                print(lang)
                await tab.call("Network.setCookie", name="lang", value=lang, url=BASE)
                if want("library"):
                    await tab.size(1440, 820)
                    await tab.goto("/")
                    await tab.shot(f"library.{lang}")
                if want("queue"):
                    post("/queue/clear")
                    for singer, title in zip(SINGERS[lang], QUEUE_SONGS):
                        post("/party/queue", {"song_id": ids[title], "singer": singer})
                    await tab.size(1440, 760)
                    await tab.goto("/queue")
                    await tab.shot(f"queue.{lang}")
                if want("party"):
                    await tab.size(390, 844, scale=2, mobile=True)
                    await tab.goto("/party")
                    await tab.shot(f"party.{lang}")
                sid = ids[PLAYER_SONG[lang]]
                if want("editor"):
                    await tab.size(1440, 860)
                    await tab.goto(f"/songs/{sid}/edit?tab=sync", settle=2.5)
                    await tab.js("document.querySelectorAll('#syLines li')[5].click()")
                    await asyncio.sleep(0.6)
                    await tab.shot(f"editor.{lang}")
                if want("player"):
                    await player(tab, sid, lang, root)
            post("/queue/clear")
    finally:
        chrome.kill()
        chrome.wait()
        shutil.rmtree(prof, ignore_errors=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--serve", type=Path, help=argparse.SUPPRESS)
    ap.add_argument("--keep", action="store_true", help="keep the demo library folder (its path is printed)")
    ap.add_argument("--only", default="", help="comma-separated pages: library,queue,party,editor,player")
    a = ap.parse_args()
    if a.serve:
        serve(a.serve)
        return
    root = Path(tempfile.mkdtemp(prefix="cat-raoke-demo-"))
    print("demo library:", root)
    build_library(root)
    env = {**os.environ, "KARAOKE_NO_WORKER": "1", "PYTHONIOENCODING": "utf-8"}
    server = subprocess.Popen([sys.executable, __file__, "--serve", str(root)], env=env, cwd=str(ROOT))
    try:
        for _ in range(150):
            try:
                urllib.request.urlopen(BASE + "/api/live", timeout=1).read()
                break
            except Exception:  # noqa: BLE001
                time.sleep(0.2)
        ids = seed_db(root)
        asyncio.run(photograph(ids, root, {x for x in a.only.split(",") if x}))
    finally:
        server.kill()
        server.wait()
        if not a.keep:
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    main()
