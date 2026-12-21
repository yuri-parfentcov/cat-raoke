"""Standalone helper, executed with UltraSinger's Python (it has whisperx / faster-whisper / pyhyphen):
force-align KNOWN lyrics to a vocal track and split the words into timed syllables.

usage: python align_lyrics_helper.py <request.json> <result.json>

request:  {"audio": "vocals.wav", "language": "ru", "whisper": "small",
           "lines": [{"text": "Несколько раз слышала я", "start": null, "end": null}, ...]}   (ms, optional)
result:   {"lines": [{"text", "start", "end", "words": [{"text","start","end"}], "syllables": [{"text","start","end"}]}],
           "anchored": N, "interpolated": M}

Steps: (1) if lines lack timing, transcribe with faster-whisper (word timestamps) and anchor the lyric words to the
transcript with a monotonic sequence match; (2) give every line a time window (anchored, else interpolated);
(3) align the whole lyric over the whole track: each line's window becomes its span there (ctc_line_spans);
(4) whisperx.align each line's text inside its window (char-level); (5) syllabify words (pyhyphen, vowel fallback).
"""
from __future__ import annotations

import difflib
import json
import re
import sys
import warnings
from itertools import combinations
from math import comb
from pathlib import Path

# pyannote (loaded by whisperx) warns on import that torchcodec cannot decode audio files, with five tracebacks;
# the audio reaches it decoded by ffmpeg, already in memory, so the warning only buries the job log
warnings.filterwarnings("ignore", message=r"\s*torchcodec is not installed correctly")

VOWELS = "аеёиоуыэюяaeiouyáéíóúàèìòùâêîôûäëïöüåæøœ"
MIN_SYL_MS = 60
LRC_TOL_S = 3.0  # a transcript anchor further than this from the (shifted) LRC line time is a mismatch


def norm_word(w: str) -> str:
    return re.sub(r"[^0-9a-zà-ÿа-яё]+", "", w.lower().replace("ё", "е"))


def log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


# ---------------------------------------------------------------------------------------------
def transcribe_words(audio, language: str, size: str, model_a, meta) -> list[tuple[str, float, float]]:
    import whisperx

    model = whisperx.load_model(size, device="cpu", compute_type="int8", language=language or None)
    result = model.transcribe(audio, batch_size=8, language=language or None)
    aligned = whisperx.align(result["segments"], model_a, meta, audio, "cpu", return_char_alignments=False)
    words: list[tuple[str, float, float]] = []
    for seg in aligned["segments"]:
        for w in seg.get("words") or []:
            n = norm_word(w.get("word", ""))
            if n and w.get("start") is not None:
                words.append((n, float(w["start"]), float(w["end"])))
    return words


VAD_MIN = 0.1      # the voice detector's score (max over ±VAD_SPREAD_S) above which a frame is voice
VAD_SPREAD_S = 0.5
VAD_LOUD_DB = 20.0  # with the detector: voice is also at most this much below the loudest frame (quiet backing vocals)
LOUD_ONLY = 0.25    # without it: frames louder than this share of the peak RMS


def voice_scores(audio, frame_s: float = 0.1) -> list[float] | None:
    """How much each frame sounds like a voice: whisperx's pyannote voice-activity model, max over ±VAD_SPREAD_S.
    Loudness alone is not enough: a separated vocal track can keep the bass, a synth riff or the drums («Белая
    улыбка» 2026-12-19: as loud in the 20-second instrumental break as in the verses). None if the model is missing."""
    try:
        import numpy as np
        import torch
        from whisperx.vads.pyannote import load_vad_model

        seg = load_vad_model("cpu")({"waveform": torch.from_numpy(audio).unsqueeze(0), "sample_rate": 16000})
    except Exception as e:  # noqa: BLE001
        log(f"voice detector unavailable ({e}); voice by loudness")
        return None
    d = np.asarray(seg.data, dtype=float)
    d = d.max(axis=-1) if d.ndim > 1 else d
    sw = seg.sliding_window
    frames = int(len(audio) / 16000 / frame_s)
    acc, cnt = np.zeros(frames), np.zeros(frames)
    for i, v in enumerate(d):
        k = int((sw.start + i * sw.step + sw.duration / 2) / frame_s)
        if 0 <= k < frames:
            acc[k] += v
            cnt[k] += 1
    score = np.where(cnt > 0, acc / np.maximum(cnt, 1), 0.0)
    r = round(VAD_SPREAD_S / frame_s)
    return [float(score[max(0, k - r):k + r + 1].max()) for k in range(frames)]


def voiced_mask(audio, trans: list[tuple[str, float, float]] | None = None, sr: int = 16000,
                frame_s: float = 0.1, vad: list[float] | None = None) -> list[bool]:
    """Frames with singing: where the transcript has words (±0.3 s), plus frames the voice detector (voice_scores)
    hears a voice in and that are not much quieter than the loudest; without the detector, frames louder than
    LOUD_ONLY of the peak."""
    import numpy as np

    n = int(sr * frame_s)
    frames = len(audio) // n
    rms = np.array([np.sqrt(np.mean(audio[i * n:(i + 1) * n] ** 2)) for i in range(frames)])
    peak = float(rms.max()) if frames else 0.0
    if vad:
        thr = peak * 10 ** (-VAD_LOUD_DB / 20)
        mask = [bool(v > thr) and k < len(vad) and vad[k] > VAD_MIN for k, v in enumerate(rms)]
    else:
        mask = [bool(v > peak * LOUD_ONLY) for v in rms]
    for _, s0, e0 in trans or []:
        for f in range(max(0, int((s0 - 0.3) / frame_s)), min(frames, int((e0 + 0.3) / frame_s) + 1)):
            mask[f] = True
    return mask


def word_sim(a: str, b: str) -> float:
    if not b:
        return 0.0  # a slot (voice Whisper wrote no words for): the lyric word may be sung there
    if a == b:
        return 2.0
    if len(a) >= 4 and len(b) >= 4 and difflib.SequenceMatcher(None, a, b).ratio() >= 0.75:
        return 1.0
    return -1.0


def align_words(lyric: list[str], trans: list[str]) -> list[int | None]:
    """Needleman–Wunsch: every lyric word gets a transcript word or None, in order. Transcript words before
    the first / after the last lyric word are free (the song may have intros, ad-libs or extra choruses).
    An empty transcript entry is a slot (see hole_slots): free to skip, a lyric word placed there is not anchored."""
    m, n = len(lyric), len(trans)
    GAP_T, GAP_L = -0.4, -0.7  # skip a transcript word / skip a lyric word
    NEG = float("-inf")
    dp = [[NEG] * (n + 1) for _ in range(m + 1)]
    bt = [[0] * (n + 1) for _ in range(m + 1)]  # 1 diag, 2 up (skip lyric), 3 left (skip transcript)
    for j in range(n + 1):
        dp[0][j] = 0.0
    for i in range(1, m + 1):
        dp[i][0] = dp[i - 1][0] + GAP_L
        bt[i][0] = 2
        li = lyric[i - 1]
        for j in range(1, n + 1):
            tj = trans[j - 1]
            best, arg = dp[i - 1][j - 1] + word_sim(li, tj), 1
            up = dp[i - 1][j] + GAP_L
            if up > best:
                best, arg = up, 2
            left = dp[i][j - 1] + (GAP_T if tj else 0.0)
            if left > best:
                best, arg = left, 3
            dp[i][j] = best
            bt[i][j] = arg
    j = max(range(n + 1), key=lambda k: dp[m][k])
    i = m
    out: list[int | None] = [None] * m
    while i > 0:
        a = bt[i][j]
        if a == 1:
            if word_sim(lyric[i - 1], trans[j - 1]) > 0:
                out[i - 1] = j - 1
            i, j = i - 1, j - 1
        elif a == 2:
            i -= 1
        else:
            j -= 1
    return out


HALLU_RUN = 5     # a "word" with one letter this many times in a row is a Whisper loop («бррррр…» over half a minute)
WORD_MAX_S = 4.0  # a transcript word is never longer than this: the word before such a loop is stretched over it too
HOLE_MIN_S = 3.0  # this long without transcript words, yet sung → Whisper lost the words there
SLOT_S = 0.4      # one slot per this much voice in such a hole


PILED_RUN = 6     # this many words starting within PILED_S cannot have been sung so (9 words a second): the word
PILED_S = 0.65    # alignment piled a segment's words up («Self Control»: 18 words in 1.7 s) — their times are wrong


def clean_transcript(trans: list[tuple[str, float, float]]) -> list[tuple[str, float, float]]:
    """Drop Whisper's loop "words", words whose times were piled up, and cut words stretched over a passage it lost
    («Чао, бамбино» 2026-12-13: «you» 147.6–158.0 s, then «бррр…» 158–177 s — the whole third chorus missing)."""
    loop = re.compile(r"(\w)\1{%d,}" % (HALLU_RUN - 1))
    words = [(w, s, min(e, s + WORD_MAX_S)) for w, s, e in trans if not loop.search(w)]
    piled: set[int] = set()
    for a in range(len(words) - PILED_RUN + 1):
        if words[a + PILED_RUN - 1][1] - words[a][1] <= PILED_S:
            piled.update(range(a, a + PILED_RUN))
    return [w for k, w in enumerate(words) if k not in piled]


