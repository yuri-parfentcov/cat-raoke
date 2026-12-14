<p align="center"><img src="karaoke/web/static/brand/logo-640.png" width="300" alt="Cat RaOke"></p>

<p align="center"><b>Home karaoke from any song.</b><br>
It makes the backing track, syllable-timed lyrics and notes by itself — and you sing in a browser on a TV, laptop or projector.</p>

<p align="center"><b>English</b> · <a href="README.ru.md">Русский</a></p>

![The player: lyrics scroll up, notes on top with the voice lines of two singers singing into their phones](docs/img/player.en.png)

## What it is

Cat RaOke turns any song into karaoke. Find it in the catalog or paste a YouTube link, and 5–20 minutes later it is in
your library with a backing track, the original vocals, syllable-by-syllable lyrics and notes. It all runs at home on
one Windows computer: no cloud, no subscription, no graphics card.

- **Your own karaoke library.** Browse artists' discographies, take ready-made notes from the USDB database, and get
  lyrics and notes made automatically for everything else.
- **A browser player for any screen.** Lyrics scroll up, syllables light up, notes run on top. The **Vocals** slider
  brings the singer's voice back in if you want to sing along with it. Behind it all, the song's video or an animation.
- **Guests pick songs from their own phones** by a QR code and join the queue. Nothing to install.
- **Phones as microphones.** Up to 4 people sing into Android phones: each voice is drawn over the notes, and every
  singer gets a score at the end of the song.
- **Easy fixes.** If the lyrics drift away from the music, move them in the editor — a line at a time or the whole rest
  of the song at once.
- **A warm-up** before singing: exercises, a tuner and a history of your sessions.
- The interface is in English and Russian.

## Contents

