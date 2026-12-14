"""Run UltraSinger without its MusicBrainz lookup (executed in UltraSinger's venv, cwd = UltraSinger dir).

UltraSinger renames the song after the first MusicBrainz hit and makes the output folder from that name
unsanitised: a title like `Песенка (из т/ф "Про Красную шапочку")` crashes with WinError 123. We ignore its
names anyway (often wrong: Аида Ведищева → «Советское порно»), so the lookup is replaced by the artist and
title already in the input file name, which the pipeline made filename-safe. It also saves a network call.

Usage: python ultrasinger_run.py <UltraSinger.py arguments>
"""
import os
import sys

sys.path.insert(0, os.path.join(os.getcwd(), "src"))

import UltraSinger  # noqa: E402
from modules.musicbrainz_client import SongInfo  # noqa: E402


def no_musicbrainz(title, artist):
    print("[karaoke] MusicBrainz lookup skipped: using the file name", flush=True)
    return SongInfo(title=title, artist=artist or "Unknown Artist")


UltraSinger.search_musicbrainz = no_musicbrainz

if __name__ == "__main__":
    UltraSinger.main(sys.argv[1:])