def transcript_holes(trans: list[tuple[str, float, float]], voiced: list[bool],
                     frame_s: float = 0.1) -> list[tuple[float, float, float]]:
    """Stretches of HOLE_MIN_S or longer with no transcript word (±0.3 s) → (start, end, seconds of voice in it)."""
    total = len(voiced) * frame_s
    edges = [(-1.0, 0.0)] + sorted((max(0.0, s - 0.3), e + 0.3) for _, s, e in trans) + [(total, total + 1.0)]
    holes = []
    reach = edges[0][1]
    for s, e in edges[1:]:
        if s - reach >= HOLE_MIN_S:
            voice = frame_s * sum(1 for f in range(int(reach / frame_s), min(len(voiced), int(s / frame_s))) if voiced[f])
            holes.append((reach, s, voice))
        reach = max(reach, e)
    return holes


def hole_slots(holes: list[tuple[float, float, float]], voiced: list[bool], frame_s: float = 0.1) -> list[float]:
    """One slot per SLOT_S of voice inside the holes. A lyric word Whisper did not hear may take a slot instead of being
    skipped: then a passage Whisper lost does not pull its lines onto a later repeat of the same words (the chorus)."""
    slots: list[float] = []
    step = max(1, round(SLOT_S / frame_s))
    for s, e, _ in holes:
        n = 0
        for f in range(int(s / frame_s), min(len(voiced), int(e / frame_s))):
            if voiced[f]:
                if n % step == 0:
                    slots.append(f * frame_s)
                n += 1
    return slots


REPEAT_SPLIT_S = 1.5  # transcript words of a repeated line further apart than this are two of its repeats
REPEAT_WORD_S = 1.5   # a word's length counted for a repeat's span (Whisper stretches the last word over a pause)
REPEAT_FIT_S = 1.5    # a repeat may start this far off the steady pace of the others (or 20 % of the pace)
REPEAT_VOICED = 0.3   # a missing repeat goes where at least this share of its time is voiced
REPEAT_SURE = 0.6     # … and if this share is, its window is the voice there: the stretch of voice around that
REPEAT_REACH = 0.4    # time, up to this share of the pace either way (Whisper's word times run late on singing)
REPEAT_GAP_S = 0.3    # a pause this short inside that stretch is still the same line
REPEAT_WAYS = 5000    # more ways than this to give the heard repeats their lines (a long «la la la» outro): left as is


def line_key(text: str) -> str:
    return " ".join(n for n in (norm_word(w) for w in text.split()) if n)


def repeat_runs(lines: list[dict]) -> list[tuple[int, int]]:
    """Runs of the same line written several times in a row (a chorus line, an outro) → [(first, after last)]."""
    runs, i = [], 0
    while i < len(lines):
        key, j = line_key(lines[i]["text"]), i + 1
        while j < len(lines) and line_key(lines[j]["text"]) == key:
            j += 1
        if key and j - i >= 2:
            runs.append((i, j))
        i = j
    return runs