- [How it fits together](#how-it-fits-together)
- [Setups](#setups): [one computer](#1-try-it-on-one-computer) · [TV and phone mics](#2-a-tv-and-phones-instead-of-microphones) ·
  [TV, mixer and headphones](#3-a-tv-a-mixer-microphones-and-headphones) · [party](#4-party-guests-pick-the-songs)
- [Installation](#installation)
- [How a song becomes karaoke](#how-a-song-becomes-karaoke)
- [When something is off: fixing a song](#when-something-is-off-fixing-a-song)
- [What happens by itself](#what-happens-by-itself)
- [Singing](#singing): [the player](#the-player) · [backgrounds](#backgrounds) · [library](#library) ·
  [playlists](#playlists-and-favorite-artists) · [warm-up](#warm-up)
- [Guests and the PIN](#guests-and-the-pin)
- [Phone as a microphone](#phone-as-a-microphone)
- [Interface language](#interface-language)
- [Under the hood](#under-the-hood)
- [License](#license)

## How it fits together

![The computer with Cat RaOke serves pages over the home Wi-Fi: to the TV, your phone, guests' phones and phone microphones](docs/img/overview.en.svg)

One Windows computer is the **server**: it downloads and processes songs, keeps the library and serves the pages.
Everything else is just a browser on the same Wi-Fi: the TV shows the player, you add and fix songs from your phone or
laptop, guests choose what to sing. Only the server needs installing — plus the app on phones that will be
microphones.

## Setups

Start with one computer and add the rest when you need it.

| | Voice through the speakers | Voice lines and scores | What you need |
|---|---|---|---|
| [One computer](#1-try-it-on-one-computer) | — | with phone microphones | just the computer |
| [TV and phones](#2-a-tv-and-phones-instead-of-microphones) | no | yes | Android phones |
| [TV, mixer, headphones](#3-a-tv-a-mixer-microphones-and-headphones) | yes, no delay | no | a mixer, microphones, headphones or speakers |
| [Party](#4-party-guests-pick-the-songs) | adds to any setup: guests pick songs from their phones | | |

### 1. Try it on one computer

Open **http://localhost** on the server computer, pick a song (no songs yet? download the
[example songs](#first-start)) and press ▶. The sound comes from the computer's
speakers; F goes full screen. Sing without a microphone, or connect phones as microphones (setup 2) to get voice lines
and scores.

### 2. A TV and phones instead of microphones

For those without a mixer and microphones.

![The computer serves the player to the TV over Wi-Fi; the singers' phones hear the music from the TV speakers and send their voices to the server](docs/img/setup-phones.en.svg)

1. Open the karaoke's address in the TV's browser (the address is in the tray app's window and at the top of the
   site). If the TV has no browser, connect a laptop or a computer to it with an HDMI cable.
2. Start a song and press **📱** in the player: a QR code appears.
3. Singers scan it, install the Cat RaOke app and press **Connect the phone**. Up to 4 phones at a time.

Hold the phone like a microphone. The voice is not played through the speakers: the phone listens to the singer and
the music, and the server draws each singer's voice over the notes and keeps the score. The phone works out every
delay (TV, Bluetooth, Wi-Fi) by itself from the music it hears — so the music has to play from speakers, not in
headphones. More in [Phone as a microphone](#phone-as-a-microphone).

### 3. A TV, a mixer, microphones and headphones

Classic karaoke: the voices go by wire and are heard with no delay. For example: a TV, a mixer, two microphones and
two pairs of headphones through a headphone amplifier.

![Computer over Wi-Fi → TV → TV audio out → mixer; two microphones into the mixer; out of the mixer — a headphone amplifier for two pairs of headphones and, optionally, room speakers](docs/img/setup-mixer.en.svg)

- **The TV's sound goes into the mixer.** A headphone (3.5 mm) or RCA output will do. If the TV has only an optical
  output, you need an inexpensive optical-to-analog converter (DAC). If the player runs on a computer connected to the
  TV by HDMI, you can feed the mixer from the computer's own audio output instead.
- **Microphones go into the mixer**, and the mixer into the headphone amplifier: every singer sets their own volume.
  Room speakers go on the mixer's main output if everyone should hear.
- **If the lyrics run ahead of or behind the sound** (a soundbar, Bluetooth, the TV's picture processing), move the
  **Lyrics** slider in the player: the shift is remembered for the song, and 💾 writes it into the song file for good.
- **The Vocals slider** at 0% is a clean backing track; higher, the original singer's voice is mixed back in (handy
  while you are still learning the song).

There are no scores in this setup: a phone microphone needs to hear the music from speakers, and here it plays in
headphones.

### 4. Party: guests pick the songs

<p align="center">
  <img src="docs/img/party.en.png" width="260" alt="The guests' page on a phone: name, queue and song list">
  &nbsp;
  <img src="docs/img/queue.en.png" width="560" alt="The host's queue: who sings next, a QR code for guests">
</p>

Open the **Queue** page — it has a QR code for guests. Guests scan it with a phone (on the same Wi-Fi), enter a
name, find a song and press **Sing**. The host sees the queue, starts the song with **🎤 Sing** and marks it
**✓ Sung**. Guests can only choose and sing; the library and settings can be locked with a [PIN](#guests-and-the-pin).

## Installation

### What you need

- **Windows 11** (Windows 10 is untested). No graphics card needed — everything runs on the CPU.
- **Memory:** 8 GB or more — separating the voice from the music takes up to 4 GB.
- **Disk:** ≈3.3 GB for the Python environments, 1–3 GB for models (downloaded on the first song) and ≈15–20 MB per song.
- **Internet** to download songs, notes and lyrics. Singing works without it (except the YouTube video background).

### Steps

In PowerShell:

```powershell
winget install Python.Python.3.12        # exactly 3.12
winget install Gyan.FFmpeg                # ffmpeg on the PATH
winget install Git.Git
git clone https://github.com/yuri-parfentcov/cat-raoke karaoke
cd karaoke
py -3.12 -m venv .venv
.venv\Scripts\pip install -e ".[dev]"

# UltraSinger (automatic notes) goes into tools\UltraSinger, with its own environment
git clone https://github.com/rakuri255/UltraSinger tools\UltraSinger
git -C tools\UltraSinger checkout e94d94246042e48214286a0e144a4bd25832e60e   # the tested version
irm https://astral.sh/uv/install.ps1 | iex
cd tools\UltraSinger
uv sync --extra windows --python (py -3.12 -c "import sys;print(sys.executable)")
uv pip install --index-url https://download.pytorch.org/whl/cpu torch torchvision torchaudio
cd ..\..

copy settings.example.toml settings.toml
# the app for phone microphones (optional): the /app page offers it to phones
md -Force data\app
iwr https://github.com/yuri-parfentcov/cat-raoke/releases/latest/download/karaoke-mic.apk -OutFile data\app\karaoke-mic.apk
# two ready example songs (optional, ~33 MB): sing right away, nothing to prepare
.venv\Scripts\karaoke examples
powershell -ExecutionPolicy Bypass -File install_autostart.ps1   # start with Windows, "Cat RaOke" shortcut
```

UltraSinger is pinned to a tested version: the lyrics alignment relies on its internals, and newer versions may break
it.

### First start

The **Cat RaOke** shortcut on the desktop starts the karaoke, and an icon appears by the clock — a singing cat. The dot
on it shows the server's state: green — running, yellow — starting, red — stopped. Click the icon to open the window:

- **The address for the TV and phones** — what to type in a browser, a Copy button and the QR code of the guests' page.
- **The server** — start, stop, restart; what is being processed; the log.
- **Connections** — which devices are online and who is singing what.

On the first start Windows asks to let Python through the firewall — allow it for private networks, or phones and
the TV will not connect.

Then open the site and go to **Settings**:

1. **USDB** — a free account at [usdb.animux.de](https://usdb.animux.de/index.php?link=register) gives you ready-made
   notes, made by people, for tens of thousands of songs.
2. **Server address** — the port and, optionally, a name in your home network (say `karaoke.home`; it has to be set
   up in the router). With port 80 the address is shorter: `http://karaoke.home` instead of `http://192.168.1.20:8080`.
3. **PIN for managing** — if guests use your Wi-Fi (see [Guests and the PIN](#guests-and-the-pin)).
4. **Appearance** — theme, text size, language.

**Example songs.** While the library is empty, its page has a **Download the example songs** button (~33 MB) — the
same as the `karaoke examples` command in the install steps. These are two ready songs under free licenses:
Jonathan Coulton — "Code Monkey" and Nine Inch Nails — "Discipline". Their backing tracks, syllable-timed lyrics and
notes were made by this program, so you can sing right away and see how everything works, then add your own songs.
The examples are deleted like any song: ✎ → Delete song.

## How a song becomes karaoke

![Song → recording → voice and backing → lyrics and notes → in the library](docs/img/pipeline.en.svg)

### Where songs come from

The **Add** page:

- **🔎 Find a song** — type an artist to see their whole discography album by album (or search for a song by
  title). ▶ plays a 30-second preview so you know it is the right one; **Add** finds the recording on YouTube by
  title and length. ☆ next to an artist adds them to your **Favorite artists**.
- **🔎 Search USDB** — songs with ready-made notes (needs a USDB account).
- **▶ YouTube links** — one or many at once. You can set the language and paste the lyrics if you have them.
- **📁 Your own files** — upload mp3, flac and so on. Or drop files into the `inbox\` folder and they are processed
  automatically (handy with a torrent client: "move to `inbox` when done").

### Where the lyrics and notes come from

Without notes there is no note lane in the player and no score. The program tries, in this order:

1. **USDB** — timing made by people, the most accurate. The audio comes from the same YouTube video the notes were
   made for.
2. **Known lyrics fitted to the voice.** The lyrics are found automatically ([LRCLIB](https://lrclib.net), NetEase,
   lyricshare.net) or pasted by you. Words are aligned to the separated vocals and split into syllables; UltraSinger
   works out the pitch. The words are exact and the lines are the song's real phrases.
3. **Recognition** (Whisper) — when the lyrics are nowhere to be found. Lower quality: words may come out wrong, and
   then **Redo** with pasted lyrics helps.

A song's tile shows where its notes came from: **USDB**, **lyrics** (fitted lyrics), **auto** (recognition),
**ready-made** (a folder that already had notes).

### How long it takes

On an ordinary laptop (Ryzen 5 5500U, no graphics card): a song with USDB notes takes 5–7 minutes, with automatic
notes 10–20 minutes. The first song takes longer while the models download (≈60 MB for separation, up to 1.5 GB for
Whisper, from 0.4 GB per language for alignment).

| step | model | speed |
|---|---|---|
| separating voice and music | MDX-Net Inst HQ 4 (default) | ≈1.5× the song's length |
| separating voice and music | BS-Roformer | several times slower, better quality |
| lyrics + alignment | wav2vec2 + Whisper + UltraSinger | ≈0.8× the length |
| recognition | Whisper `small` (default) | ≈4–6× the length; `medium` is more accurate but slower |

### Jobs

The **Jobs** page is the processing queue: songs are made one at a time in the background, and you can close the
browser. Each job has a step-by-step log, **Cancel** and **Retry** (a retry reuses the finished voice separation).
If the program is unsure of a song's language, the job stops and asks; on the job's page you can pick the language,
paste the lyrics and press **Run again**.

## When something is off: fixing a song

### Flag it and redo it

- **🚩** (on a tile, in the player or on the song's page) flags a song as needing a redo, with a note on what is wrong.
  The **🚩 Needs redo** filter in the library shows only flagged songs; the flag clears itself after a successful redo.
- **Redo** on the song's page: another recording (**🔍 Find options** lists YouTube videos with their length and marks
  such as album version, karaoke, cover or live; ▶ plays one right on the page), your own link or file, your own
  lyrics, the language. The song's cover is kept.
- **✎ next to the title** fixes the artist and title (the folder and files are renamed too).

### The lyrics and sync editor

![The editor's Sync tab: the voice waveform, the lines on it and the list of lines with their times](docs/img/editor.en.png)

The song's page → **✎ Lyrics and sync** — changes without reprocessing:

- **Lyrics** — edit the words like an ordinary document: a line here is a line on screen. Words you keep keep their
  timing and notes; new words take the time of their neighbours. A line break splits or joins lines.
- **Sync** — the song plays (also at 75% or 50% speed). Enter at the start of a line puts it at that moment, ← → move it
  by 0.1 s, and a line can be dragged or stretched by its edge right on the voice waveform. If everything from the
  second verse on has drifted, tick **⇉ And all following** (or hold Shift): put the first line in place and the rest
  follow.
- **Re-time from text** — paste the lyrics (plain or LRC with timestamps) and the program aligns them again to the
  song's existing vocals: a few minutes, no downloading or separating.

Every save puts the previous version into a history (the last 30): **↶ Back to before…** undoes one step at a time.

### Shifting all the lyrics

If all the lyrics are a little early or late, use the **Lyrics** slider in the player (±1.5 s). The shift is remembered
for the song, and 💾 writes it into the song file.

## What happens by itself

- **A background queue.** Add twenty songs and they are processed one by one while you sing.
- **YouTube links are identified.** A video titled like "Song (Official Video) [HD]" on an oddly named channel gets a
  proper artist and title, matched against the Deezer catalog.
- **Lyrics are found** and checked to really belong to the song (against what is heard in the vocals).
- **The song's language is detected** — from Cyrillic in the title or from the vocals themselves.
- **Loudness is evened out** before separation: very quiet files would otherwise give a barely audible backing track.
- **The `inbox\` folder is watched** — new files are processed automatically.
- **The 🚩 flag clears itself** after a successful redo.
- **A video background is found** for songs made from files, and remembered.
- **The server comes back after a crash** and starts when you sign in to Windows.

## Singing

### The player

A tile in the library, **Sing** on the guests' page or **🎤 Sing** in the queue opens the player. Lyrics scroll up,
the current line is large, syllables light up as they are sung, and the note lane runs on top. While a song plays, the
controls hide after 4 s and come back when you move the mouse or touch the screen.

| Control | What it does |
|---|---|
| **Vocals** | 0% — a clean backing track, 100% — the original with the singer's voice |
| **Lyrics** | shifts the lyrics against the music; 💾 writes the shift into the song file |
| **Background** | a video or an animation, see [backgrounds](#backgrounds) |
| **notes** | shows or hides the note lane |
| **📱** | a QR code for a phone microphone |
| **✎**, **🚩** | the song's page, the needs-redo flag (guests don't see them) |
| **Aa** | text size on this screen |
| Keys | Space — pause, ← → — ±5 s, K — vocals on/off, F — full screen |

### Backgrounds

- **YouTube video** — the song's video without sound, in sync with the music. For a song downloaded from YouTube it is
  that video; for a song made from a file the program looks for the video once and remembers it. Needs the internet.
- **Aurora**, **Blobs**, **Stars** — calm animations.
- **Light show** — flashes to the beat.
- **Black** — nothing to distract.

The default is in **Settings → Karaoke in the browser**; a choice made in the player is remembered on that device, so
the TV and the laptop can differ.

### Library

![The library: song tiles with covers, where the notes came from, the length and how many times each was sung](docs/img/library.en.png)

A tile opens the player; ✎ opens the song's page (listen to the tracks, redo, delete, best scores); + adds it to a
playlist. Sort alphabetically, by most or least sung, recently or long ago sung, newest or oldest. The **By artist**
view groups songs, and each group has **Sing all**. Above the tiles: how many times songs were started, how many were
sung to the end, when you last sang. **Rescan folder** picks up song folders made by other programs (such as
usdb_syncer).

### Playlists and favorite artists

- **Playlists** — song lists you reorder by dragging; + on a tile adds a song. **Sing the playlist** — the player moves
  on to the next song by itself.
- **Favorite artists** — the ones starred ☆ in search; click one for the discography and add songs straight from it.

### Warm-up

The **Warm-up** page has exercises for before you sing: breathing (with a timed exhale), sirens, humming and scales,
arpeggios and octave jumps, a long steady note, intervals by ear, tongue twisters. The reference note plays in the
browser, each repeat a semitone higher within your range (pick a voice type or measure your range with the
microphone). With a microphone you see your voice over the notes, a tuner and how often you hit the note; results go
into a history, and every singer has their own settings and history.

A browser's microphone works only on the server computer itself (`http://localhost/warmup`): browsers give the
microphone only to secure sites. From any other device, connect a phone with the app: **📱 Phone as a mic**.

## Guests and the PIN

Without a PIN, any phone on your Wi-Fi can open the settings and delete songs. **Settings → PIN for managing**
(4–8 digits):

- **Guests need no PIN** for what they come for: choosing a song (`/party`), singing in the player, connecting a phone
  microphone, the warm-up.
- **The library, adding and editing songs, jobs, playlists and settings** ask for the PIN — once per device (it is
  remembered for a year). In the player a guest has no ✎, 🚩 or 💾.
- **On the server computer itself** at `http://localhost` no PIN is asked — change it there if you forget it.
- A new PIN signs every other device out of managing. After 5 wrong tries there is a pause, longer each time.

Even without a PIN the server refuses requests that do not come from the karaoke's own pages: another website open in
a browser cannot change anything.

## Phone as a microphone

> An experimental feature: voice detection is still being tuned. In a noisy room the phone may mistake the music for
> a voice.

**Installing the app.** In the player press 📱 and scan the QR code: the `/app` page opens. Tap **Download the
Cat RaOke app for Android**, then **Connect the phone** — the app gets the server's address by itself. Set a name in
the app: the singer appears under it on screen, and their best scores are kept separately. iPhone is not supported
yet.

**Getting the app.** Download `karaoke-mic.apk` from the [latest release](https://github.com/yuri-parfentcov/cat-raoke/releases/latest) into the `data\app\` folder (the
command is in the [installation steps](#steps)) and the `/app` page offers it to phones. Android 7.0 or newer.
You can also build the app yourself: `.venv\Scripts\python tools\build_app.py` (needs JDK 17 and the Android SDK) puts
the APK in place. Your own build is signed with your own key (made on the first build in `android\keystore\`; keep
it), so it cannot be installed over the app from the release: uninstall that one on the phone first.

**How it works.** The phone streams its sound to the server over Wi-Fi. The server finds the pitch of the voice and,
from the music the phone hears through the speakers, every delay on the way (Wi-Fi, TV, Bluetooth). On screen each
singer's voice is drawn over the notes, with a score (0–10,000) and ratings such as "Perfect!"; at the end of the song
there are results. Best scores are on the song's page and on the Warm-up page. Up to 4 singers, each in their own
colour.

**Tips.** The music must play from speakers: in headphones the phone cannot hear it and cannot sync. Hold the phone
like a microphone, close to your mouth. The phone does not amplify your voice — it is not a PA system.

To test without a phone, `tools\virtual_phone.py` plays a singing phone (see the top of the file).

## Interface language

English and Russian are available; translations live in `karaoke/i18n/locales/<code>/`.

- **The Aa button → Язык · Language** — the language of this browser only. **Auto** follows the default language.
- **Settings → Default interface language** — for every device set to Auto, and for the tray app. **As the device's
  browser** lets every device use its browser's language.
- **Settings → Processing → Song language for auto-notes** is not the interface language but the language that is
  sung. Usually not needed: it is detected automatically.
- **The phone app** follows the system language.

A new language: copy `locales/en`, translate the values, and `python -m karaoke.i18n` shows what is missing (details
in `karaoke/i18n/README.md`). The interface's source language is Russian.

## Under the hood

<details>
<summary><b>The song format</b></summary>

Every song is a folder in the UltraStar 1.1.0 format, which other karaoke programs understand too:

```
songs/Artist - Title/
  Artist - Title.txt          notes and lyrics; #AUDIO / #VOCALS / #INSTRUMENTAL / #COVER
  Artist - Title.mp3          the original
  Artist - Title [VOC].mp3    the voice only
  Artist - Title [INSTR].mp3  the backing track
  Artist - Title [CO].jpg     the cover
  .history/                   earlier versions of the .txt after edits in the editor
```

Voice separation uses UVR models (MDX-Net, BS-Roformer, Demucs) through `python-audio-separator`. Before separation
the loudness is brought to −14 LUFS with a single linear gain (peaks no higher than −1 dBTP, no compression).
**Settings → Processing** can mix a quiet guide vocal into the backing track.

</details>

<details>
<summary><b>The tray app, autostart, address and port</b></summary>

- `install_autostart.ps1` registers the "Karaoke server" scheduled task (at sign-in: `serve_hidden.ps1` →
  `python -m karaoke control`) and creates the shortcuts. The app starts the web server and restarts it if it crashes;
  if the app itself crashes, `serve_hidden.ps1` restarts it after 5 s. To remove autostart:
  `Unregister-ScheduledTask -TaskName "Karaoke server" -Confirm:$false`.
- The icon's menu: status, "Online: N, singing: M", the address for the TV (click to copy), open the panel or the
  site, start / restart / stop the server (asks first while a song is being processed), quit — stop everything.
- Without the tray: `.venv\Scripts\python -m karaoke serve` (just the server) or `start.bat` (the app in a console).
- The app has its own API at `http://127.0.0.1:8090` (from this computer only): `/api/state`,
  `/api/server/{start|stop|restart}`, `/api/show`.
- Address and port: **Settings → Server address** (`[server] public_url`, `port` in `settings.toml`). The server
  listens on all of the computer's addresses, so `http://<computer's IP>[:port]` always works; the name is an optional
  entry in the router. QR codes for phones point to the IP: phones with "private DNS" don't see the router's names.
- Logs: `work\serve.log` (events), `work\serve.err.log` (the server), `work\control.err.log` (the app).

</details>

<details>
<summary><b>Command line</b></summary>

```
.venv\Scripts\python -m karaoke prepare --usdb 1234
.venv\Scripts\python -m karaoke prepare --url https://youtu.be/... [--notes auto|prefer_usdb|usdb_only]
.venv\Scripts\python -m karaoke prepare --file "D:\music\Artist - Title.mp3" [--artist ..] [--title ..]
.venv\Scripts\python -m karaoke usdb-search --artist Queen --title Bohemian
.venv\Scripts\python -m karaoke control [--no-tray] [--open] [--no-server]
.venv\Scripts\python -m karaoke open      # what the "Cat RaOke" shortcut does
.venv\Scripts\python -m pytest
```

</details>

<details>
<summary><b>The sung language for auto-notes</b></summary>

Whisper has to know the song's language: with the wrong one the words come out as gibberish, and an alignment model
(0.4–3.8 GB per language) is downloaded for nothing. The order: the language given when adding or redoing the song →
`[pipeline] language` in the settings → Cyrillic in the artist or title → a Whisper vote over the three loudest
30-second stretches of the vocals. Below 40% confidence the job stops and asks for the language.

Why Whisper and not NVIDIA Nemotron/Parakeet (faster on a CPU): on singing they lose whole phrases — on separated
vocals Nemotron missed ≈18 s out of 60, while Whisper `small` caught almost everything.

</details>

<details>
<summary><b>Code layout</b></summary>

```
karaoke/
  config.py          settings.toml + defaults
  db.py              SQLite: songs, jobs, queue, statistics
  ultrastar.py       reading and writing UltraStar .txt
  lyrics_edit.py     editing words and line timing, version history
  pipeline/          processing: prepare (orchestration), fetch (yt-dlp, files), usdb, separate, transcribe
                     (UltraSinger), assemble, realign (re-time from text), worker (the queue and the inbox folder)
  web/               the site: FastAPI + Jinja2 + htmx; presence.py — who is connected; pin.py — the PIN
  live/              phone microphones: voice pitch, sync by the music, /ws/phone, /ws/stage
  control/           the tray app (Qt) and its API on 127.0.0.1:8090
  i18n/              interface languages
android/             the phone app (Kotlin); android/keystore/ — the signing key (not in git)
tools/               build_app.py — build the APK; virtual_phone.py — test without a phone;
                     readme_screens.py — the README's screenshots, taken on a demo library
docs/                the README's pictures; diagrams.py draws the diagrams
branding/            the logo and icon; make_assets.py makes every picture from them
```

</details>

<details>
<summary><b>Known limitations</b></summary>

- Windows only.
- USDB notes with *your own* mp3 (not the YouTube recording from USDB) are not supported: the timing would drift.
  If a song in USDB has no YouTube link, use automatic notes.
- Videos are not downloaded: only audio and the cover (the video background streams from YouTube).
- Cancelling a running job stops UltraSinger and ffmpeg at once; voice separation finishes its current step.
- It installs from the source folder (`pip install -e`): the data lives next to the code.

</details>

## License

[MIT](LICENSE). Third-party components and their licenses are listed in [THIRD_PARTY.md](THIRD_PARTY.md).

The example songs ([example-songs release](https://github.com/yuri-parfentcov/cat-raoke/releases/tag/example-songs)) are not under MIT:

- Jonathan Coulton — "Code Monkey" (2006): [CC BY-NC 3.0](https://creativecommons.org/licenses/by-nc/3.0/);
- Nine Inch Nails — "Discipline", from the album The Slip (2008):
  [CC BY-NC-SA 3.0 US](https://creativecommons.org/licenses/by-nc-sa/3.0/us/).

Their backing tracks, vocals, syllable-timed lyrics and notes were made from these recordings by Cat RaOke and are
shared on the same terms: non-commercial use only, with credit to the authors. Details are in `LICENSE.md` in each
song's folder.

Cat RaOke is a tool for personal use. Songs, lyrics and notes belong to their authors; following the terms of YouTube,
USDB and lyrics sites and respecting music copyright is up to you.
