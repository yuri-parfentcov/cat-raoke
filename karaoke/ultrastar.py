"""UltraStar .txt parser / writer.

Handles headers (#KEY:VALUE), note lines (: * F R G), line breaks (-), player
markers (P1/P2) and the end marker (E). Relative-mode files are converted to
absolute beats on parse; the writer always emits absolute beats.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path

NOTE_KINDS = {":", "*", "F", "R", "G"}

# Canonical header order for the writer; unknown headers follow in input order.
HEADER_ORDER = [
    "VERSION", "TITLE", "ARTIST", "MP3", "AUDIO", "VOCALS", "INSTRUMENTAL",
    "COVER", "BACKGROUND", "VIDEO", "VIDEOGAP", "BPM", "GAP", "START", "END",
    "PREVIEWSTART", "MEDLEYSTARTBEAT", "MEDLEYENDBEAT", "CALCMEDLEY",
    "LANGUAGE", "GENRE", "YEAR", "EDITION", "CREATOR", "TAGS", "PROVIDEDBY",
    "COMMENT", "DUETSINGERP1", "DUETSINGERP2", "P1", "P2", "ENCODING",
]


@dataclass
class Note:
    kind: str  # ':' normal, '*' golden, 'F' freestyle, 'R' rap, 'G' rap golden
    start: int
    length: int
    pitch: int
    text: str

    @property
    def end(self) -> int:
        return self.start + self.length


@dataclass
class LineBreak:
    start: int
    end: int | None = None


@dataclass
class PlayerMarker:
    player: int  # 1, 2 or 3 (both)


BodyItem = Note | LineBreak | PlayerMarker


@dataclass
class Song:
    headers: dict[str, str] = field(default_factory=dict)  # keys uppercase, insertion-ordered
    body: list[BodyItem] = field(default_factory=list)

    # --- header helpers ----------------------------------------------------
    def get(self, key: str, default: str = "") -> str:
        return self.headers.get(key.upper(), default)

    def set(self, key: str, value: str | int | float | None) -> None:
        key = key.upper()
        if value is None or value == "":
            self.headers.pop(key, None)
        else:
            self.headers[key] = str(value)

    @property
    def title(self) -> str:
        return self.get("TITLE")

    @property
    def artist(self) -> str:
        return self.get("ARTIST")

    @property
    def bpm(self) -> float:
        return parse_float(self.get("BPM", "0"))

    @property
    def gap(self) -> float:
        return parse_float(self.get("GAP", "0"))

    @property
    def notes(self) -> list[Note]:
        return [i for i in self.body if isinstance(i, Note)]

    @property
    def is_duet(self) -> bool:
        return any(isinstance(i, PlayerMarker) for i in self.body)

    def lyrics(self) -> str:
        """Plain lyrics, one display line per line."""
        lines: list[list[str]] = [[]]
        for item in self.body:
            if isinstance(item, Note):
                lines[-1].append(item.text)
            elif isinstance(item, LineBreak):
                lines.append([])
        return "\n".join("".join(parts).strip() for parts in lines if parts).strip()

    def video_meta(self) -> dict[str, str]:
        """Parse the usdb_syncer-style meta tag: #VIDEO:a=<yt>,v=<yt>,co=<url>,bg=<url>,..."""
        return parse_meta_tag(self.get("VIDEO"))

    def beat_to_ms(self, beat: int) -> float:
        return self.gap + beat * 60000.0 / (self.bpm * 4)

    def timed_lines(self, player: int | None = None) -> list[dict]:
        """Display lines with millisecond timing: [{start, end, notes: [{start, end, pitch, text, kind}]}].
        For duets, `player` (1 or 2) keeps that singer's lines (P3 = both); None keeps everything."""
        lines: list[dict] = []
        current: list[dict] = []
        active = 1
        for item in self.body:
            if isinstance(item, PlayerMarker):
                active = item.player
                continue
            if player is not None and active not in (player, 3):
                continue
            if isinstance(item, Note):
                current.append({"start": round(self.beat_to_ms(item.start)), "end": round(self.beat_to_ms(item.end)),
                                "pitch": item.pitch, "text": item.text, "kind": item.kind})
            elif isinstance(item, LineBreak) and current:
                lines.append({"start": current[0]["start"], "end": current[-1]["end"], "notes": current})
                current = []
        if current:
            lines.append({"start": current[0]["start"], "end": current[-1]["end"], "notes": current})
        return lines


