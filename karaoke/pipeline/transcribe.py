"""Automatic note generation with UltraSinger (Whisper lyrics + SwiftF0 pitch), run in its own venv."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

from .. import ultrastar
from ..config import Settings
from ..i18n import _
from .common import LogFn, PipelineError, run_cmd
from .lyrics import FIT_BAD, words_fit


def ultrasinger_available(settings: Settings) -> bool:
    return settings.ultrasinger_python.exists() and (settings.ultrasinger_dir / "src" / "UltraSinger.py").exists()


# UltraStar / USDB files name the language in English ("#LANGUAGE:Spanish"); Whisper and the aligner need the code
LANGUAGE_NAMES = {
    "english": "en", "russian": "ru", "spanish": "es", "german": "de", "french": "fr", "italian": "it",
    "portuguese": "pt", "ukrainian": "uk", "polish": "pl", "japanese": "ja", "korean": "ko", "chinese": "zh",
    "dutch": "nl", "swedish": "sv", "norwegian": "no", "danish": "da", "finnish": "fi", "czech": "cs",
    "slovak": "sk", "hungarian": "hu", "romanian": "ro", "bulgarian": "bg", "croatian": "hr", "serbian": "sr",
    "greek": "el", "turkish": "tr", "hebrew": "he", "arabic": "ar", "hindi": "hi", "catalan": "ca",
    "belarusian": "be", "latvian": "lv", "lithuanian": "lt", "estonian": "et", "slovenian": "sl",
}


def lang_code(value: str | None) -> str:
    """'Spanish' / 'es' / 'pt-BR' → 'es' / 'es' / 'pt'; '' when unknown (then the language is detected)."""
    v = (value or "").strip().lower()
    if not v:
        return ""
    if v in LANGUAGE_NAMES:
        return LANGUAGE_NAMES[v]
    head = v.replace("_", "-").split("-")[0]
    return head if len(head) in (2, 3) and head.isalpha() else ""


def guess_language(*texts: str) -> str:
    """Cheap script-based guess for Whisper: Cyrillic → ru, else '' (auto-detect)."""
    joined = " ".join(texts)
    if any("\u0400" <= ch <= "\u04ff" for ch in joined):
        return "ru"
    return ""


class LanguageUnknown(PipelineError):
    pass


class LyricsMismatch(Exception):
    """The lyrics found online are not what is sung (another song with that name) → recognise the words instead.
    Not a PipelineError: the alignment retry must not repeat it."""


MIN_LANG_CONFIDENCE = 0.40  # below this the job stops and asks for the language (see README)
US_RUNNER = Path(__file__).with_name("ultrasinger_run.py")  # UltraSinger without its MusicBrainz renaming


def detect_language(vocals_wav: Path, settings: Settings, log: LogFn) -> tuple[str, float]:
    """Vote over the loudest vocal windows with faster-whisper (helper runs in UltraSinger's venv)."""
    helper = Path(__file__).with_name("lang_detect_helper.py")
    model = settings.pipeline.get("whisper_model", "small")
    log(f"detecting the vocal language (whisper {model})")
    cmd = [str(settings.ultrasinger_python), str(helper), str(Path(vocals_wav).resolve()), model]
    env = {"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    proc = subprocess.run(cmd, cwd=settings.ultrasinger_dir, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env={**os.environ, **env},
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("{")]
    if proc.returncode != 0 or not lines:
        raise PipelineError(f"language detection failed: {(proc.stderr or proc.stdout).strip()[-500:]}")
    res = json.loads(lines[-1])
    top = ", ".join(f"{lc} {p:.0%}" for lc, p in res.get("top", []))
    log(f"language: {top} (windows at {res.get('windows')} s)")
    return res["language"], float(res["probability"])


# Whisper "sings" these on quiet / instrumental passages (learned from YouTube subtitles). Any line of the
# generated lyrics containing one of them is dropped entirely, together with its notes.
HALLUCINATIONS = (
    "субтитры", "субтитр", "субтитров", "продолжение следует", "спасибо за просмотр", "dimatorzok",  # i18n-ok
    "редактор субтитров", "корректор", "подписывайтесь", "ставьте лайк",  # i18n-ok
    "subtitles by", "subtitles", "amara.org", "thanks for watching", "thank you for watching", "like and subscribe",
    "subtítulos", "gracias por ver", "suscríbete", "untertitel", "sous-titres", "sottotitoli",
)


def clean_hallucinations(song: ultrastar.Song, log: LogFn | None = None) -> int:
    """Remove notes that spell a typical Whisper hallucination (matched across syllables and line
    breaks, e.g. 'Суб~тит' + 'ры'). Returns the number of notes removed."""
    import re

    # one char per entry, spaces/tildes/hyphens dropped, so a phrase matches however Whisper split it
    chars: list[str] = []
    owner: list[int] = []  # body index of the note each char came from
    for i, item in enumerate(song.body):
        if isinstance(item, ultrastar.Note):
            for ch in item.text.lower():
                if ch not in " ~-":
                    chars.append(ch)
                    owner.append(i)
    low = "".join(chars)
    drop: set[int] = set()
    for h in HALLUCINATIONS:
        needle = h.replace(" ", "")
        for m in re.finditer(re.escape(needle), low):
            hit = sorted(set(owner[m.start():m.end()]))
            drop.update(hit)
            if log and hit:
                log(f"dropped hallucination {h!r} at notes {hit[0]}..{hit[-1]}")
    if not drop:
        return 0
    # a dropped syllable takes its '~' continuation notes with it (they may sit after a line break)
    for i in sorted(drop):
        j = i + 1
        while j < len(song.body):
            it = song.body[j]
            if isinstance(it, ultrastar.Note) and not it.text.replace("~", "").strip():
                drop.add(j)
            elif not isinstance(it, ultrastar.LineBreak):
                break
            j += 1
    body = [item for i, item in enumerate(song.body) if i not in drop]
    # collapse line breaks that no longer separate notes (start, end, or doubled)
    cleaned: list = []
    for item in body:
        if isinstance(item, ultrastar.LineBreak) and (not cleaned or isinstance(cleaned[-1], ultrastar.LineBreak)):
            continue
        cleaned.append(item)
    while cleaned and isinstance(cleaned[-1], ultrastar.LineBreak):
        cleaned.pop()
    song.body = cleaned
    return len(drop)


BEAT_MS = 50  # BPM 300 → one UltraStar beat = 50 ms


def _run_ultrasinger(cmd: list[str], out_dir: Path, settings: Settings, log: LogFn) -> ultrastar.Song:
    run_cmd(cmd, log, cwd=settings.ultrasinger_dir)
    txts = [p for p in out_dir.rglob("*.txt") if "cache" not in p.parts]
    if not txts:
        raise PipelineError("UltraSinger produced no .txt")
    song = ultrastar.load(max(txts, key=lambda p: p.stat().st_mtime))
    if not song.notes:
        raise PipelineError("UltraSinger .txt has no notes")
    return song


def notes_from_lyrics(vocals_wav: Path, lines: list[dict], artist: str, title: str, work: Path,
                      settings: Settings, log: LogFn, language: str = "",
                      check_fit: bool = True) -> tuple[ultrastar.Song, float | None, str, list]:
    """Known lyrics → forced alignment (helper in UltraSinger's venv) → syllable notes → UltraSinger re-pitch.
    Returns (notes, fit, heard, repeats): fit = share of the lyric words Whisper heard in the vocals (None = cannot
    tell), heard = that transcript, repeats = stretches where the same voice holds different lines (a repeat the
    lyric may lack: [[[start s, end s, [line numbers]], …], …], see the helper's unwritten_repeats). check_fit: lyrics that clearly do not fit raise LyricsMismatch (found online; text
    the user pasted is trusted)."""
    if not ultrasinger_available(settings):
        raise PipelineError(f"UltraSinger not installed at {settings.ultrasinger_dir} (see README)")
    work = work.resolve()
    lang = lang_code(language or settings.pipeline.get("language")
                     or guess_language(artist, title, " ".join(l["text"] for l in lines)))
    if not lang:
        detected, prob = detect_language(vocals_wav, settings, log)
        if prob < MIN_LANG_CONFIDENCE:
            raise LanguageUnknown(f"could not tell the vocal language (best guess '{detected}' at {prob:.0%}); "
                                  f"set the language on the job page and retry")
        lang = detected
    log(f"aligning {len(lines)} lyric lines to the vocals (language '{lang}')")

    align_dir = work / "align"
    if align_dir.exists():
        shutil.rmtree(align_dir)
    align_dir.mkdir(parents=True)
    req = {"audio": str(vocals_wav.resolve()), "language": lang,
           "whisper": settings.pipeline.get("whisper_model", "small"), "lines": lines}
    (align_dir / "req.json").write_text(json.dumps(req, ensure_ascii=False), encoding="utf-8")
    helper = Path(__file__).with_name("align_lyrics_helper.py")
    run_cmd([str(settings.ultrasinger_python), str(helper), str(align_dir / "req.json"), str(align_dir / "res.json")],
            log, cwd=settings.ultrasinger_dir)
    res = json.loads((align_dir / "res.json").read_text(encoding="utf-8"))
    log(f"alignment: {res['anchored']} lines anchored by the transcript, {res['interpolated']} placed by interpolation")
    repeats = res.get("repeats") or []
    transcript = align_dir / "res.transcript.json"  # the helper's Whisper words: [[word, start, end], ...]
    heard = " ".join(w[0] for w in json.loads(transcript.read_text(encoding="utf-8"))) if transcript.exists() else ""
    fit = words_fit(" ".join(l["text"] for l in lines), heard)
    if fit is not None:
        log(f"lyrics fit: {fit:.0%} of the lyric words are heard in the vocals")
        if check_fit and fit < FIT_BAD:
            raise LyricsMismatch(_("в вокале слышно лишь {pct} слов найденного текста — похоже, это текст "
                                   "другой песни", pct=f"{fit:.0%}"))

    # syllable notes → UltraStar txt (pitch 0) for UltraSinger's re-pitch mode
    song = ultrastar.Song()
    # UltraSinger names its output folder and files "#ARTIST - #TITLE" → short neutral names, so that no title
    # breaks a path (forbidden characters, 260-character limit); the real names are restored below
    song.set("TITLE", "vocals")
    song.set("ARTIST", "song")
    song.set("MP3", "vocals.wav")
    song.set("BPM", 300)
    song.set("GAP", 0)
    song.set("LANGUAGE", lang)
    prev_end = 0
    for line in res["lines"]:
        for syl in line["syllables"]:
            start = max(prev_end, round(syl["start"] / BEAT_MS))
            end = max(start + 1, round(syl["end"] / BEAT_MS))
            song.body.append(ultrastar.Note(":", start, end - start, 0, syl["text"]))
            prev_end = end
        song.body.append(ultrastar.LineBreak(prev_end))
    if song.body and isinstance(song.body[-1], ultrastar.LineBreak):
        song.body.pop()
    if not song.notes:
        raise PipelineError("alignment produced no notes")
    in_dir = work / "us_in"
    out_dir = work / "us_out"
    for d in (in_dir, out_dir):
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True)
    shutil.copy2(vocals_wav, in_dir / "vocals.wav")
    txt = in_dir / "song - vocals.txt"
    ultrastar.save(song, txt)

    cmd = [str(settings.ultrasinger_python), str(US_RUNNER), "-i", str(txt), "-o", str(out_dir),
           "--disable_separation", "--disable_karaoke", "--format_version", "1.0.0", "--force_cpu"]
    pitched = _run_ultrasinger(cmd, out_dir, settings, log)
    if len(pitched.notes) != len(song.notes):
        log(f"WARN UltraSinger returned {len(pitched.notes)} notes for {len(song.notes)} syllables")
    pitched.headers = {k: v for k, v in pitched.headers.items() if k in {"BPM", "GAP"}}
    pitched.set("ARTIST", artist)
    pitched.set("TITLE", title)
    pitched.set("LANGUAGE", lang)
    log(f"lyrics-aligned notes: {len(pitched.notes)} notes in {len(res['lines'])} lines")
    return pitched, fit, heard, repeats


