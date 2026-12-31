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
- **The audience and reactions.** Those waiting their turn send hearts and applause to the screen (👏 sounds an
  ovation from the speakers), shake their phones like maracas, sway a "lighter" to a slow song, and rate each song
  from 1 to 5 when it ends. Any number of spectators, besides the 4 microphones.
- **Easy fixes.** If the lyrics drift away from the music, move them in the editor — a line at a time or the whole rest
  of the song at once.
- **A warm-up** before singing: exercises, a tuner and a history of your sessions.
- **Five party games** for those who don't feel like singing, with the phone as the controller:
  - **Voice Race**: the phone is a steering wheel, and a car moves only while its driver holds the note on the screen.
  - **Hunt**: the phone is a gun, flying fish leap across the TV; a reload is the phone's camera turned to the screen.
  - **Planets**: everyone has a cannon on a planet of their own, the shells fly in arcs pulled by the planets and
    asteroids; you aim by turning the phone like a steering wheel.
  - **Turkey Trot**, played by voice alone: "bo-bo-bo" drives a flock of turkeys down the lane, a higher note jumps
    the hay, long "oo-ooh" strokes swim the pond, a long "oo-oo-oo" calls the strays.
  - **Air Hockey**: the phone is a paddle guarding your goal. Tilt it to move, the round button catches the puck and
    aims the shot, and a raspberry blown into the phone speeds up your puck.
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
- [Phone as a microphone](#phone-as-a-microphone) · [the audience and reactions](#the-audience-and-reactions)
- [Games](#games): [Voice Race](#voice-race) · [Hunt](#hunt) · [Planets](#planets) · [Turkey Trot](#turkey-trot) ·
  [Air Hockey](#air-hockey)
- [Interface language](#interface-language)
- [Under the hood](#under-the-hood)
- [Authors](#authors)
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
3. Singers scan it, install the Cat RaOke app and press **Connect the phone**. Up to 4 microphones at a time; any
   number of others can join as [spectators](#the-audience-and-reactions) to cheer the singers on and play the
   [games](#games).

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
- If the voice sounds the same in places that hold different lines — most often a chorus sung once more than the
  lyrics write it — the song's page warns and names those places: listen there, add the repeat to the lyrics and
  re-time them, or hide the warning if the lines are right.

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

**The app's main screen** (3.3), top to bottom: the connection (a light and the state, the name and the karaoke's
address, "Connect" / "Disconnect"; while connected the name and address fold into a line, and "Change" opens them),
then how the phone takes part, "Microphone" or "Spectator" (a pick works at once, even without disconnecting), and what
it is doing now, and below, "Games": a game's tile lights up while that game is open on the karaoke screen.

**Getting the app.** Download `karaoke-mic.apk` from the [latest release](https://github.com/yuri-parfentcov/cat-raoke/releases/latest) into the `data\app\` folder (the
command is in the [installation steps](#steps)) and the `/app` page offers it to phones. Android 7.0 or newer.
You can also build the app yourself: `.venv\Scripts\python tools\build_app.py` (needs JDK 17 and the Android SDK) puts
the APK in place. Your own build is signed with your own key (made on the first build in `android\keystore\`; keep
it), so it cannot be installed over the app from the release: uninstall that one on the phone first.

<details>
<summary><b>What each app version adds</b></summary>

An older app still works as a microphone; the newer features need the version in the table. Update it from the QR
code in the player (📱) or on a game's page.

| App | Adds |
|---|---|
| 1.5 | the race's steering wheel |
| 1.7 | the race car's engine as vibration |
| 1.9 | the race's note played on the phone |
| 2.0 | the hunt's gun |
| 3.0 | the planets' cannon |
| 3.1 | reactions, the Spectator role, maracas, lighter and ovation |
| 3.2 | rating a song from 1 to 5 |
| 3.3 | the new main screen; the hunt's "ammo crate" screen |
| 3.4 | spectators join the games |
| 3.5 | Turkey Trot: the phone shows which sound the flock needs |
| 3.6 | the hunt and Turkey Trot fill the whole phone screen, without Android's status bar and buttons |
| 3.7 | Turkey Trot: tuning your voice and the 🎚️ button; the lighter no longer turns on the flashlight |
| 3.8 | the air hockey's paddle |
| 3.9 | the air hockey: the phone's map of the table shows how wide the goals are |
| 3.10 | a game's screen opens once, never a second copy; the phone buzzes only for its own game |
| 3.11 | the hunt's Start button on the phone, like the other games |

</details>

**How it works.** The phone streams its sound to the server over Wi-Fi. The server finds the pitch of the voice and,
from the music the phone hears through the speakers, every delay on the way (Wi-Fi, TV, Bluetooth). On screen each
singer's voice is drawn over the notes, with a score (0–10,000) and ratings such as "Perfect!"; at the end of the song
there are results. Best scores are on the song's page and on the Warm-up page. Up to 4 singers, each in their own
colour.

**Tips.** The music must play from speakers: in headphones the phone cannot hear it and cannot sync. Hold the phone
like a microphone, close to your mouth. The phone does not amplify your voice — it is not a PA system.

To test without a phone, `tools\virtual_phone.py` plays a singing phone (see the top of the file).

### The audience and reactions

While one sings, the others can cheer them on, from their phones straight to the screen (app 3.1 or newer).

- **Reactions**: ❤️ 👏 🔥 😂 😮 👎 float up the right edge of the screen with the sender's name. 👏 sounds an ovation
  from the speakers: the more claps at once, the bigger the crowd. Microphones have them too, and so does the guests'
  `/party` page (no app needed).
- **Spectator**, a role in the app: pick "Spectator" instead of "Microphone" on its main screen. The phone connects
  without a microphone and takes no singer's place, so there can be any number of spectators (up to 50). After their
  song a singer can pick "Spectator" to free the microphone without disconnecting.
- **Spectators play too** (app 3.4): when a game is open on the karaoke screen, its tile lights up for a spectator
  (and a "play" button on the maracas screen). Tap it: the phone takes a free player's place (there are 4, shared
  with the microphones), opens the game, and becomes a spectator again when the game closes on the screen. If all 4
  places are taken, the phone says so and stays a spectator.
- **🎶 Maracas**: shake the phone to the beat. It sounds like maracas, both itself and from the karaoke's speakers
  (each player in their own place, left to right), and on the karaoke screen the hits land on the song's notes (a
  big ringed dot is on the beat). Bottom left, each maracas player's chip shows the share of hits on the beat.
- **🔥 Lighter**: hold the phone up during a slow song and sway. Its screen glows like a candle (not the flashlight:
  in a small room torches turn the evening into a morning party), and on the karaoke screen your flame sways with your
  phone in a sea of lights.
- **👏 Ovation**: shake the phone as hard as you can. The ovation meter on the left rises and applause sounds from the
  speakers: the harder the whole room shakes, the louder. The song's results show how high the meter went and how many
  reactions there were.
- **⭐ The room's rating**: when a song has played (at least halfway), five stars pop up on the phones. Rate it from 1
  to 5; you can change your mind while the vote is open. The spectators vote, so do the microphones that did not sing
  this song and the guests on the `/party` page; whoever sang sees "The room is rating your singing" and then the
  result. On the karaoke screen the results show the stars and the average, growing with each vote. The vote lasts 20
  seconds and ends sooner once everyone has voted; in a playlist the next song starts after it. With nobody to vote,
  there is no vote. Needs app 3.2.

## Games

For the guests who don't feel like singing, or for a break between songs. A game opens on the TV from **Games** in the
menu. While it is open, the connected phones switch to its controller by themselves, and the game's tile lights up on
the app's main screen. Up to 4 players: the 4 places are shared with the microphones, and a spectator takes a free one
with a tap (app 3.4). No game asks you to swing the phone: it stays in your hands.

| Game | The phone is | What you do | App |
|---|---|---|---|
| [Voice Race](#voice-race) | a steering wheel | tilt it to steer, hold the note to drive | 1.5+ |
| [Hunt](#hunt) | a gun | point and tap to shoot, turn the camera to the TV to reload | 2.0+ |
| [Planets](#planets) | a cannon's remote | drive with the stick, turn the phone to aim, wind the knob to set the range | 3.0+ |
| [Turkey Trot](#turkey-trot) | a microphone | "bo-bo-bo", a higher note and long "oo" drive a flock of turkeys | any; 3.5+ shows hints |
| [Air Hockey](#air-hockey) | a paddle | tilt it to slide along your goal, the round button catches the puck and aims, "prrr" speeds it up | 3.8+ |

Every game starts with **Start**, Enter or from a phone (the hunt: app 3.11+); **Stop** (Esc) and **Restart** (R) are
next to it, and so are the game's settings. The game screens fill the whole phone, without Android's status bar and
buttons (a swipe from the edge shows them for a moment).

### Voice Race

![Voice Race: four cars on a winding track seen from above; on top the note to hold (D#) and every driver's voice drawn over it, with how far off each one is](docs/img/game-race.en.jpg)

A game for up to 4 players on the **Race** page (on the TV). The track is seen from above and made up anew each time
(**New track**; the same track number gives the same track again). The road is as wide as the number of players
needs.

- **The phone is the steering wheel.** Connect the phones as microphones (app 1.5 or newer): when the race page is
  open, the app shows the wheel by itself. Hold the phone sideways in both hands and turn it; the **Forward** and
  **Back** buttons on its screen pick the direction. Like a car's, the wheel unwinds by itself once you stop turning:
  to steer on, tilt the phone further, or bring it back to level and tilt again (going back to level turns nothing).
- **The voice is the gas.** The note to sing is shown on the TV and on the phone; any octave counts. The closer you are
  to the note, the faster the car; when you stop, it rolls to a halt. A thin strip above the track shows the note and
  draws every voice over it, like the notes in the player. The note changes every 20 seconds (10, 40 or never, in the
  settings) and every phone plays it in its driver's hand (app 1.9+; a tap on the note on the wheel screen plays it
  again before the race). If any racer's app is older, the TV plays it instead. While the note sounds, voices are not
  counted.
- **The phone vibrates like the car's engine** (app 1.7+): idling at 1000 rpm, and faster as the car speeds up (up to
  6000); the voice revs it before the start. 📳 on the wheel screen turns it off. While the engine runs, the server
  counts only sound clearly above the motor's hum, so the phone's own microphone does not take the motor for a voice.
- **Several singers in one room**: each phone counts only its own singer. If another phone hears the same note much
  louder, it is that phone's singer, not yours.
- Off the road is slow sand, beyond it a barrier; get away from it with **Back**. The first to finish 3 laps wins.
- Start with the **Start** button, the Enter key or Start on any phone. During a race **Stop** (Esc) takes the cars
  back to the start, **Restart** (R) begins a new countdown. **Accuracy** (easy, normal, strict) sets how close to the
  note counts as full gas, **Steering** (soft, normal, sharp) how sharply the car follows the tilt.
- A phone with an older app (no wheel) is marked on the screen: update the app from the QR code on the race page.

### Hunt

![Hunt: flying fish over a pond, four players' crosshairs in their colours, the ammo crates with their stickers in the corners, each player's score and rounds at the bottom](docs/img/game-hunt.en.jpg)

A game for up to 4 players on the **Hunt** page (on the TV): flying fish leap out of the pond in waves, whoever hits
one first scores. 5 waves a round, 3, 5 or 7 rounds, each faster than the last; **Fish** (slow, normal, fast) sets how
fast they fly and how long they wait to be shot. The cat from the logo waits through the countdown and pops out of the
grass after every wave: "Yummy!" with a fish skeleton if all the fish were shot, "I'm hungry!" with an empty dashed
fish if one got away.

- **The phone is the gun** (app 2.0 or newer): when the hunt page is open, the app shows the gun by itself. Point the
  phone's top edge at a fish — a crosshair in the player's colour follows it on the TV. Fire with a tap on the "fire
  zone" at the bottom of the phone's screen (it is ringed with a dashed line) or a volume key; the phone kicks back.
- **Three shots a magazine. To reload, turn the phone's back camera to the TV** (like taking a picture of it) and
  hold still for a moment: the camera sees the four ammo crates in the corners of the screen, the phone clicks twice,
  the magazine is full. The first reload also teaches the gun where the screen is, so load it before shooting. The
  crates' stickers are what the camera looks for: nothing ever covers them.
- Shoot from where you reloaded: if you walk across the room, reload again. A slight miss corrects itself a little
  with every shot near a fish.
- The phone's gun screen shows an "ammo crate": the camera's window (what it sees and how many crates it found:
  "crates seen: 2 of 4" means the TV is not all in the picture, so step back or turn), the rounds in the magazine
  ("2 of 3", "Loaded" / "Empty!" / "Not loaded") and how to reload. Below it is the fire zone, which says why the gun
  does not fire when it does not (app 3.3).
- **Crates** (large, medium, small) sets their size. The smaller the TV and the farther the sofa, the larger they
  need to be: large ones work for a 43" TV from 3 m or a 55" from 3.5 m, medium ones for a 55" from 2.6 m, small ones
  only up close and in good light. After a change everyone reloads.
- **Full screen** moves the crates: everyone reloads after it. Start with **Start**, Enter or from a phone (3.11+), **Stop** (Esc),
  **Restart** (R).
- Nothing new is installed for it: the computer finds the stickers in the camera's frames itself, the phone sends a
  black-and-white frame only while it reloads.

### Planets

![Planets: four planets in the corners with a cannon on each; shells in flight, an asteroid knocked off course with its dotted path and the cross where it will fall](docs/img/game-planets.en.jpg)

A game for up to 4 players on the **Planets** page (on the TV): quarters of planets sit in the screen's corners, one
per player, each with a self-propelled cannon on it. It is almost 3D: the planets are domes bulging toward you, a shell
flies up in an arc toward the viewer and comes down anywhere on a surface — a slope, a top, behind an enemy's back.
A shell's shadow on a planet shows where it is falling: see it, drive away.

- **The phone is the cannon's remote** (app 3.0 or newer): while the page is open, the app shows the cannon by itself.
  Hold the phone sideways. Nothing to switch: the stick on the left always drives the cannon over its planet and the
  phone always aims, so you can drive and aim at once.
- **Aim at a mark.** The phone, turned like a steering wheel, says which way. Hold it level and the arrow on the
  phone's map points at the middle of the field, where the fight usually is. Turn it right (the right edge down) and
  the arrow swings clockwise, left — anticlockwise: 2.5 degrees for every degree you turn it, up to 100° either way.
  Leaning it toward or away from you does nothing, so hold it however is comfortable. If you'd rather hold it a
  little crooked, **⟲ Level** takes the way you hold it now as straight. The map is wider than the TV — it includes
  the space past its edges where a shell may fly.
- **FIRE is a knob, like a volume knob**: put a finger on it and turn — the aim mark moves out from the cannon that
  way (clockwise farther, back nearer; three quarters of a turn reaches across the field, the phone clicks with
  vibration); lift the finger to shoot. Every shot starts from zero. Changed your mind — slide the finger far off the
  knob and lift it. Reloading takes 2.5 s; a shot let go during the reload goes by itself as soon as the cannon is
  ready.
- The game picks the arc by itself: the shell flies up toward you and comes down on the mark. The planets bend its
  path (the **Gravity** setting: weak, normal, strong), but the aim allows for that. The asteroids do not: they pull
  the shell off the mark — and the target may drive away while the shell flies. **Hint** sets what else the phone
  shows besides the mark: nothing, the start of the shell's path or all of it (with the asteroids' pull).
- Both the blast and the shrapnel hurt; a direct hit hurts more. You can hit yourself too.
- **Asteroids fly by on their own**, in from past the screen's edges, each at its own speed and size. They pull the
  shells toward themselves (the bigger, the harder), so a shot may be carried aside; the full path on the phone
  allows for that.
- **☄ Your own asteroid** (two a round) flies like a shell but stops right over the aim mark and pulls shells too:
  use it as a shield or to bend a shot. A shell that crosses an asteroid on the screen — any asteroid, your own too, at
  whatever height it hangs — hits it and explodes in the air.
- **Knock an asteroid down onto a planet.** A shell that hits an asteroid pushes it the way the shell was flying; a big
  one barely moves, so it takes several hits (its mass grows with the cube of its size). A pushed asteroid drifts on in
  a straight line, shown on the TV as a dotted course; if it is heading into a planet, the line turns that planet's
  colour and a cross marks where it will fall. Once it is over a planet and moving toward its middle fast enough, it
  falls and hits far harder than a shell — the bigger, the harder (the damage counts for whoever pushed it last). The
  other side can shoot it off course. A small asteroid is not pushed: one hit and it crumbles. Aim at an asteroid by
  putting the mark on it or on its way ahead: the shell is then aimed at its height.
- **Craters**: wherever a shell or an asteroid comes down, a crater is left. A cannon drives slower through it, and
  the more hits in one crater, the deeper it gets and the slower it is to cross (the deepest are nearly a crawl).
- The last cannon standing wins the round (or the healthiest one after 3 minutes). Play 3, 5 or 7 rounds; the final
  places go by wins, then by damage dealt.
- A lone player practises on a target rolling about the second planet. Before the start you can drive and shoot to
  warm up. Start with **Start**, Enter or from a phone; **Stop** (Esc), **Restart** (R).

### Turkey Trot

![Turkey Trot: four lanes with a flock of three turkeys each, hay bales, ponds and a grain bed; left of each lane the voice meter, above each flock the sound it needs now](docs/img/game-turkeys.en.jpg)

A game for up to 4 players on the **Turkey Trot** page (on the TV), played **by voice alone**: the phone is just a
microphone, any version of the app will do (3.5 and later also give hints). Everyone has a lane and a flock of three
turkeys; the winner is the one whose **whole** flock crosses the finish first: the last turkey counts, not the first.

- **First, tune your voice** in the warm-up: "bo-bo-bo" in your usual voice, then a few "bo!" higher, as for a jump.
  The turkeys learn **your note** and how high you reach, and everything is measured from your note, so a high and a
  low voice play alike. Under the QR code each player's name shows what to say now, then "✓ note A, jump from C". If
  your jump in tuning was small, the jump starts lower for you (down to 2 semitones above your note). The voice
  misheard? **🎚️** on the phone (app 3.7) or a click on the name on the TV tunes it again, even in a race.
  During a race your note follows your voice only a little: a jump that falls short does not drag it up.
- **🚶 Walk**: "bo-bo-bo" on your note, each syllable a step, the faster the quicker. Holding "o-o-o" just stamps.
- **⤴ Hay**: in front of a bale, jump to a note clearly above yours (3 semitones or more, or as tuned) and the turkeys hop over.
  Too early, or with no bale near, they hop on the spot with a question mark; walking into a bale gets a squawk.
- **🏊 Pond**: long strokes on your note, "oo-ooh… oo-ooh". Quick "bo"s in the water only splash.
- **📣 Gather**: with no commands the turkeys wander off to peck after three seconds. Hold a long "oo-oo-oo" in your
  own voice and they come running. No need to sing lower, though a long note below yours calls them too.
- **🌾 Grain bed**: on the grain they peck at once, so don't stop talking for a second.
- Anything that is none of the commands (a note between yours and a command) the turkeys don't understand: they gobble
  "Gobble-gobble?!" and question marks fly. Left of each lane, a voice meter shows where your note is now and where the
  jump zone is.
- A flock keeps together: those ahead wait for the stragglers, and while some are in the pond the rest stamp on the
  bank.
- **The phone gives hints** (app 3.5): in big letters, which sound the flock needs now ("bo-bo-bo", "Higher!",
  "oo-ooh…", "oo-oo-oo, long", "Keep talking!"), how the screen heard the last syllable (your note / higher / lower / not
  understood) and how many turkeys are with the flock, wandered off and home. A spectator can play too, taking a
  free place as in the other games. From 3.7 the phone also leads the tuning and, at a bale, says from which note
  the jump starts.
- Other voices don't get in the way: every phone hears everyone, its own player the loudest, so a sound another phone
  hears louder at that moment is that phone's player's.
- The race ends 40 seconds after the first flock gets home. The results show the times, how often the turkeys didn't
  understand and how often they wandered off. The course is new every time (**New track**), short, normal or long;
  **Accuracy** sets how exactly the notes must be hit. Start with **Start**, Enter or from a phone; **Stop** (Esc),
  **Restart** (R), **New track** (N).

### Air Hockey

![Air hockey: four goals on the sides of the table, a paddle in front of each; Anna has caught the puck, dots show the curve her shot will take, and the bar under her name is her raspberry boost](docs/img/game-hockey.en.jpg)

A game for up to 4 players on the **Air hockey** page (on the TV). Everyone guards a goal on their own side of the
table: the first player gets the left side, then come right, bottom and top; an empty side is a wall. The phone is the
paddle (app 3.8+). A phone alone plays against the computer.

- **Move**: hold the phone sideways like a steering wheel; tilting it moves the paddle along your goal. With the
  phone's right edge down, the top and bottom paddles go right and the left and right ones go down. **⇅ Reverse** on
  the phone turns that around, and **⟲ Level** makes the way you hold the phone now the middle.
- **Hit**: the paddle's slanted edges send the puck sideways, and the paddle's movement as it hits adds speed and spin.
- **Catch**: the round button on the phone is the puck. Press it as the puck touches the paddle or is just about to,
  and the paddle holds it while your finger stays on the button (2.5 s at most). Too early or too late is a miss, and
  the button rests for a moment.
- **Shoot**: where your finger is on the button is where the shot strikes the puck, as in billiards: left or right of
  the middle and it curves that way, higher hits harder, lower softer. While you hold it, the TV shows its path in
  dots; lift your finger to shoot.
- **💨 Boost**: blow a raspberry into the phone, a "prrr" with your lips. The louder and longer, the faster your puck
  flies, but only the puck you hit last. Each puff also nudges it slightly off course, and a puck stuck going back and
  forth between walls gets pushed toward a rival's goal. The bar under each name on the TV shows the boost. Other
  players' raspberries don't count for you: each phone hears everyone, but its own player loudest. If your raspberry
  isn't recognized, set **Boost** to "any sound", or turn it off.
- **Goals and lives**: let a goal in and you lose a life, and the puck is served to you. Out of lives, you are out and
  your goal closes. The last one left wins; the results show how many each scored, let in and saved.
- **The phone shows** your side, lives and goals and a small map of the table, gives hints (when to press, how to
  aim, when your puck can be boosted) and buzzes on hits, catches and goals; the vibration can be turned off.
- **Settings** on the page: **Lives** (3, 5 or 7), **Speed**, **Goals** (narrow to very wide), **Sensitivity** (how
  far to tilt the phone to reach the edge: 20°, 30° or 45°), **Boost** (raspberry, any sound, off) and **Bot** (off,
  weak, medium, strong). Before the start everyone can warm up: goals don't count yet. Start with **Start**, Enter or
  from a phone; **Stop** (Esc), **Restart** (R).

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
  web/               the site: FastAPI + Jinja2 + htmx; presence.py — who is connected; pin.py — the PIN;
                     race.py, hunt.py, planets.py, turkeys.py, hockey.py — the games' pages (the games run in
                     static/*.js)
  live/              phone microphones: voice pitch, sync by the music, /ws/phone, /ws/stage; the race relay;
                     the hunt's guns (hunt.py: the crates' stickers in a camera frame → the aim)
  control/           the tray app (Qt) and its API on 127.0.0.1:8090
  i18n/              interface languages
android/             the phone app (Kotlin); android/keystore/ — the signing key (not in git)
tools/               build_app.py — build the APK; virtual_phone.py — test without a phone;
                     readme_screens.py — the README's screenshots, taken on a demo library
docs/                the README's pictures; diagrams.py draws the diagrams
branding/            the logo and icon; make_assets.py makes every picture from them
                     (hunt/: the hunt's cat, fish and reeds; make_hunt_assets.py cuts them for the game;
                     turkeys/: the turkeys, the course and the cat judge, make_turkeys_assets.py;
                     turkeys/sounds/: real turkey calls, public domain and CC0, make_turkeys_sounds.py)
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

## Authors

Cat RaOke is made by Yuri Parfentcov and the studio Zen Republic Digital Agency.

- **Yuri Parfentcov**: [@yuri-parfentcov](https://github.com/yuri-parfentcov), <yuri.parfentcov@gmail.com>
- **Zen Republic Digital Agency**: [zenrepublic.agency](https://zenrepublic.agency), <info@zenrepublic.es>

Bugs and ideas go to [Issues](https://github.com/yuri-parfentcov/cat-raoke/issues); anything else, by email.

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
