"""Build example-songs.zip — the example songs the empty library offers (karaoke/examples.py) — from song folders
this program prepared, with a LICENSE.md in each. Upload the zip to the `example-songs` GitHub release.

    python tools/example_songs.py [--songs D:/karaoke/songs] [--out example-songs.zip]

Only songs whose recording AND composition are under a license that allows sharing changed copies belong here
(the separated tracks are a derivative): Creative Commons without ND. Notes from USDB never go in (no license to
share them): the songs are prepared with auto notes ("by text" / recognition)."""
from __future__ import annotations

import argparse
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from karaoke import ultrastar  # noqa: E402
from karaoke.config import load_settings  # noqa: E402

REPO = "https://github.com/yuri-parfentcov/cat-raoke"

SONGS = [
    {
        "folder": "Jonathan Coulton - Code Monkey",
        "song": "Code Monkey",
        "by": "Jonathan Coulton",
        "credits": "Words and music by Jonathan Coulton. Recorded by Jonathan Coulton (2006, \"Thing a Week Three\"); "
                   "this recording is the one released on \"JoCo Looks Back\" (2008).",
        "source": "the official MP3, whose tag carries the license: "
                  "https://archive.org/details/jonathan-coulton-code-monkey (mirror); https://www.jonathancoulton.com/",
        "license": "Creative Commons Attribution-NonCommercial 3.0 Unported (CC BY-NC 3.0)",
        "license_url": "https://creativecommons.org/licenses/by-nc/3.0/",
        "ru": "Слова и музыка — Jonathan Coulton. Лицензия CC BY-NC 3.0: можно свободно распространять и изменять "
              "с указанием автора, но не в коммерческих целях.",
    },
    {
        "folder": "Nine Inch Nails - Discipline",
        "song": "Discipline",
        "by": "Nine Inch Nails",
        "credits": "Written by Trent Reznor. Performed by Nine Inch Nails; produced by Trent Reznor, Atticus Ross and "
                   "Alan Moulder. From the album \"The Slip\" (2008), released by Nine Inch Nails as a free download.",
        "source": "the album's official FLAC release, mirrored at https://archive.org/details/nine_inch_nails_the_slip",
        "license": "Creative Commons Attribution-NonCommercial-ShareAlike 3.0 United States (CC BY-NC-SA 3.0 US)",
        "license_url": "https://creativecommons.org/licenses/by-nc-sa/3.0/us/",
        "ru": "Автор — Trent Reznor, исполнитель — Nine Inch Nails, альбом The Slip (2008). Лицензия CC BY-NC-SA 3.0 US: "
              "можно свободно распространять и изменять с указанием авторов, не в коммерческих целях и только под "
              "той же лицензией.",
    },
]

LICENSE_MD = """# {by} — {song}

{credits}

**License:** [{license}]({license_url}).
Source of the recording: {source}.

## This folder

A karaoke version of the song, made with [Cat RaOke]({repo}) from the recording above:

| file | what it is |
|---|---|
| `{base}.mp3` | the original recording, loudness-levelled and re-encoded |
| `{base} [VOC].mp3` | the vocals, separated from it by a neural network |
| `{base} [INSTR].mp3` | the backing track (everything but the vocals), separated the same way |
| `{base}.txt` | the lyrics split into syllables, timed to the recording, with notes (UltraStar format) |
{cover_row}
The recording was changed as described: separated into vocals and backing track, levelled, re-encoded; the lyrics \
were timed and the notes made automatically. These changed files are shared under the same license as the original: \
**{license}** — credit {by}, non-commercial use only{sa}. This is not an official release, and the authors do not \
endorse Cat RaOke.

## По-русски

Караоке-версия песни {by} — «{song}», сделанная программой Cat RaOke: оригинал (выровненный по громкости), голос и \
минус, отделённые нейросетью, текст по слогам с нотами. {ru} Это не официальный релиз авторов.
"""


def build(songs_dir: Path, out: Path) -> None:
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:   # mp3/jpg do not compress: store
        for meta in SONGS:
            folder = songs_dir / meta["folder"]
            txts = sorted(folder.glob("*.txt"))
            if len(txts) != 1:
                raise SystemExit(f"{folder}: expected one .txt, found {len(txts)}")
            song = ultrastar.load(txts[0])
            creator = song.get("CREATOR", "")
            if "lyrics aligned" not in creator and "UltraSinger" not in creator:
                raise SystemExit(f"{folder}: notes are not auto-made (#CREATOR:{creator}) — USDB notes cannot be shared")
            base = txts[0].stem
            files = [txts[0].name] + [song.get(h) for h in ("MP3", "VOCALS", "INSTRUMENTAL", "COVER") if song.get(h)]
            for name in dict.fromkeys(files):
                if not (folder / name).is_file():
                    raise SystemExit(f"{folder}: {name} is missing")
                z.write(folder / name, f"{meta['folder']}/{name}")
            cover = song.get("COVER")
            text = LICENSE_MD.format(
                base=base, repo=REPO, **meta,
                cover_row=f"| `{cover}` | the release's cover art, as embedded in the original file |\n" if cover else "",
                sa=", and only under this same license" if "ShareAlike" in meta["license"] else "",
            )
            z.writestr(f"{meta['folder']}/LICENSE.md", text.replace("\n", "\r\n"))
            print(f"{meta['folder']}: {', '.join(dict.fromkeys(files))}, LICENSE.md")
    print(f"{out}: {out.stat().st_size / 1e6:.1f} MB")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--songs", type=Path, default=None, help="the songs folder (default: from settings.toml)")
    p.add_argument("--out", type=Path, default=Path("example-songs.zip"))
    args = p.parse_args()
    build(args.songs or load_settings().songs_dir, args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
