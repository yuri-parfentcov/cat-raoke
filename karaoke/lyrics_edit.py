"""Hand edits of a song's words and timing — the song page → «Редактировать текст».

- edit_words: the text changed like a document. Words that stayed keep their notes (time and pitch); a replaced word
  takes the old one's place; a new word takes the pause next to its neighbour, or shares the neighbour's time; lines
  break where the new text breaks them. New syllables sing the melody that was there (the old notes' pitch).
- retime: line starts and ends from the sync editor; each line's notes move and stretch with the line.
- history: every change keeps the previous .txt in <song folder>/.history; undo() puts the newest one back (its
  notes and timing — file names stay the current ones, the song may have been renamed since)."""
from __future__ import annotations

import difflib
import hashlib
import re
import shutil
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import ultrastar
from .i18n import _
from .pipeline.align_lyrics_helper import _merge_hyphens, norm_word, vowel_split
from .ultrastar import LineBreak, Note, PlayerMarker, Song

HISTORY_DIR = ".history"
HISTORY_KEEP = 30
MIN_BEATS = 2           # a new syllable gets at least this many beats when there is room for it
TIMING_HEADERS = ("BPM", "GAP", "LANGUAGE", "CREATOR", "MEDLEYSTARTBEAT", "MEDLEYENDBEAT", "PREVIEWSTART")
LETTER = re.compile(r"\w")


# --- the song as lines of words ---------------------------------------------------------------------------------

@dataclass
class Word:
    notes: list[Note]

    @property
    def text(self) -> str:
        return "".join(n.text for n in self.notes).replace("~", "").strip()


@dataclass
class Line:
    words: list[Word] = field(default_factory=list)
    markers: list[PlayerMarker] = field(default_factory=list)  # duets: the singer marker(s) before this line

    @property
    def notes(self) -> list[Note]:
        return [n for w in self.words for n in w.notes]

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words if w.text)


def parse_lines(song: Song) -> tuple[list[Line], list[LineBreak]]:
    """Lines of words; a word is the syllables up to one that ends with a space (or before one that starts with
    one); «~» (a held syllable) and empty notes belong to the word they follow."""
    lines: list[Line] = [Line()]
    breaks: list[LineBreak] = []
    pending: list[PlayerMarker] = []
    prev: Note | None = None
    for item in song.body:
        if isinstance(item, PlayerMarker):
            pending.append(item)
        elif isinstance(item, LineBreak):
            breaks.append(item)
            if lines[-1].words:
                lines.append(Line())
            prev = None
        elif isinstance(item, Note):
            cur = lines[-1]
            if pending:
                cur.markers += pending
                pending = []
            core = item.text.replace("~", "").strip()
            starts = not cur.words or prev is None or prev.text[-1:].isspace() or (item.text[:1].isspace() and core)
            if starts and cur.words and not core:
                starts = False      # «~» / an empty note: the word goes on
            if starts:
                cur.words.append(Word([item]))
            else:
                cur.words[-1].notes.append(item)
            prev = item
    if not lines[-1].words:
        lines.pop()
    for line in lines:          # an empty-text word at a line start (a stray note) rides with the next word
        if len(line.words) > 1 and not line.words[0].text:
            line.words[1].notes[:0] = line.words.pop(0).notes
    return lines, breaks


def editable_text(song: Song) -> str:
    return "\n".join(line.text for line in parse_lines(song)[0])


def song_lines_ms(song: Song, offset_ms: int = 0) -> list[dict]:
    """For the sync editor: each line's start / end and words in ms, as the player shows them (minus the song's
    timing correction `offset_ms`, + = lyrics earlier)."""
    out = []
    for line in parse_lines(song)[0]:
        notes = line.notes
        out.append({
            "start": round(song.beat_to_ms(notes[0].start)) - offset_ms,
            "end": round(song.beat_to_ms(notes[-1].end)) - offset_ms,
            "text": line.text,
            "words": [{"start": round(song.beat_to_ms(w.notes[0].start)) - offset_ms,
                       "end": round(song.beat_to_ms(w.notes[-1].end)) - offset_ms, "text": w.text}
                      for w in line.words],
        })
    return out


def version(path: Path) -> str:
    """Which state of the file an editor page shows: a save over a file that changed since is refused."""
    return hashlib.md5(path.read_bytes()).hexdigest()[:12]


