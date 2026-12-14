"""Debug recording of what the phones send, for tuning the voice detection on real phones in real rooms.

On only while the file <work>/live_rec/ON exists (looked at when a phone connects): delete it and new connections stop
recording. Per phone connection, in <work>/live_rec/:
  <yymmdd-hhmmss>_<slot>.pcm    the audio as it came: records of [int64 stream index][int32 n][n × int16 LE]
  <yymmdd-hhmmss>_<slot>.jsonl  a header line, then one line per pitch frame (100 per second):
                                [kc, server_t, song, song_t, synced, mix, db, raw_midi, midi, ref_db]
                                (song … ref_db are null while no song plays; kc = the frame's centre stream index)
~2 MB per minute. Replaying the .pcm through PitchTracker + Voice with the song times from the .jsonl gives the server's
decisions back, so other settings can be tried offline."""
from __future__ import annotations

import json
import struct
import time
from pathlib import Path

import numpy as np


class Recorder:
    def __init__(self, base: Path, meta: dict) -> None:
        self.pcm = open(base.with_suffix(".pcm"), "wb")                       # noqa: SIM115 — closed in close()
        self.log = open(base.with_suffix(".jsonl"), "w", encoding="utf-8")    # noqa: SIM115
        self.log.write(json.dumps({"type": "header", **meta}, ensure_ascii=False) + "\n")
        self.broken = False

    @classmethod
    def maybe(cls, folder: Path | None, slot: int, meta: dict) -> Recorder | None:
        if folder is None or not (folder / "ON").exists():
            return None
        try:
            return cls(folder / f"{time.strftime('%y%m%d-%H%M%S')}_{slot}", {**meta, "slot": slot, "t": time.time()})
        except OSError:
            return None

    def audio(self, k: int, x: np.ndarray) -> None:
        if self.broken:
            return
        try:
            self.pcm.write(struct.pack("<qi", k, len(x)))
            self.pcm.write(np.round(x * 32768.0).clip(-32768, 32767).astype("<i2").tobytes())
        except OSError:
            self.broken = True

    def frame(self, row: list) -> None:
        if self.broken:
            return
        try:
            self.log.write(json.dumps(row, separators=(",", ":")) + "\n")
        except OSError:
            self.broken = True

    def flush(self) -> None:
        try:
            self.pcm.flush()
            self.log.flush()
        except OSError:
            self.broken = True

    def close(self) -> None:
        for f in (self.pcm, self.log):
            try:
                f.close()
            except OSError:
                pass