# ---------------------------------------------------------------------------

def parse_float(s: str) -> float:
    s = s.strip().replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return 0.0


def format_number(x: float) -> str:
    if float(x).is_integer():
        return str(int(x))
    return f"{x:.3f}".rstrip("0").rstrip(".")


def parse_meta_tag(value: str) -> dict[str, str]:
    out: dict[str, str] = {}
    if not value or "=" not in value:
        return out
    for part in value.split(","):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def decode_bytes(data: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def parse(text: str) -> Song:
    song = Song()
    relative = False
    offset = 0
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    in_body = False
    for raw in lines:
        line = raw.rstrip("\n")
        if not line.strip():
            continue
        if not in_body and line.startswith("#"):
            key, _, value = line[1:].partition(":")
            key = key.strip().upper()
            value = value.strip()
            if key == "RELATIVE":
                relative = value.upper() == "YES"
                continue  # writer emits absolute beats, drop the header
            song.headers[key] = value
            continue
        in_body = True
        tag = line[0]
        rest = line[1:]
        if tag == "E":
            break
        if tag == "P":
            try:
                song.body.append(PlayerMarker(int(rest.strip() or "1")))
            except ValueError:
                pass
            continue
        if tag == "-":
            parts = rest.split()
            if not parts:
                continue
            start = int(float(parts[0]))
            end = int(float(parts[1])) if len(parts) > 1 else None
            if relative:
                song.body.append(LineBreak(offset + start, offset + end if end is not None else None))
                offset += end if end is not None else start
            else:
                song.body.append(LineBreak(start, end))
            continue
        if tag in NOTE_KINDS:
            # ": start length pitch text" — text keeps everything after the 3rd number + one separator
            parts = rest.lstrip(" ").split(" ", 3)
            if len(parts) < 3:
                continue
            try:
                start, length, pitch = int(float(parts[0])), int(float(parts[1])), int(float(parts[2]))
            except ValueError:
                continue
            note_text = parts[3] if len(parts) > 3 else ""
            song.body.append(Note(tag, offset + start if relative else start, length, pitch, note_text))
            continue
        # unknown line: ignore
    return song


def dumps(song: Song) -> str:
    out: list[str] = []
    keys = [k for k in HEADER_ORDER if k in song.headers]
    keys += [k for k in song.headers if k not in HEADER_ORDER]
    for k in keys:
        out.append(f"#{k}:{song.headers[k]}")
    for item in song.body:
        if isinstance(item, Note):
            out.append(f"{item.kind} {item.start} {item.length} {item.pitch} {item.text}")
        elif isinstance(item, LineBreak):
            out.append(f"- {item.start}" if item.end is None else f"- {item.start} {item.end}")
        elif isinstance(item, PlayerMarker):
            out.append(f"P{item.player}")
    out.append("E")
    return "\n".join(out) + "\n"


def load(path: Path | str) -> Song:
    return parse(decode_bytes(Path(path).read_bytes()))


def save(song: Song, path: Path | str) -> None:
    Path(path).write_text(dumps(song), encoding="utf-8", newline="\n")


def safe_filename(name: str) -> str:
    bad = '<>:"/\\|?*'
    cleaned = "".join("_" if c in bad else c for c in name).strip(" .")
    return cleaned or "untitled"


# The name is in a song file's path twice (folder + file) and Windows paths end at 260 characters: ffmpeg writes
# longer ones, but Python does not see them, so the player got 404 for the minus of a song with a long title.
MAX_BASENAME = 100


def song_basename(artist: str, title: str) -> str:
    """Folder and file name of a song. A long one is cut; the tag keeps songs with the same beginning apart."""
    name = safe_filename(f"{artist} - {title}")
    if len(name) <= MAX_BASENAME:
        return name
    tag = " ~" + hashlib.sha1(name.encode("utf-8")).hexdigest()[:4]
    return name[:MAX_BASENAME - len(tag)].rstrip(" .") + tag