# --- words --------------------------------------------------------------------------------------------------------

@dataclass
class EditResult:
    song: Song
    kept: int       # words that stayed (time and notes as they were)
    changed: int    # new or rewritten words
    removed: int    # old words that are gone
    lines: int


def tokenize(text: str) -> list[list[str]]:
    """Lines of words (a «—» on its own is a word here too: in many files it has a note of its own)."""
    return [toks for toks in (raw.split() for raw in text.replace("\r", "").split("\n")) if toks]


def _glue(notes: list[Note], text: str, after: bool) -> None:
    """A «—» typed on its own goes into the next word's text, without a note of its own."""
    if after:
        k = max((i for i, n in enumerate(notes) if LETTER.search(n.text)), default=len(notes) - 1)
        n = notes[k]
        n.text = n.text.rstrip() + " " + text + n.text[len(n.text.rstrip()):]
    else:
        notes[0].text = text + " " + notes[0].text.lstrip()


def syllabify(token: str) -> list[str]:
    """Syllables of one written word; its punctuation stays where it was («won’t», «Привет,»)."""
    lead, core, trail = re.match(r"^(\W*)(.*?)(\W*)$", token, re.S).groups()
    if not core:
        return [token]
    clean = re.sub(r"[^\w'-]", "'", core)          # the splitter knows «'» only; same length, put back below
    parts = _merge_hyphens(vowel_split(clean))
    if "".join(parts) != clean:
        return [token]
    out, k = [], 0
    for part in parts:
        out.append(core[k:k + len(part)])
        k += len(part)
    out[0] = lead + out[0]
    out[-1] += trail
    return out


def _syllables(word: str) -> list[str]:
    """Syllables of a word as the editor holds it: one written word, or several sung on one note («le iba a»)."""
    parts = word.split()
    out: list[str] = []
    for k, part in enumerate(parts):
        ss = syllabify(part)
        if k < len(parts) - 1:
            ss[-1] += " "
        out += ss
    return out or [word]


def _key(text: str) -> str:
    return norm_word(text) or text.lower()


class _Pitch:
    """The melody that was there: the pitch of the old note sounding at a beat (else the nearest one)."""

    def __init__(self, notes: list[Note]) -> None:
        self.notes = sorted(notes, key=lambda n: n.start)

    def at(self, beat: float) -> int:
        best, dist = 0, None
        for n in self.notes:
            d = 0 if n.start <= beat < n.end else min(abs(beat - n.start), abs(beat - n.end))
            if dist is None or d < dist:
                best, dist = n.pitch, d
            if d == 0:
                break
        return best


def _word_end(notes: list[Note]) -> list[Note]:
    """The word's last syllable ends with a space (the word boundary in the .txt)."""
    if notes:
        last = notes[-1]
        last.text = last.text.rstrip() + " "
    return notes


def _respell(old: list[Note], token: str) -> list[Note]:
    """The same word written another way («Привет,» → «привет!»): the letters keep their notes."""
    if "".join(n.text for n in old).replace("~", "").strip() == token:
        return [Note(n.kind, n.start, n.length, n.pitch, n.text) for n in old]
    owner = [k for k, n in enumerate(old) for ch in n.text if ch.isalnum()]
    letters = [ch for ch in token if ch.isalnum()]
    if not owner or len(owner) != len(letters):
        return []
    chunks = [""] * len(old)
    li, cur = 0, owner[0]
    for ch in token:
        if ch.isalnum():
            cur = owner[li]
            li += 1
        chunks[cur] += ch
    out = []
    for n, chunk in zip(old, chunks):
        lead = n.text[:len(n.text) - len(n.text.lstrip())]
        trail = n.text[len(n.text.rstrip()):]
        text = (lead + chunk + trail) if chunk else n.text
        out.append(Note(n.kind, n.start, n.length, n.pitch, text))
    return out