def generate_notes(vocals_wav: Path, artist: str, title: str, work: Path, settings: Settings,
                   log: LogFn, language: str = "") -> ultrastar.Song:
    """Run UltraSinger on an already-separated vocal track; return the parsed notes."""
    if not ultrasinger_available(settings):
        raise PipelineError(f"UltraSinger not installed at {settings.ultrasinger_dir} (see README)")
    work = work.resolve()
    in_dir = work / "us_in"
    out_dir = work / "us_out"
    for d in (in_dir, out_dir):
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True)
    src = in_dir / "song - vocals.wav"  # UltraSinger names its files after this one: see notes_from_lyrics
    shutil.copy2(vocals_wav, src)

    cmd = [str(settings.ultrasinger_python), str(US_RUNNER),
           "-i", str(src), "-o", str(out_dir),
           "--whisper", settings.pipeline.get("whisper_model", "medium"),
           "--disable_separation", "--disable_karaoke", "--format_version", "1.0.0", "--force_cpu"]
    lang = lang_code(language or settings.pipeline.get("language") or guess_language(artist, title))
    if lang:
        log(f"UltraSinger: language '{lang}' (given / guessed from the title script)")
    else:
        detected, prob = detect_language(vocals_wav, settings, log)
        if prob < MIN_LANG_CONFIDENCE:
            raise LanguageUnknown(
                f"could not tell the vocal language (best guess '{detected}' at {prob:.0%}); "
                f"set the language on the job page and retry")
        lang = detected
        log(f"UltraSinger: language '{lang}' detected ({prob:.0%})")
    cmd += ["--language", lang]
    run_cmd(cmd, log, cwd=settings.ultrasinger_dir)

    txts = [p for p in out_dir.rglob("*.txt") if "cache" not in p.parts]
    if not txts:
        raise PipelineError("UltraSinger produced no .txt")
    song = ultrastar.load(txts[0])
    if not song.notes:
        raise PipelineError("UltraSinger .txt has no notes")
    log(f"UltraSinger: {len(song.notes)} notes, BPM {song.get('BPM')}, GAP {song.get('GAP')}, "
        f"language {song.get('LANGUAGE')}")
    return song
