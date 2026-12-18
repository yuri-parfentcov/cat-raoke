# Third-party software

Cat RaOke itself is under the MIT license (`LICENSE`). It ships a few third-party files and relies on other projects
that are installed or downloaded separately, each under its own license.

## Included in this repository

| file | project | license |
|---|---|---|
| `karaoke/web/static/htmx.min.js` | [htmx](https://github.com/bigskysoftware/htmx) 2.0.4 | Zero-Clause BSD |
| `android/gradle/wrapper/gradle-wrapper.jar`, `android/gradlew*` | [Gradle](https://github.com/gradle/gradle) wrapper | Apache-2.0 |
| `karaoke/web/static/turkeys/snd/*.mp3` (cut from `branding/turkeys/sounds/`) | turkey calls from Wikimedia Commons and Freesound; authors and links in `branding/turkeys/sounds/SOURCES.md` | public domain, CC0 1.0 |

## Installed or downloaded separately

- [UltraSinger](https://github.com/rakuri255/UltraSinger) (MIT) — cloned into `tools/UltraSinger`; with it come
  Whisper / WhisperX, SwiftF0, PyTorch and their dependencies, each under its own license.
- Python packages from `pyproject.toml`, among them [python-audio-separator](https://github.com/nomadkaraoke/python-audio-separator)
  (MIT), [yt-dlp](https://github.com/yt-dlp/yt-dlp), FastAPI, Jinja2, PySide6 / Qt (LGPL-3.0).
- Models downloaded on first use: vocal separation models (UVR: MDX-Net, BS-Roformer, Demucs), Whisper, wav2vec2
  alignment models — under the licenses their authors give them.
- The phone app uses [OkHttp](https://github.com/square/okhttp) (Apache-2.0), fetched by Gradle.

## Content

The program downloads audio from YouTube, notes from USDB and lyrics from LRCLIB, NetEase Cloud Music and
lyricshare.net on the user's request. Songs, lyrics and notes belong to their owners; whoever runs the program is
responsible for following the terms of these services and the copyright rules of their country.