def fix_repeats(lines: list[dict], hits: dict[int, list[tuple[float, float, bool, bool]]], voiced: list[bool],
                frame_s: float = 0.1) -> dict[int, list[tuple[float, float, bool, bool]]]:
    """A line sung N times, Whisper heard fewer: the word match gives the heard repeats to the first lines of the run
    («Белая улыбка» 2026-12-19: heard 2nd–4th «И мятный холодок во рту» → lines 1–3, the 4th line onto the instrumental
    break after them, the 1st one missing before them). Repeats come at a steady pace, so each way of giving the heard
    ones their lines puts the missing ones at a time — the way that puts them on voice wins; ties keep the match's.
    A missing line whose time is clearly voiced gets that time as its window (a hit that is not a heard word); the
    rest stay unanchored, to be placed by their text (place_runs) between the right neighbours."""
    def voice(t0: float, t1: float) -> float:
        fs = range(max(0, int(t0 / frame_s)), min(len(voiced), int(t1 / frame_s)))
        return sum(1 for f in fs if voiced[f]) / max(1, len(fs))

    for r0, r1 in repeat_runs(lines):
        m = r1 - r0
        words = sorted((h, k) for k in range(r0, r1) for h in hits.get(k, []) if h[3])
        if not words:
            continue
        inst: list[list] = []  # [start, end, its word hits, the lines they went to]
        for h, k in words:
            e = min(h[1], h[0] + REPEAT_WORD_S)
            if inst and h[0] - inst[-1][1] <= REPEAT_SPLIT_S:
                inst[-1][1] = max(inst[-1][1], e)
                inst[-1][2].append(h)
                inst[-1][3].append(k)
            else:
                inst.append([h[0], e, [h], [k]])
        if not 2 <= len(inst) < m or comb(m, len(inst)) > REPEAT_WAYS:
            continue
        starts = [x[0] for x in inst]
        dur = sorted(x[1] - x[0] for x in inst)[len(inst) // 2]
        cur = tuple(max(set(x[3]), key=x[3].count) - r0 for x in inst)
        before = [e for k in range(r0) for _, e, _, real in hits.get(k, []) if real]
        after = [s for k in range(r1, len(lines)) for s, _, _, real in hits.get(k, []) if real]
        lo, hi = max(before, default=0.0), min(after, default=len(voiced) * frame_s)
        best, best_score = None, -1.0
        for pos in combinations(range(m), len(inst)):
            # the steady pace through the heard repeats at these positions (least squares)
            mq, ms = sum(pos) / len(pos), sum(starts) / len(starts)
            var = sum((q - mq) ** 2 for q in pos)
            pace = sum((q - mq) * (t - ms) for q, t in zip(pos, starts)) / var
            at = lambda q: ms + (q - mq) * pace  # noqa: E731
            if pace < dur or any(abs(at(q) - t) > max(REPEAT_FIT_S, 0.2 * pace) for q, t in zip(pos, starts)):
                continue
            missing = [q for q in range(m) if q not in pos]
            if any(at(q) < lo - 0.5 or at(q) + dur > hi + 0.5 for q in missing):
                continue
            score = sum(voice(at(q), at(q) + dur) for q in missing) / len(missing)
            if score > best_score + 1e-9 or (abs(score - best_score) <= 1e-9 and pos == cur):
                best, best_score, ms_best, mq_best, pace_best = pos, score, ms, mq, pace
        if best is None or best_score < REPEAT_VOICED:
            continue
        if best != cur:
            for k in range(r0, r1):
                hits.pop(k, None)
            for q, x in zip(best, inst):
                hits[r0 + q] = x[2]
            log(f"lines {r0 + 1}..{r1} sung {m} times, {len(inst)} heard: they are repeats "
                f"{', '.join(str(q + 1) for q in best)} (by their pace, {dur:.1f} s every {pace_best:.1f} s)")
        for q in range(m):
            t0 = ms_best + (q - mq_best) * pace_best
            if q not in best and voice(t0, t0 + dur) >= REPEAT_SURE:
                a, b = voice_around(voiced, t0, t0 + dur, REPEAT_REACH * pace_best, max(lo, t0 - pace_best / 2),
                                    min(hi, t0 + pace_best / 2), frame_s)
                hits[r0 + q] = [(a, b, True, False)]
                log(f"line {r0 + q + 1}: the repeat Whisper did not hear, {a:.1f}–{b:.1f} s by the pace of the others")
    return hits


def voice_around(voiced: list[bool], t0: float, t1: float, reach: float, lo: float, hi: float,
                 frame_s: float = 0.1) -> tuple[float, float]:
    """The stretch of voice that t0…t1 falls on (pauses up to REPEAT_GAP_S inside), at most `reach` beyond it either
    way and within lo…hi."""
    gap = round(REPEAT_GAP_S / frame_s)
    f0, f1 = int(t0 / frame_s), int(t1 / frame_s)
    lo_f, hi_f = max(0, int(max(lo, t0 - reach) / frame_s)), min(len(voiced), int(min(hi, t1 + reach) / frame_s))
    on = [f for f in range(max(f0, lo_f), min(f1, hi_f)) if voiced[f]]
    if not on:
        return t0, t1
    a, b = on[0], on[-1]
    while a - 1 >= lo_f and any(voiced[f] for f in range(max(lo_f, a - 1 - gap), a)):
        a -= 1
    while b + 1 < hi_f and any(voiced[f] for f in range(b + 1, min(hi_f, b + 2 + gap))):
        b += 1
    while a < b and not voiced[a]:
        a += 1
    while b > a and not voiced[b]:
        b -= 1
    return a * frame_s, (b + 1) * frame_s


def anchor_lines(lines: list[dict], trans: list[tuple[str, float, float]],
                 slots: list[float] | None = None,
                 voiced: list[bool] | None = None) -> tuple[list[tuple[float, float] | None], int]:
    """Match lyric words to transcript words in order → (start, end) window per line where anchored.
    slots: times inside passages Whisper lost (hole_slots) where lyric words may go unanchored.
    voiced: voice per 0.1 s (voiced_mask) — with it, the repeats of a line written several times are checked
    (fix_repeats)."""
    lyric_words: list[tuple[int, str]] = []  # (line index, normalized word)
    for li, line in enumerate(lines):
        for w in line["text"].split():
            n = norm_word(w)
            if n:
                lyric_words.append((li, n))
    if slots:
        trans = sorted(list(trans) + [("", t, t) for t in slots], key=lambda x: x[1])
    match = align_words([w for _, w in lyric_words], [w for w, _, _ in trans])
    hits: dict[int, list[tuple[float, float, bool, bool]]] = {}  # line → (start, end, exact, a heard word: not a slot)
    for (li, w), mj in zip(lyric_words, match):
        if mj is not None:
            tw, s, e = trans[mj]
            hits.setdefault(li, []).append((s, e, tw == w, bool(tw)))
    if voiced:
        hits = fix_repeats(lines, hits, voiced)
    windows: list[tuple[float, float] | None] = []
    for li in range(len(lines)):
        h = hits.get(li) or []
        exact = sum(1 for _, _, ok, _ in h if ok)
        if not (exact >= 1 or len(h) >= 2):
            windows.append(None)
            continue
        # a line is sung in a few seconds: drop anchor words far from the others (hallucinated repeats
        # in a quiet intro, e.g. "несколько" heard 25 s before the real verse)
        limit = max(4.0, 0.5 * len(lines[li]["text"]))
        h = sorted(h)
        while len(h) > 1 and h[-1][1] - h[0][0] > limit:
            mid = h[len(h) // 2][0]
            h.pop(-1 if abs(h[-1][0] - mid) >= abs(h[0][0] - mid) else 0)
        windows.append((min(x[0] for x in h), max(x[1] for x in h)))
    return windows, sum(1 for w in windows if w)


LRC_CHECK_AGREE = 0.75  # an LRC marked "check" (made for a recording of another length) is kept only if at least
LRC_CHECK_MIN = 8       # this share of at least this many transcript-anchored lines agree with it
LRC_LOCAL_N = 7         # an LRC line is shifted by the median offset of this many nearest agreeing anchors


def apply_lrc(lines: list[dict], raw: list[tuple[float, float] | None],
              total: float) -> tuple[list[tuple[float, float] | None], int]:
    """Synced lyrics (line times in ms) + the transcript anchors → line windows.

    The LRC was made for some recording; here it may be another take or edit → shift it by the median anchor offset
    and use it only if the anchors agree with it. Then every line gets its LRC time (shifted locally): the transcript
    misses words and ties repeated chorus lines to the wrong repetition, the LRC was timed by a person.
    Lines marked "check" — an LRC of a recording of another length, often only a longer intro or fade-out — need a
    stronger agreement, otherwise the timing is dropped. Lines the LRC puts at or past the end of this audio (its
    recording goes on longer) keep only their anchor, if any: they are placed after the last sung line.
    → (windows, number of lines with a window)."""
    check = any(l.get("check") for l in lines)
    # a line's LRC "end" is the next line's start → before an instrumental break it would span the whole break
    lrc = [(l["start"] / 1000.0, min((l["end"] / 1000.0) if l.get("end") else total, l["start"] / 1000.0 + 10.0))
           for l in lines]
    diffs = sorted(w[0] - t[0] for w, t in zip(raw, lrc) if w is not None)
    shift = diffs[len(diffs) // 2] if diffs else 0.0
    spread = (diffs[int(len(diffs) * 0.9)] - diffs[int(len(diffs) * 0.1)]) if len(diffs) >= 5 else 0.0
    agree = sum(1 for w, t in zip(raw, lrc) if w is not None and abs(w[0] - t[0] - shift) <= LRC_TOL_S)
    log(f"synced lyrics{' (another length: checked)' if check else ''}: anchors put them {shift:+.2f} s relative "
        f"to the LRC (spread {spread:.2f} s, {agree}/{len(diffs)} within {LRC_TOL_S:g} s)")
    if check:
        ok = len(diffs) >= LRC_CHECK_MIN and agree >= LRC_CHECK_AGREE * len(diffs)
    else:
        ok = spread <= 1.5 or (bool(diffs) and agree >= 0.6 * len(diffs))
    if not ok:
        if check:
            log("synced lyrics: the transcript does not confirm the LRC timing → dropped")
        elif not any(raw):
            return [(s, e) for s, e in lrc], len(lines)
        return raw, sum(1 for w in raw if w)
    # The LRC's line times, each shifted by the median offset of the nearest agreeing anchors (follows a take that
    # drifts a little). A line's own anchor is not used for its window: it covers only the words Whisper matched, and
    # in a repeated chorus some of them belong to the next repetition — «Чао, бамбино» (2026-12-13): a start that
    # agreed, an end 3 s late, the next line squeezed; or the first word missed and the line 1.8 s late.
    agreeing = [(k, w[0] - t[0]) for k, (w, t) in enumerate(zip(raw, lrc))
                if w is not None and abs(w[0] - t[0] - shift) <= LRC_TOL_S]

    def local_shift(k: int) -> float:
        near = sorted(d for _, d in sorted(agreeing, key=lambda a: abs(a[0] - k))[:LRC_LOCAL_N])
        return near[len(near) // 2] if near else shift

    out: list[tuple[float, float] | None] = []
    fixed = past = 0
    for k, (w, (s, e)) in enumerate(zip(raw, lrc)):
        sh = local_shift(k)
        contradicts = w is not None and abs(w[0] - s - shift) > LRC_TOL_S
        if s + sh >= total - 0.5:
            past += 1
            out.append(None if contradicts else w)
            continue
        fixed += contradicts
        out.append((max(0.0, s + sh), min(total, e + sh)))
    if fixed:
        log(f"synced lyrics: {fixed} anchors contradicted the LRC by > {LRC_TOL_S:g} s")
    if past:
        log(f"synced lyrics: {past} lines are past the end of this audio in the LRC → placed after the last sung line")
    return out, sum(1 for w in out if w)


SEC_PER_CHAR = 0.28  # rough singing pace used when a line has no anchors
EDGE_GAP_S = 3.0     # lines before the first / after the last anchor stop at this long a stretch without voice: the
                     # last line is not sung across a 20-second outro (that pace is twice too slow for some songs)


def fill_windows(lines: list[dict], windows: list[tuple[float, float] | None], total: float,
                 voiced: list[bool] | None = None, frame_s: float = 0.1, pad: bool = True) -> list[tuple[float, float]]:
    """Give unanchored lines a window between their anchored neighbours: only over voiced time, sized by text
    length (≈0.28 s/char), packed towards the neighbour they follow — never stretched over long gaps.
    pad=False: the windows as placed, without pad_windows."""
    n = len(lines)
    out: list[tuple[float, float] | None] = list(windows)
    nframes = int(total / frame_s)
    voiced = voiced or [True] * nframes

    def voiced_span(t0: float, need: float, forward: bool = True, stop_s: float | None = None) -> tuple[float, float]:
        """Walk from t0 over voiced frames until `need` seconds of voice are covered — with stop_s, or until a stretch
        that long without voice follows some."""
        got, f, quiet = 0.0, int(t0 / frame_s), 0
        step = 1 if forward else -1
        start = end = t0
        while 0 <= f < nframes and got < need:
            if voiced[f]:
                got += frame_s
                quiet = 0
                if forward:
                    end = (f + 1) * frame_s
                else:
                    start = f * frame_s
            else:
                quiet += 1
                if stop_s and got > 0 and quiet * frame_s >= stop_s:
                    break
            f += step
        return (start, end) if forward else (start, t0)

    i = 0
    while i < n:
        if out[i] is not None:
            i += 1
            continue
        j = i
        while j < n and out[j] is None:
            j += 1
        left = out[i - 1][1] if i > 0 else 0.0
        right = out[j][0] if j < n else total
        need = [max(0.8, len(lines[k]["text"]) * SEC_PER_CHAR) for k in range(i, j)]
        if j < n and i > 0:
            # between two anchors: share the voiced time in that gap proportionally
            avail = sum(frame_s for f in range(int(left / frame_s), min(nframes, int(right / frame_s))) if voiced[f])
            scale = min(1.0, avail / max(0.1, sum(need)))
            t = left
            for k, d in zip(range(i, j), need):
                s_, e_ = voiced_span(t, d * scale)
                out[k] = (s_, min(e_, right))
                t = out[k][1]
        elif j < n:
            # leading lines: pack them right before the first anchor, walking backwards over voiced audio
            t = right
            for k, d in reversed(list(zip(range(i, j), need))):
                s_, e_ = voiced_span(t, d, forward=False, stop_s=EDGE_GAP_S)
                out[k] = (max(0.0, s_), t)
                t = out[k][0]
        else:
            # trailing lines: pack them right after the last anchor
            t = left
            for k, d in zip(range(i, j), need):
                s_, e_ = voiced_span(t, d, stop_s=EDGE_GAP_S)
                out[k] = (t, max(e_, t + 0.5))
                t = out[k][1]
        i = j
    return pad_windows(out, total) if pad else out  # type: ignore[arg-type]


def pad_windows(out: list[tuple[float, float]], total: float) -> list[tuple[float, float]]:
    """Pad a little for words the transcript missed at the edges, but never past the midpoint to a neighbour:
    audio of the next phrase inside the window makes CTC pile the last syllables up at the window end."""
    n = len(out)
    final: list[tuple[float, float]] = []
    for k, (s, e) in enumerate(out):
        s2 = max(0.0, s - 0.35)
        e2 = min(total, e + 0.35)
        if k > 0:
            s2 = max(s2, (out[k - 1][1] + s) / 2)
        if k + 1 < n:
            e2 = min(e2, (e + out[k + 1][0]) / 2)
        if e2 - s2 < 0.4:
            e2 = min(total, s2 + 0.4)
        final.append((s2, e2))
    return final


CTC_CHUNK_S = 30.0  # the alignment model hears a long gap in pieces of this length (memory)
RUN_MIN_SHARE = 0.3  # a run placed into less than this share of the time its text needs (or of the gap) piled up


def blank_id(meta) -> int:
    return next((code for ch, code in meta["dictionary"].items() if ch in ("[pad]", "<pad>")), 0)


def log_probs(audio, t0: float, t1: float, model_a, meta):
    """The alignment model's log-probabilities over audio t0…t1 (frames × characters), run in CTC_CHUNK_S pieces,
    so a whole song does not need gigabytes."""
    import torch

    wave = torch.from_numpy(audio[int(t0 * 16000):int(t1 * 16000)]).unsqueeze(0)
    step = int(CTC_CHUNK_S * 16000)
    parts = []
    with torch.inference_mode():
        for a in range(0, wave.shape[1], step):
            piece = wave[:, a:a + step]
            if piece.shape[1] < 400:
                piece = torch.nn.functional.pad(piece, (0, 400 - piece.shape[1]))
            em = model_a(piece)[0] if meta["type"] == "torchaudio" else model_a(piece).logits
            parts.append(torch.log_softmax(em, dim=-1)[0])
    return torch.cat(parts)


def ctc_chars(text: str, t0: float, t1: float, audio, model_a, meta) -> list[tuple[float, float] | None]:
    """Forced alignment of `text` over audio t0…t1 (whisperx's trellis over log_probs) → (start, end) of every
    non-space character, None where unknown."""
    from whisperx.alignment import backtrack_beam, get_trellis, merge_repeats

    dictionary = meta["dictionary"]
    blank = blank_id(meta)
    body = text.strip()
    clean = ["|" if ch == " " else (ch if ch in dictionary else "*") for ch in body.lower()]
    tokens = [dictionary.get(c, -1) for c in clean]
    emission = log_probs(audio, t0, t1, model_a, meta)
    if emission.size(0) <= len(tokens):
        return [None] * sum(1 for ch in body if ch != " ")
    trellis = get_trellis(emission, tokens, blank)
    path = backtrack_beam(trellis, emission, tokens, blank, beam_width=2)
    if path is None:
        return [None] * sum(1 for ch in body if ch != " ")
    segs = merge_repeats(path, "".join(clean))
    ratio = (t1 - t0) / (trellis.size(0) - 1)
    return [(t0 + sg.start * ratio, t0 + sg.end * ratio) if ch != "*" else None
            for ch, sg in zip(clean, segs) if ch != "|"]


def place_runs(lines: list[dict], raw: list[tuple[float, float] | None], windows: list[tuple[float, float]],
               audio, model_a, meta) -> tuple[list[tuple[float, float]], int]:
    """Lines without anchors between two anchored ones were only spread by text length (fill_windows). When Whisper
    lost a whole passage — a repeated chorus — that guess is many seconds off, so the run's text is force-aligned as
    one piece over the whole gap and each line gets the span of its characters. → (windows, lines placed)."""
    out = list(windows)
    placed = 0
    n = len(lines)
    i = 0
    while i < n:
        if raw[i] is not None:
            i += 1
            continue
        j = i
        while j < n and raw[j] is None:
            j += 1
        if i > 0 and j < n and raw[j][0] - raw[i - 1][1] > 0.5:  # type: ignore[index]
            lo, hi = raw[i - 1][1], raw[j][0]  # type: ignore[index]
            try:
                times = ctc_chars(" ".join(lines[k]["text"] for k in range(i, j)), lo, hi, audio, model_a, meta)
            except Exception as e:  # noqa: BLE001
                log(f"run {i}..{j - 1}: alignment failed ({e}); keeping the spread")
                times = []
            pos = 0
            spans: list[tuple[float, float] | None] = []
            for k in range(i, j):
                cnt = sum(1 for ch in lines[k]["text"] if ch != " ")
                timed = [t for t in times[pos:pos + cnt] if t is not None]
                pos += cnt
                # a line squeezed into a few frames was not found (CTC piled it up): keep the spread for it
                ok = timed and timed[-1][1] - timed[0][0] >= 0.04 * cnt
                spans.append((timed[0][0], timed[-1][1]) if ok else None)
            found = [s for s in spans if s]
            need = sum(max(0.8, len(lines[k]["text"]) * SEC_PER_CHAR) for k in range(i, j))
            if found and found[-1][1] - found[0][0] < RUN_MIN_SHARE * min(need, hi - lo):
                # «Hijo de la luna»: «Ah / Ah / Hijo de la luna» put into one second of a 20-second gap
                log(f"lines {i}..{j - 1}: the alignment piled them up into {found[-1][1] - found[0][0]:.1f} s; "
                    f"keeping the spread")
                found = []
            if found and len(found) * 2 >= len(spans):
                # the few lines CTC could not find: between the found ones, by text length
                a = 0
                while a < len(spans):
                    if spans[a] is not None:
                        a += 1
                        continue
                    b = a
                    while b < len(spans) and spans[b] is None:
                        b += 1
                    left = spans[a - 1][1] if a > 0 else lo  # type: ignore[index]
                    right = spans[b][0] if b < len(spans) else hi  # type: ignore[index]
                    sizes = [max(1, len(lines[i + c]["text"])) for c in range(a, b)]
                    t = left
                    for c, size in zip(range(a, b), sizes):
                        d = max(0.0, right - left) * size / sum(sizes)
                        spans[c] = (t, t + d)
                        t += d
                    a = b
                for k, sp in zip(range(i, j), spans):
                    out[k] = sp  # type: ignore[assignment]
                placed += j - i
                log(f"lines {i}..{j - 1} (Whisper did not hear them): placed by aligning their text over "
                    f"{lo:.1f}–{hi:.1f} s")
        i = j
    return out, placed


# ---- the whole lyric over the whole track ----------------------------------------------------
# Whisper's word times run late on singing, and on slow, held notes by seconds («Калейдоскоп» 2026-12-20: «Снег» 4 s
# long, the chorus lines 5–6 s late); every window built from them inherits that. One forced alignment of the whole
# lyric over the whole vocal track (the alignment model, Viterbi) as the line windows — 8 human-timed USDB songs,
# 503 lines (2026-12-20): median line-start error 0.33 → 0.18 s, lines off by more than 1 s 112 → 51, by more than
# 3 s 47 → 13. Worse: an outro sung with another number of repeats than written («You take my self control»): the
# lines may go to other repeats than a person would pick. Costs ~30 s per song (~90 s with the large ru model).
LINE_GAP_S = 1.5     # inside a line, characters further apart than this split it into clusters …
STRAY_SHARE = 0.25   # … and an edge cluster with at most this share of the line's characters is a stray: the first
                     # letter dragged back into the intro («All the lights…» 30 s early), the last pushed into a break
LOW_P = 0.15         # a line whose characters the model gives less than this mean probability is placed unsurely;
SHORT_LETTERS = 3    # if it is this short too («Ah», «Oh!»), it is a vocalise the model cannot find — it pulled the two
                     # «Ah» of «Hijo de la luna» onto the next line — and goes between its neighbours, over the voice


def ctc_tokens(lines: list[dict], dictionary: dict, blank: int) -> tuple[list[int], list[int]]:
    """The lyric as the alignment model's character ids, words joined by its word separator; owner = the line of
    each token (-1 for a separator). Characters the model does not know (digits, punctuation) are left out."""
    sep = dictionary.get("|")
    toks: list[int] = []
    owner: list[int] = []
    for li, line in enumerate(lines):
        for w in line["text"].lower().replace("’", "'").split():
            ids = []
            for ch in w:
                if ch not in dictionary and ch == "ё":
                    ch = "е"
                if ch in dictionary and dictionary[ch] != blank:
                    ids.append(dictionary[ch])
            if not ids:
                continue
            if toks and sep is not None:
                toks.append(sep)
                owner.append(-1)
            toks += ids
            owner += [li] * len(ids)
    return toks, owner


def line_core(chars: list[tuple[float, float, float]]) -> tuple[float, float, float] | None:
    """A line's characters (start, end, probability) → (start, end, mean probability) without stray edge clusters."""
    if not chars:
        return None
    clusters = [[chars[0]]]
    for c in chars[1:]:
        if c[0] - clusters[-1][-1][1] > LINE_GAP_S:
            clusters.append([c])
        else:
            clusters[-1].append(c)
    n = len(chars)
    while len(clusters) > 1 and len(clusters[0]) <= STRAY_SHARE * n:
        clusters.pop(0)
    while len(clusters) > 1 and len(clusters[-1]) <= STRAY_SHARE * n:
        clusters.pop()
    kept = [c for cl in clusters for c in cl]
    return kept[0][0], kept[-1][1], sum(c[2] for c in kept) / len(kept)


def ctc_line_spans(lines: list[dict], audio, model_a, meta) -> list[tuple[float, float, float] | None]:
    """Forced alignment of the whole lyric over the whole track → (start, end, mean probability) per line, None for a
    line without known characters or when the alignment cannot run."""
    import torch

    try:
        import torchaudio.functional as taf
    except Exception as e:  # noqa: BLE001
        log(f"whole-lyric alignment unavailable ({e})")
        return [None] * len(lines)
    blank = blank_id(meta)
    toks, owner = ctc_tokens(lines, meta["dictionary"], blank)
    total = len(audio) / 16000.0
    try:
        em = log_probs(audio, 0.0, total, model_a, meta)
        if not toks or em.size(0) <= len(toks):
            return [None] * len(lines)
        path, scores = taf.forced_align(em.unsqueeze(0), torch.tensor([toks], dtype=torch.int32), blank=blank)
        spans = taf.merge_tokens(path[0], scores[0].exp())
    except Exception as e:  # noqa: BLE001
        log(f"whole-lyric alignment failed ({e})")
        return [None] * len(lines)
    frame_s = total / em.size(0)
    chars: list[list[tuple[float, float, float]]] = [[] for _ in lines]
    for sp, li in zip(spans, owner):
        if li >= 0:
            chars[li].append((sp.start * frame_s, sp.end * frame_s, float(sp.score)))
    return [line_core(c) for c in chars]


def cut_at_silence(start: float, end: float, voiced: list[bool] | None, frame_s: float = 0.1) -> float:
    """The end of a line sung from start: a line is not sung across EDGE_GAP_S without voice. Where the alignment hears
    a line's words hardly at all it may spread its letters over a long silence to a stray sound — «Калейдоскоп»'s last
    line ran over a 22-s outro to 213 s, its last syllable sung there — so its span ends where such a stretch begins
    (once some voice has been sung in it)."""
    if voiced is None:
        return end
    last_voice, quiet = None, 0
    for f in range(max(0, round(start / frame_s)), min(len(voiced), round(end / frame_s))):
        if voiced[f]:
            last_voice, quiet = f, 0
        elif last_voice is not None:
            quiet += 1
            if quiet * frame_s >= EDGE_GAP_S:
                return (last_voice + 1) * frame_s
    return end


def use_ctc_spans(lines: list[dict], windows: list[tuple[float, float]],
                  spans: list[tuple[float, float, float] | None], voiced: list[bool] | None = None,
                  frame_s: float = 0.1, lrc: list[tuple[float, float] | None] | None = None,
                  ) -> tuple[list[tuple[float, float]], int]:
    """Each line's window becomes its span in the whole-lyric alignment. With synced lyrics (lrc: their windows)
    only where the span starts within LRC_TOL_S of the LRC time: a person timed those lines. A run of lines the
    alignment could not find (no span, or a short line heard unsurely) goes between its neighbours over the voiced
    frames there, by letter count; other lines left out keep their window, inside the neighbours' gap.
    → (windows, lines taken from the alignment)."""
    n = len(windows)
    out = list(windows)
    used = [False] * n
    weak = [False] * n
    for k, sp in enumerate(spans):
        if sp is None or (sp[2] < LOW_P and sum(ch.isalpha() for ch in lines[k]["text"]) <= SHORT_LETTERS):
            weak[k] = True
            continue
        if lrc is not None and (lrc[k] is None or abs(sp[0] - lrc[k][0]) > LRC_TOL_S):
            continue
        out[k] = (sp[0], max(cut_at_silence(sp[0], sp[1], voiced, frame_s), sp[0] + 0.1))
        used[k] = True
    k = 0
    while k < n:
        if used[k]:
            k += 1
            continue
        j = k
        while j < n and not used[j]:
            j += 1
        lo = out[k - 1][1] if k > 0 else 0.0
        hi = out[j][0] if j < n else float("inf")
        if lrc is None and 0 < k and j < n and hi > lo and all(weak[m] for m in range(k, j)):
            frames = [f for f in range(round(lo / frame_s), round(hi / frame_s)) if voiced is None or
                      (f < len(voiced) and voiced[f])] or [round(lo / frame_s)]
            sizes = [max(1, sum(ch.isalpha() for ch in lines[m]["text"])) for m in range(k, j)]
            starts = [frames[len(frames) * sum(sizes[:c]) // sum(sizes)] * frame_s for c in range(len(sizes))]
            ends = starts[1:] + [min(hi, (frames[-1] + 1) * frame_s)]
            for m, s, e in zip(range(k, j), starts, ends):
                out[m] = (s, max(e, s + 0.1))
        else:
            for m in range(k, j):
                s, e = max(out[m][0], lo), min(out[m][1], hi)
                if e - s < 0.4:  # squeezed out: what is left between the neighbours
                    s, e = lo, (min(hi, lo + 2.0) if hi > lo else lo + 0.4)
                out[m] = (s, e)
        k = j
    return out, sum(used)


# ---- repeats the lyric may lack ---------------------------------------------------------------
# A chorus is often one recorded take pasted in again, so the vocal track repeats itself sample for sample, while a
# lyrics site may write the chorus out once («Калейдоскоп» 2026-12-21: sung twice in a row, written once — the
# aligner stretched 4 lines over 8 sung ones, and the model, hardly hearing that singing, could not tell). Where the
# voice of one line comes back in a stretch that holds other lines (or none), the text and the recording disagree.
REPEAT_MATCH = 0.7       # a line's voice and another stretch correlate at least this well: the same take («Калейдоскоп»:
                         # 0.82–0.87; other words on the same melody 0.19–0.55, the bleed of looped instruments)
REPEAT_MIN_S = 2.0       # lines shorter than this are not compared (one sung word matches too easily) …
REPEAT_MAX_S = 6.0       # … and of a longer line only its first this many seconds
REPEAT_VOICED = 0.6      # only lines that are mostly voice: instrument bleed alone repeats exactly in looped songs
REPEAT_EVIDENCE_S = 4.0  # a finding needs at least this much matched voice
REPEAT_SAME = 0.75       # two lines whose letters agree this much are one line written twice


def same_line(a: str, b: str) -> bool:
    ka, kb = line_key(a).replace(" ", ""), line_key(b).replace(" ", "")
    return bool(ka) and (ka == kb or difflib.SequenceMatcher(None, ka, kb).ratio() >= REPEAT_SAME)


def voice_copies(audio, spans: list[tuple[float, float] | None], sr: int = 16000) -> list[tuple[int, float, float]]:
    """Where else the voice of each span sounds: (span index, start of the copy, correlation) for every stretch of
    the track whose waveform correlates with the span's at least REPEAT_MATCH (normalized cross-correlation)."""
    import numpy as np

    try:
        from scipy.fft import irfft, next_fast_len, rfft
    except ImportError:  # pragma: no cover - UltraSinger's venv has scipy
        from numpy.fft import irfft, rfft

        def next_fast_len(n: int) -> int:
            return 1 << (n - 1).bit_length()

    x = np.asarray(audio, dtype=np.float64)
    longest = max((round((b - a) * sr) for a, b in (s for s in spans if s)), default=0)
    if not longest or len(x) <= longest:
        return []
    size = next_fast_len(len(x) + longest)
    spectrum = rfft(x, size)
    energy = np.concatenate([[0.0], np.cumsum(x * x)])
    out = []
    for k, sp in enumerate(spans):
        if not sp:
            continue
        a, n = round(sp[0] * sr), round((sp[1] - sp[0]) * sr)
        seg = x[a:a + n]
        if len(seg) < n or not seg.any():
            continue
        corr = irfft(spectrum * rfft(seg[::-1], size), size)[n - 1:len(x)]
        window = np.sqrt(np.maximum(energy[n:] - energy[:-n], 0.0))
        ncc = corr / (np.linalg.norm(seg) * window + 1e-9)
        ncc[max(0, a - n):a + n] = 0.0  # itself
        cand = np.flatnonzero(ncc >= REPEAT_MATCH)
        taken: list[int] = []
        for i in cand[np.argsort(-ncc[cand])]:
            if all(abs(int(i) - j) >= n for j in taken):
                taken.append(int(i))
        out += [(k, i / sr, float(ncc[i])) for i in sorted(taken)]
    return out


def unwritten_repeats(lines: list[dict], audio, voiced: list[bool] | None, frame_s: float = 0.1,
                      sr: int = 16000) -> list[list[tuple[float, float, list[int]]]]:
    """Stretches of the voice that sound the same but hold different lines (or none): each finding is a group of such
    stretches, as (start s, end s, numbers of the lines placed there), for a person to listen to. lines: the timed
    lines (start / end in ms)."""
    spans: list[tuple[float, float] | None] = []
    for ln in lines:
        s, e = ln["start"] / 1000, ln["end"] / 1000
        e = min(e, s + REPEAT_MAX_S)
        frames = range(int(s / frame_s), int(e / frame_s))
        share = (sum(1 for f in frames if voiced is None or (f < len(voiced) and voiced[f])) / len(frames)
                 if len(frames) else 0.0)
        spans.append((s, e) if e - s >= REPEAT_MIN_S and share >= REPEAT_VOICED else None)

    def placed(t0: float, t1: float) -> int | None:
        """The line placed over most of t0…t1 (at least 30 % of it), if any."""
        best, k = 0.3 * (t1 - t0), None
        for j, ln in enumerate(lines):
            ov = min(t1, ln["end"] / 1000) - max(t0, ln["start"] / 1000)
            if ov > best:
                best, k = ov, j
        return k

    # conflicts: a line's voice again where another line (or none) is placed → (line, shift to the copy)
    conflicts = []
    for k, t, _score in voice_copies(audio, spans, sr):
        s, e = spans[k]  # type: ignore[misc]
        j = placed(t, t + e - s)
        if j is None or not same_line(lines[j]["text"], lines[k]["text"]):
            conflicts.append((k, t - s))
    # blocks: lines next to each other whose voice comes back at the same shift → (stretch, its copy, seconds)
    blocks: list[tuple[tuple[float, float], tuple[float, float], float]] = []
    conflicts.sort(key=lambda c: c[1])
    same_shift: list[list[tuple[int, float]]] = []
    for c in conflicts:
        if same_shift and c[1] - same_shift[-1][-1][1] <= 0.6:
            same_shift[-1].append(c)
        else:
            same_shift.append([c])
    for cl in same_shift:
        cl.sort()
        runs = [[cl[0]]]
        for c in cl[1:]:
            if c[0] - runs[-1][-1][0] <= 2:
                runs[-1].append(c)
            else:
                runs.append([c])
        for run in runs:
            ks = [c[0] for c in run]
            shift = sum(c[1] for c in run) / len(run)
            a, b = min(spans[k][0] for k in ks), max(spans[k][1] for k in ks)  # type: ignore[index]
            got = sum(spans[k][1] - spans[k][0] for k in ks)  # type: ignore[index]
            blocks.append(((a, b), (a + shift, b + shift), got))
    # stretches: blocks and copies that overlap by half are one stretch; findings: stretches linked by blocks
    stretches: list[list[float]] = []

    def node(t0: float, t1: float) -> int:
        for n, st in enumerate(stretches):
            if min(t1, st[1]) - max(t0, st[0]) > 0.5 * min(t1 - t0, st[1] - st[0]):
                st[0], st[1] = min(st[0], t0), max(st[1], t1)
                return n
        stretches.append([t0, t1])
        return len(stretches) - 1

    edges = [(node(*src), node(*dst), got) for src, dst, got in blocks]
    parent = list(range(len(stretches)))

    def root(n: int) -> int:
        while parent[n] != n:
            parent[n] = parent[parent[n]]
            n = parent[n]
        return n

    for a, b, _got in edges:
        parent[root(a)] = root(b)
    found = []
    for r in sorted({root(a) for a, _b, _g in edges}):
        if sum(g for a, _b, g in edges if root(a) == r) < REPEAT_EVIDENCE_S:
            continue
        group = []
        for n in sorted((n for n in range(len(stretches)) if root(n) == r), key=lambda m: stretches[m][0]):
            t0, t1 = stretches[n]
            there = [j + 1 for j, ln in enumerate(lines)
                     if min(t1, ln["end"] / 1000) - max(t0, ln["start"] / 1000) > 0.3 * min(t1 - t0, 1.5)]
            group.append((round(t0, 1), round(t1, 1), there))
        found.append(group)
    return found


# ---------------------------------------------------------------------------------------------
_hyph = {}


def syllables(word: str, lang: str) -> list[str]:
    """pyhyphen syllables for the language (dictionary installed on demand), else vowel-based split."""
    core = word.strip()
    if not core:
        return [word]
    try:
        h = _hyph.get(lang)
        if h is None:
            from hyphen import Hyphenator, dictools

            installed = dictools.list_installed()
            key = next((k for k in installed if k.split("_")[0] == lang), None)
            if key is None:
                cand = next((k for k in dictools.LANGUAGES if k.split("_")[0] == lang), None)
                if cand:
                    dictools.install(cand)
                    key = cand
            h = Hyphenator(key) if key else False
            _hyph[lang] = h
        if h:
            parts = _merge_hyphens(h.syllables(re.sub(r"[^\w'-]", "", core)))
            if parts and "".join(parts) == re.sub(r"[^\w'-]", "", core):
                return _reattach(core, parts)
    except Exception as e:  # noqa: BLE001
        log(f"hyphenator unavailable for {lang}: {e}")
        _hyph[lang] = False
    return _reattach(core, _merge_hyphens(vowel_split(re.sub(r"[^\w'-]", "", core))))


def _merge_hyphens(parts: list[str]) -> list[str]:
    out: list[str] = []
    for p in parts:
        if out and (p in ("-", "'") or out[-1].endswith("-")):
            out[-1] += p
        else:
            out.append(p)
    return out


def vowel_split(w: str) -> list[str]:
    """Split after each vowel group, keeping single trailing consonants with the last vowel."""
    if not w:
        return [w]
    idx = [i for i, ch in enumerate(w.lower()) if ch in VOWELS]
    if len(idx) <= 1:
        return [w]
    cuts = []
    for a, b in zip(idx, idx[1:]):
        gap = b - a - 1  # consonants between the vowels
        cuts.append(a + 1 + (gap // 2 if gap > 1 else 0))
    parts, prev = [], 0
    for c in cuts:
        parts.append(w[prev:c])
        prev = c
    parts.append(w[prev:])
    return [p for p in parts if p]


def _reattach(original: str, parts: list[str]) -> list[str]:
    """Put punctuation that was stripped for syllabification back on the first / last syllable."""
    m = re.match(r"^([^\w'-]*)(.*?)([^\w'-]*)$", original)
    lead, _core, trail = m.groups() if m else ("", original, "")
    if not parts:
        return [original]
    parts = list(parts)
    parts[0] = lead + parts[0]
    parts[-1] = parts[-1] + trail
    return parts


# ---------------------------------------------------------------------------------------------
TINY_S = 0.15  # sung syllables are longer than this; two or more such "syllables" in a line mean CTC piled them up


def fix_pileups(syls: list[dict]) -> int:
    """wav2vec2 (a speech model) often cannot place characters inside soft or sustained singing and piles the
    remaining syllables into a few frames. The line's boundaries come from Whisper anchors and are sound, so
    when a line shows that pattern, spread ALL its syllables evenly over the line by syllable length."""
    if len(syls) < 2:
        return 0
    durs = [(x["end"] or 0) - (x["start"] or 0) for x in syls]
    tiny = sum(1 for d in durs if d <= TINY_S + 1e-6)
    if tiny == 1:
        # a single squeezed syllable right after a long one ("дит[1.65 s] сон[0.15 s]"): share that span
        k = next(i for i, d in enumerate(durs) if d <= TINY_S + 1e-6)
        if k > 0 and durs[k - 1] >= 2 * max(0.2, sorted(durs)[len(durs) // 2]):
            a, b = syls[k - 1], syls[k]
            left, right = a["start"], b["end"]
            tot = a["n"] + b["n"]
            a["end"] = b["start"] = left + (right - left) * a["n"] / tot
            return 2
        return 0
    if tiny < 2:
        return 0
    left, right = syls[0]["start"], syls[-1]["end"]
    if right - left < 0.3 * len(syls):
        right = left + 0.3 * len(syls)  # a whole phrase cannot be shorter than ~0.3 s per syllable
    tot = sum(x["n"] for x in syls)
    t = left
    for x in syls:
        d = (right - left) * x["n"] / tot
        x["start"], x["end"] = t, t + d
        t += d
    return len(syls)


SNAP_BACK_S = 0.30    # how far before the CTC time a note onset may be (CTC lags, and consonants precede voicing)
SNAP_FWD_S = 0.20     # how far after
VOICE_GAP_S = 0.20    # a gap this long without voice (pitch or loudness) ends a held syllable (consonant clusters are shorter)
HOLD_LEVEL = 0.30     # ...loudness counts as "still singing" above this fraction of the syllable's peak


def pitch_track(audio, sr: int = 16000):
    """SwiftF0: voiced frames and note onsets (pitch-change or voicing-start points), 16 ms hop."""
    from swift_f0 import SwiftF0, segment_notes

    res = SwiftF0(fmin=60.0, fmax=1200.0).detect_from_array(audio, sr)
    notes = segment_notes(res, split_semitone_threshold=0.8, min_note_duration=0.05, unvoiced_grace_period=0.03)
    onsets = sorted({round(float(n.start), 3) for n in notes})
    ts = [float(t) for t in res.timestamps]
    voiced = [bool(v) for v in res.voicing]
    import math

    midi = [(69 + 12 * math.log2(float(f) / 440.0)) if (v and f and f > 0) else None
            for f, v in zip(res.pitch_hz, res.voicing)]
    return ts, voiced, onsets, midi


def snap_to_notes(lines: list[dict], audio) -> dict:
    """Move syllable starts onto note onsets found in the vocal pitch track and let syllables last until the
    next syllable or until the voice stops — the CTC alignment only gives rough positions."""
    import numpy as np

    ts, voiced, onsets, midi = pitch_track(audio)
    if not ts:
        return {"snapped": 0, "total": 0}
    hop = ts[1] - ts[0] if len(ts) > 1 else 0.016
    n_frames = len(ts)
    fr = int(round(hop * 16000))
    rms = np.sqrt(np.mean(audio[: (len(audio) // fr) * fr].reshape(-1, fr) ** 2, axis=1) + 1e-12)

    def frame(t: float) -> int:
        return max(0, min(n_frames - 1, int(t / hop)))

    def level(f: int) -> float:
        return float(rms[f]) if 0 <= f < len(rms) else 0.0

    def voiced_end(t0: float, limit: float) -> float:
        """End of the sung sound starting near t0: pitched, or still loud (breathy tail of a held vowel);
        gaps shorter than VOICE_GAP_S do not end it. Capped at limit."""
        f = frame(t0)
        look = 0  # the syllable may start on consonants ("жд-ут"): look ahead for the vowel's voicing
        while f < n_frames and not voiced[f] and look < int(0.35 / hop):
            f += 1
            look += 1
        if f >= n_frames or not voiced[f]:
            return t0
        peak = max(level(g) for g in range(f, min(n_frames, f + int(0.4 / hop))))
        gap = 0
        last = f
        while f < n_frames and ts[f] < limit:
            if voiced[f] or level(f) > HOLD_LEVEL * peak:
                last = f
                gap = 0
            else:
                gap += 1
                if gap * hop >= VOICE_GAP_S:
                    break
            f += 1
        return min(limit, ts[last] + hop)

    all_syl = [syl for line in lines for syl in line["syllables"]]
    snapped = 0
    prev_start = -1.0
    oi = 0  # onsets are consumed in order so two syllables never share one
    for k, syl in enumerate(all_syl):
        t = syl["start"] / 1000
        while oi < len(onsets) and onsets[oi] <= prev_start:
            oi += 1
        best, best_cost, best_j = None, None, None

        def after_rest(o: float) -> bool:
            f0 = frame(o)
            return all(not voiced[g] for g in range(max(0, f0 - int(0.1 / hop)), f0))

        if syl.get("tiny") and k > 0:
            # CTC squeezed this syllable (usually against the end of its line): its time is unreliable, so
            # take the first attack after a rest anywhere between the previous syllable and here
            # (the previous syllable's END is unreliable too — it absorbed this one — so start from its START)
            prev_start_t = all_syl[k - 1]["start"] / 1000 + 0.1
            for jj in range(oi, len(onsets)):
                o = onsets[jj]
                if o >= t + SNAP_FWD_S:
                    break
                if o >= prev_start_t and after_rest(o):
                    best, best_j = o, jj
                    break
        if best is None:
            j = oi
            while j < len(onsets) and onsets[j] <= t + SNAP_FWD_S:
                o = onsets[j]
                if o >= t - SNAP_BACK_S:
                    cost = (t - o) * 0.8 if o <= t else (o - t) * 1.2  # prefer the earlier onset
                    if best_cost is None or cost < best_cost:
                        best, best_cost, best_j = o, cost, j
                j += 1
        if best is not None:
            syl["start"] = round(best * 1000)
            oi = best_j + 1
            snapped += 1
        syl["start"] = max(syl["start"], round((prev_start + MIN_SYL_MS / 1000) * 1000)) if prev_start >= 0 else syl["start"]
        prev_start = syl["start"] / 1000
    # line starts: CTC (a speech model) tends to place the first word of a sung phrase late. If the voice is
    # already sounding before it — a run of voiced/loud frames leading into the CTC start with only short gaps —
    # the phrase really began at the start of that run, so pull the first syllable back to it.
    pulled = 0
    prev_line_end = 0.0
    for line in lines:
        if not line["syllables"]:
            continue
        first = line["syllables"][0]
        t0 = first["start"] / 1000
        f = frame(t0)
        line_end_f = frame(max(x["end"] for x in line["syllables"]) / 1000)
        # the melody register of this line: median pitch of its voiced frames; bleed / low hum lies far below it
        pitches = sorted(m for m in midi[f:line_end_f + 1] if m is not None)
        register = pitches[len(pitches) // 2] if pitches else None
        peak = max((level(g) for g in range(max(0, f - int(1.5 / hop)), min(n_frames, f + int(0.4 / hop)))), default=0.0)

        def sung(g: int) -> bool:  # a pitched frame in this line's register, audibly loud
            return bool(voiced[g]) and level(g) > 0.2 * peak and                 (register is None or midi[g] is None or abs(midi[g] - register) <= 9)

        g = f - 1
        gap = 0
        run_start = f
        floor = max(prev_line_end + 0.05, t0 - 1.5)
        while g >= 0 and ts[g] >= floor:
            if sung(g):
                run_start = g          # only melody frames move the phrase start earlier
                gap = 0
            elif level(g) > HOLD_LEVEL * peak:
                gap = 0                # a loud consonant/breath keeps the run alive but does not extend it
            else:
                gap += 1
                if gap * hop > 0.3:
                    break
            g -= 1
        new_start = ts[run_start]
        # land on a detected note onset if there is one right there
        near = [o for o in onsets if abs(o - new_start) <= 0.08]
        if near:
            new_start = min(near)
        if t0 - new_start >= 0.15:
            first["start"] = round(new_start * 1000)
            pulled += 1
        prev_line_end = max(x["end"] for x in line["syllables"]) / 1000
    # ends
    for k, syl in enumerate(all_syl):
        start = syl["start"] / 1000
        nxt = all_syl[k + 1]["start"] / 1000 if k + 1 < len(all_syl) else ts[-1] + hop
        if nxt - start <= 0.6:
            end = nxt - 0.01
        else:
            end = voiced_end(start, min(nxt - 0.03, start + MAX_HOLD_S))
            end = max(end, start + 0.15)
        syl["end"] = round(max(end, start + MIN_SYL_MS / 1000) * 1000)
    for line in lines:
        if line["syllables"]:
            line["start"] = line["syllables"][0]["start"]
            line["end"] = line["syllables"][-1]["end"]
    return {"snapped": snapped, "pulled_back": pulled, "total": len(all_syl), "onsets": len(onsets)}


ONSET_LEAD_S = 0.05   # a voiced onset follows the consonant that starts the syllable
MAX_HOLD_S = 2.5      # a held note is never extended further than this past its CTC end
JOIN_GAP_S = 0.45     # syllables closer than this are one phrase: each lasts until the next begins


def envelope(audio, sr: int = 16000, frame_s: float = 0.02):
    import numpy as np

    n = int(sr * frame_s)
    frames = len(audio) // n
    return np.sqrt(np.mean(audio[: frames * n].reshape(frames, n) ** 2, axis=1) + 1e-12), frame_s


def refine_timing(lines: list[dict], audio) -> None:
    """Make note lengths match the singing: CTC gives onsets, so extend each syllable until the next one
    starts (continuous phrase) or until the vocal level drops (held last syllable), and pull onsets earlier."""
    env, fs = envelope(audio)
    total_s = len(env) * fs

    def level(t: float) -> float:
        i = int(t / fs)
        return float(env[i]) if 0 <= i < len(env) else 0.0

    all_syl = [(li, si, syl) for li, line in enumerate(lines) for si, syl in enumerate(line["syllables"])]
    for k, (li, si, syl) in enumerate(all_syl):
        start, end = syl["start"] / 1000, syl["end"] / 1000
        nxt = all_syl[k + 1][2]["start"] / 1000 if k + 1 < len(all_syl) else total_s
        if nxt - end <= JOIN_GAP_S:
            end = max(end, nxt - 0.02)
        else:
            # sustain: keep going while the vocal stays above 30 % of the syllable's own peak
            peak = max((level(t) for t in _frange(start, min(end + 0.3, nxt), fs)), default=0.0)
            t = end
            while t < min(nxt - 0.05, start + MAX_HOLD_S, total_s) and level(t) > 0.30 * peak:
                t += fs
            end = max(end, t)
        syl["end"] = round(end * 1000)
    # onsets a little earlier, never before the previous syllable ends
    prev_end = 0
    for _, _, syl in all_syl:
        syl["start"] = max(prev_end, round(syl["start"] - ONSET_LEAD_S * 1000))
        if syl["end"] <= syl["start"] + MIN_SYL_MS:
            syl["end"] = syl["start"] + MIN_SYL_MS
        prev_end = syl["end"]
    for line in lines:
        if line["syllables"]:
            line["start"] = line["syllables"][0]["start"]
            line["end"] = line["syllables"][-1]["end"]


def _frange(a: float, b: float, step: float):
    t = a
    while t < b:
        yield t
        t += step


def main() -> int:
    req = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    lang = (req.get("language") or "en").split("-")[0]
    lines = [dict(l) for l in req["lines"] if str(l.get("text", "")).strip()]
    import whisperx

    audio = whisperx.load_audio(req["audio"])
    total = len(audio) / 16000.0
    log(f"audio {total:.1f}s, {len(lines)} lines, language {lang}")

    model_a, meta = whisperx.load_align_model(language_code=lang, device="cpu")
    trans = transcribe_words(audio, lang, req.get("whisper", "small"), model_a, meta)
    log(f"transcript words: {len(trans)}")
    Path(sys.argv[2]).with_suffix(".transcript.json").write_text(
        json.dumps([[w, round(a, 2), round(b, 2)] for w, a, b in trans], ensure_ascii=False), encoding="utf-8")
    out_lines, anchored, repeats = align_lines(lines, audio, trans, model_a, meta, lang)
    Path(sys.argv[2]).write_text(json.dumps({"lines": out_lines, "anchored": anchored, "interpolated": len(lines) - anchored,
                                             "repeats": repeats}, ensure_ascii=False), encoding="utf-8")
    log(f"aligned {len(out_lines)} lines")
    return 0


def align_lines(lines: list[dict], audio, trans: list[tuple[str, float, float]], model_a, meta,
                lang: str) -> tuple[list[dict], int, list]:
    """The lyric lines + Whisper's words → timed lines with syllables. → (lines, number anchored by the transcript,
    stretches of the same voice holding different lines: unwritten_repeats)"""
    import whisperx

    total = len(audio) / 16000.0
    clean = clean_transcript(trans)
    vad = voice_scores(audio)
    loud = voiced_mask(audio, vad=vad)
    log(f"voice in {sum(loud) / max(1, len(loud)) * 100:.0f} % of the vocal track"
        + ("" if vad else " (by loudness alone)"))
    holes = transcript_holes(clean, loud)
    for s, e, v in holes:
        if v >= HOLE_MIN_S:
            log(f"no words heard in {s:.1f}–{e:.1f} s, though {v:.0f} s of it is sung")
    raw, anchored = anchor_lines(lines, clean, hole_slots(holes, loud), loud)
    synced = all(l.get("start") is not None for l in lines)
    if synced:
        raw, anchored = apply_lrc(lines, raw, total)
    voiced = voiced_mask(audio, clean, vad=vad)
    windows = fill_windows(lines, raw, total, voiced, pad=False)
    windows, placed = place_runs(lines, raw, windows, audio, model_a, meta)
    log(f"anchored lines: {anchored}/{len(lines)}; placed by their text: {placed}")
    spans = ctc_line_spans(lines, audio, model_a, meta)
    windows, whole = use_ctc_spans(lines, windows, spans, voiced, lrc=raw if synced else None)
    unsure = [k + 1 for k, sp in enumerate(spans) if sp is not None and sp[2] < LOW_P]
    log(f"lines placed by aligning the whole lyric over the track: {whole}/{len(lines)}"
        + (f"; placed unsurely (the model hardly hears their words): {', '.join(map(str, unsure))}" if unsure else ""))
    windows = pad_windows(windows, total)

    segments = [{"start": s, "end": e, "text": l["text"]} for l, (s, e) in zip(lines, windows)]
    aligned = whisperx.align(segments, model_a, meta, audio, "cpu", return_char_alignments=True)

    out_lines = []
    prev_end = 0.0
    for l, seg, (win_s, win_e) in zip(lines, aligned["segments"], windows):
        chars = seg.get("chars") or []
        # syllables with the times CTC managed to give their characters (None where it gave up)
        syls: list[dict] = []
        words_out: list[dict] = []
        ci = 0
        for w in l["text"].split():
            wchars = []
            while ci < len(chars) and chars[ci]["char"] == " ":
                ci += 1
            for ch in w:
                if ci < len(chars) and chars[ci]["char"] == ch:
                    wchars.append(chars[ci]); ci += 1
                else:
                    wchars.append({"char": ch, "start": None, "end": None})
            parts = syllables(w, lang)
            pos = 0
            first_word_syl = len(syls)
            for si, part in enumerate(parts):
                pc = wchars[pos:pos + len(part)]; pos += len(part)
                timed = [c for c in pc if c.get("start") is not None]
                syls.append({"text": part + (" " if si == len(parts) - 1 else ""), "n": max(1, len(part)),
                             "start": float(timed[0]["start"]) if timed else None,
                             "end": float(timed[-1]["end"]) if timed else None})
            wt = [x for x in syls[first_word_syl:] if x["start"] is not None]
            words_out.append({"text": w, "start": wt[0]["start"] if wt else None, "end": wt[-1]["end"] if wt else None})
        if not syls:
            continue
        # fill untimed syllables: spread them over the gap between the neighbouring known points, by length
        lo = max(prev_end, win_s)
        hi = win_e
        i = 0
        while i < len(syls):
            if syls[i]["start"] is not None:
                i += 1
                continue
            j = i
            while j < len(syls) and syls[j]["start"] is None:
                j += 1
            left = syls[i - 1]["end"] if i > 0 and syls[i - 1]["end"] is not None else (syls[i - 1]["start"] if i > 0 else lo)
            right = syls[j]["start"] if j < len(syls) else hi
            if right <= left:
                right = left + 0.1 * (j - i)
            tot = sum(x["n"] for x in syls[i:j])
            t = left
            for x in syls[i:j]:
                d = (right - left) * x["n"] / tot
                x["start"], x["end"] = t, t + d
                t += d
            i = j
        for x in syls:
            x["tiny"] = (x["end"] or 0) - (x["start"] or 0) <= TINY_S + 1e-6
        if fix_pileups(syls):
            for x in syls:
                x["tiny"] = False
        # monotonic, no zero-length, ends default to the next start
        t_prev = lo
        for k, x in enumerate(syls):
            x["start"] = max(x["start"], t_prev)
            nxt = syls[k + 1]["start"] if k + 1 < len(syls) else None
            if x["end"] is None or x["end"] <= x["start"]:
                x["end"] = nxt if nxt and nxt > x["start"] else x["start"] + 0.15
            if nxt is not None and nxt < x["end"]:
                x["end"] = max(x["start"] + MIN_SYL_MS / 1000, nxt)
            t_prev = x["end"]
        syls_out = [{"text": x["text"], "start": round(x["start"] * 1000), "end": round(x["end"] * 1000),
                     "tiny": bool(x.get("tiny"))} for x in syls]
        prev_end = syls[-1]["end"]
        for wd in words_out:
            wd["start"] = round((wd["start"] or 0) * 1000); wd["end"] = round((wd["end"] or 0) * 1000)
        out_lines.append({"text": l["text"], "start": syls_out[0]["start"], "end": syls_out[-1]["end"],
                          "words": words_out, "syllables": syls_out})
    try:
        info = snap_to_notes(out_lines, audio)
        log(f"note snapping: {info}")
    except Exception as e:  # noqa: BLE001
        log(f"note snapping unavailable ({e}); using CTC timing")
        refine_timing(out_lines, audio)
    # onsets a touch earlier, keep everything monotonic
    prev_end = 0
    for line in out_lines:
        for syl in line["syllables"]:
            syl["start"] = max(prev_end, syl["start"] - round(ONSET_LEAD_S * 1000))
            if syl["end"] <= syl["start"] + MIN_SYL_MS:
                syl["end"] = syl["start"] + MIN_SYL_MS
            prev_end = syl["end"]
        if line["syllables"]:
            line["start"] = line["syllables"][0]["start"]
            line["end"] = line["syllables"][-1]["end"]
    try:
        repeats = unwritten_repeats(out_lines, audio, loud)
    except Exception as e:  # noqa: BLE001
        log(f"repeat check unavailable ({e})")
        repeats = []
    for group in repeats:
        log("WARN the same voice, different lines — a repeat the lyric lacks? "
            + "; ".join(f"{a:.1f}–{b:.1f} s: lines {', '.join(map(str, there)) or 'none'}" for a, b, there in group))
    return out_lines, anchored, repeats


if __name__ == "__main__":
    sys.exit(main())