def _spread(tokens: list[str], old: list[Note], span: tuple[int, int], pitch: _Pitch) -> list[list[Note]]:
    """Words over a stretch of time: on the old notes one to one when the syllables match them, else the stretch
    is shared by syllable length, each new syllable singing the old melody at its place."""
    sylls = [_syllables(t) for t in tokens]
    flat = [(wi, s) for wi, ss in enumerate(sylls) for s in ss]
    words: list[list[Note]] = [[] for _ in tokens]
    if old and len(old) == len(flat):
        for o, (wi, s) in zip(old, flat):
            words[wi].append(Note(o.kind, o.start, o.length, o.pitch, s))
    else:
        start, end = span
        end = max(end, start + len(flat))
        weights = [max(1, len(re.sub(r"\W", "", s))) for _, s in flat]
        total, acc = sum(weights), 0
        bounds = [start]
        for w in weights:
            acc += w
            bounds.append(max(bounds[-1] + 1, start + round((end - start) * acc / total)))
        for k, (wi, s) in enumerate(flat):
            a, b = bounds[k], bounds[k + 1]
            words[wi].append(Note(":", a, b - a, pitch.at((a + b) / 2), s))
    return [_word_end(w) for w in words]


def edit_words(song: Song, text: str) -> EditResult:
    """The song with its words replaced by `text` (lines = lines), keeping what can be kept — see the module doc."""
    lines, breaks = parse_lines(song)
    old = [w for line in lines for w in line.words if w.text]
    new_lines = tokenize(text)
    if not new_lines:
        raise ValueError(_("текст пустой"))
    toks = [(li, t) for li, ts in enumerate(new_lines) for t in ts]
    old_tok = [(wi, t) for wi, w in enumerate(old) for t in w.text.split()]
    hit: list[int | None] = [None] * len(toks)     # typed word → the same word in old_tok
    sm = difflib.SequenceMatcher(None, [_key(t) for _, t in old_tok], [_key(t) for _, t in toks], autojunk=False)
    for tag, i1, i2, j1, _j2 in sm.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                hit[j1 + k] = i1 + k
    # one word of the file may hold several written ones (Spanish «to el» sung on one note): it stays as it was
    # only if all of them came back, together, on one line
    size = Counter(wi for wi, _t in old_tok)
    first = {}
    for i, (wi, _t) in enumerate(old_tok):
        first.setdefault(wi, i)
    new: list[tuple[int, str]] = []
    origin: list[int | None] = []
    j = 0
    while j < len(toks):
        i = hit[j]
        if i is not None:
            wi, c = old_tok[i][0], size[old_tok[i][0]]
            if i == first[wi] and all(j + k < len(toks) and hit[j + k] == i + k and toks[j + k][0] == toks[j][0]
                                      for k in range(c)):
                new.append((toks[j][0], " ".join(t for _li, t in toks[j:j + c])))
                origin.append(wi)
                j += c
                continue
        new.append(toks[j])
        origin.append(None)
        j += 1
    placed: list[list[Note] | None] = [None] * len(new)
    for j, oi in enumerate(origin):     # same word, maybe another spelling
        if oi is not None:
            placed[j] = _respell(old[oi].notes, new[j][1]) or None
            if placed[j] is None:
                origin[j] = None
    kept = sum(1 for o in origin if o is not None)

    # a «—» that was not there rides with the word before it on its line (else the one after it)
    lone = {j for j, (_li, t) in enumerate(new) if origin[j] is None and not LETTER.search(t)}
    glue: list[tuple[int, str, bool]] = []
    drop: set[int] = set()
    for j in sorted(lone):
        li = new[j][0]
        back = next((k for k in range(j - 1, -1, -1) if new[k][0] == li and k not in drop), None)
        ahead = next((k for k in range(j + 1, len(new)) if new[k][0] == li and k not in lone), None)
        if back is not None or ahead is not None:
            drop.add(j)
            glue.append((back if back is not None else ahead, new[j][1], back is not None))
    if drop:
        keep = [j for j in range(len(new)) if j not in drop]
        pos = {j: i for i, j in enumerate(keep)}
        new, origin, placed = [new[j] for j in keep], [origin[j] for j in keep], [placed[j] for j in keep]
        glue = [(pos[k], t, after) for k, t, after in glue]

    all_notes = song.notes
    pitch = _Pitch(all_notes)
    lens = sorted(n.length for n in all_notes) or [4]
    typical = max(MIN_BEATS, lens[len(lens) // 2])

    j = 0
    while j < len(new):
        if origin[j] is not None:
            j += 1
            continue
        r1 = j
        while j < len(new) and origin[j] is None:
            j += 1
        r2 = j
        while True:     # widen the run over a neighbour until its words fit in time
            left = r1 - 1 if r1 > 0 else None
            right = r2 if r2 < len(new) else None
            oi1 = origin[left] + 1 if left is not None else 0
            oi2 = origin[right] if right is not None else len(old)
            between = [n for w in old[oi1:oi2] for n in w.notes]
            l_end = placed[left][-1].end if left is not None else None
            r_start = placed[right][0].start if right is not None else None
            need = sum(len(_syllables(t)) for _, t in new[r1:r2])
            if between:
                s, e = between[0].start, between[-1].end
                if e - s < need * MIN_BEATS:            # a bit of the pauses around, if there are any
                    e = min(r_start, s + need * typical) if r_start is not None else s + need * typical
                    e = max(e, between[-1].end)
                    if e - s < need * MIN_BEATS and l_end is not None:
                        s = max(l_end, e - need * typical)
            else:
                lo = l_end if l_end is not None else max(0, (r_start or 0) - need * typical)
                hi = r_start if r_start is not None else lo + need * typical
                length = min(hi - lo, need * typical)
                same_line_left = left is not None and new[left][0] == new[r1][0]
                if same_line_left or right is None:
                    s, e = lo, lo + length
                else:
                    s, e = hi - length, hi
            if e - s >= need or (left is None and right is None):
                break
            # no room: the neighbour on the same line (else any) shares its time with the run
            if left is not None and (new[left][0] == new[r1][0] or right is None):
                r1 = left
            else:
                r2 = right + 1
            for k in (r1, r2 - 1):
                if origin[k] is not None:
                    origin[k] = None
                    kept -= 1
            while r1 > 0 and origin[r1 - 1] is None:            # a run it now touches joins it
                r1 -= 1
            while r2 < len(new) and origin[r2] is None:
                r2 += 1
        words = _spread([t for _, t in new[r1:r2]], between, (s, e), pitch)
        placed[r1:r2] = words
        j = r2

    for k, t, after in glue:
        _glue(placed[k], t, after)
    line_notes: list[list[Note]] = [[] for _ in new_lines]
    for (li, _t), notes in zip(new, placed):
        line_notes[li].extend(notes or [])
    markers = [(line.notes[0].start, m) for line in lines for m in line.markers]
    body = _build_body(line_notes, breaks, markers, duet=song.is_duet)
    changed = len(new) - kept
    removed = max(0, len(old) - kept - changed)
    return EditResult(Song(headers=dict(song.headers), body=body), kept, changed, removed,
                      sum(1 for ln in line_notes if ln))


def _build_body(line_notes: list[list[Note]], breaks: list[LineBreak], markers: list[tuple[int, PlayerMarker]],
                duet: bool) -> list:
    """Notes in order (no overlaps inside a line; none between lines unless it is a duet), a line break between
    lines (an old one where it still fits), the duet markers before the lines they belong to."""
    body: list = []
    pending = sorted(markers, key=lambda x: x[0])
    prev_end: int | None = None
    for notes in line_notes:
        if not notes:
            continue
        last = None
        for n in notes:
            floor = last.end if last is not None else (prev_end if prev_end is not None and not duet else None)
            if floor is not None and n.start < floor:
                n.length = max(1, n.end - floor)
                n.start = floor
            n.length = max(1, n.length)
            last = n
        if prev_end is not None:
            nxt = notes[0].start
            br = next((b for b in breaks if prev_end <= b.start <= nxt), None)
            body.append(LineBreak(br.start, br.end if br.end is not None and br.end <= nxt else None)
                        if br else LineBreak(min(prev_end, nxt)))
        while pending and pending[0][0] <= notes[-1].end:
            body.append(pending.pop(0)[1])
        body.extend(notes)
        prev_end = notes[-1].end
    return body


# --- timing -------------------------------------------------------------------------------------------------------

def retime(song: Song, spans: list[dict], offset_ms: int = 0) -> Song:
    """Lines moved / stretched: spans[k] = {"start": ms, "end": ms} of line k as the sync editor shows it (see
    song_lines_ms). A line given at its current time stays exactly as it is."""
    lines, breaks = parse_lines(song)
    if len(spans) != len(lines):
        raise ValueError(_("в песне {n} строк, а пришло {m} — обновите страницу", n=len(lines), m=len(spans)))
    if song.bpm <= 0:
        raise ValueError(_("в файле песни нет BPM"))
    per_ms = song.bpm * 4 / 60000

    def beat(ms: float) -> int:
        return max(0, round((ms + offset_ms - song.gap) * per_ms))

    cur = song_lines_ms(song, offset_ms)
    targets: list[list[int] | None] = []
    for line, sp, now in zip(lines, spans, cur):
        if abs(sp["start"] - now["start"]) <= 2 and abs(sp["end"] - now["end"]) <= 2:
            targets.append(None)
            continue
        ns = beat(sp["start"])
        targets.append([ns, max(beat(sp["end"]), ns + len(line.notes))])
    if not song.is_duet:   # a solo line moved onto the next one ends where that one starts
        bounds = [t if t is not None else [ln.notes[0].start, ln.notes[-1].end] for t, ln in zip(targets, lines)]
        for k in range(len(bounds) - 1):
            a, b = bounds[k], bounds[k + 1]
            if a[1] > b[0]:
                a[1] = max(a[0] + len(lines[k].notes), b[0])
                if a[1] > b[0]:
                    b[0] = a[1]
                    b[1] = max(b[1], b[0] + len(lines[k + 1].notes))
                targets[k], targets[k + 1] = a, b
    line_notes = []
    for line, t in zip(lines, targets):
        notes = [Note(n.kind, n.start, n.length, n.pitch, n.text) for n in line.notes]
        if t is not None:
            os_, oe = notes[0].start, notes[-1].end
            scale = (t[1] - t[0]) / (oe - os_) if oe > os_ else 1.0
            last_end = None
            for n in notes:
                s = t[0] + round((n.start - os_) * scale)
                e = t[0] + round((n.end - os_) * scale)
                if last_end is not None:
                    s = max(s, last_end)
                n.start, n.length = s, max(1, e - s)
                last_end = n.end
        line_notes.append(notes)
    markers = [(ln[0].start, m) for ln, line in zip(line_notes, lines) for m in line.markers]
    return Song(headers=dict(song.headers), body=_build_body(line_notes, breaks, markers, duet=song.is_duet))


# --- history ------------------------------------------------------------------------------------------------------

def backup(txt: Path, kind: str) -> Path:
    """Keep the file as it is now (before a change of `kind`: words / sync / realign) — the newest HISTORY_KEEP."""
    d = txt.parent / HISTORY_DIR
    d.mkdir(exist_ok=True)
    ms = int(time.time() * 1000)
    while True:    # two backups in one millisecond: the later one takes the next free millisecond (names keep order)
        stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(ms // 1000)) + f"{ms % 1000:03d}"
        if not list(d.glob(f"{stamp}-*.txt")):
            break
        ms += 1
    dst = d / f"{stamp}-{kind}.txt"
    shutil.copyfile(txt, dst)
    for old in sorted(d.glob("*.txt"))[:-HISTORY_KEEP]:
        old.unlink(missing_ok=True)
    return dst


def versions(txt: Path) -> list[dict]:
    """Kept versions, newest first: {"path", "when" (ISO time it was put aside), "kind"}."""
    out = []
    for p in sorted((txt.parent / HISTORY_DIR).glob("*.txt"), reverse=True):
        m = re.match(r"(\d{8}-\d{6})(\d{3})-(\w+)$", p.stem)
        if m:
            when = datetime.strptime(m.group(1), "%Y%m%d-%H%M%S").isoformat(timespec="seconds")
            out.append({"path": p, "when": when, "kind": m.group(3)})
    return out


def save(txt: Path, song: Song, kind: str) -> None:
    backup(txt, kind)
    ultrastar.save(song, txt)


def undo(txt: Path) -> dict | None:
    """Put the newest kept version back (and drop it from the history — the next undo goes one further back).
    Its notes and timing come back; the file names and title stay the current ones."""
    vs = versions(txt)
    if not vs:
        return None
    newest = vs[0]
    old = ultrastar.load(newest["path"])
    cur = ultrastar.load(txt)
    for key in TIMING_HEADERS:
        cur.set(key, old.get(key) or None)
    cur.body = old.body
    ultrastar.save(cur, txt)
    newest["path"].unlink(missing_ok=True)
    return newest
