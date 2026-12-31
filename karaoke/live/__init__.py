"""Phones as microphones: each phone streams its microphone to the server over Wi-Fi; the server finds the pitch of
the voice and where in the song it belongs, and sends that to the player (the "stage"), which draws it over the notes.

Nothing here needs low latency: the voice is not played back, only measured. The phone hears the music from the
speakers, and that is how the server learns every delay on the way (TV, Bluetooth speakers, Wi-Fi, the phone's
buffers) without any calibration: see `sync.py`.

Protocol (version 1), all over WebSockets on the web server's port:

Phone — ``/ws/phone``
  phone → server, first message (text, JSON):
    {"type": "hello", "proto": 1, "id": "<stable per install, e.g. a UUID>", "name": "<shown on screen>",
     "rate": 16000, "app": <the app's versionCode; 1.5+>}
  server → phone: {"type": "welcome", "slot": 1..4, "color": "#rrggbb", "name": "..."}
               or {"type": "error", "error": "<Russian text for the screen>"} and the socket closes.
  phone → server, audio (binary): 8 bytes little-endian int64 = stream index of the first sample (samples since the
    phone started capturing; it never goes back, a jump = lost audio), then 16-bit little-endian mono PCM at `rate`.
    20–100 ms per message.
  server → phone: {"type": "ping", "s": <server time>}
  phone → server: {"type": "pong", "s": <echo of s>, "k": <stream index of the sample being captured right now>}
    Answer at once. `k` from AudioRecord.getTimestamp(): framePosition + (now − nanoTime)·rate/1e9.
  server → phone, about once a second: {"type": "status", "playing": bool, "song": "<artist — title>" | null,
    "synced": bool, "level": <dBFS>, "warmup": bool (the warm-up page is listening to this phone)}
  phone → server, optional: {"type": "name", "name": "..."}
  phone → server: {"type": "react", "kind": "heart" | "clap" | "fire" | "laugh" | "wow" | "boo"} — a reaction on the
    player's screen (app 3.1+; the guests' /party page sends the same as POST /party/react, kind and singer). A sender
    may send 5 at once, then 2.5 a second; more are dropped.
  phone → server, the phone shaken or held up (app 3.1+, FanActivity; a microphone may too, between its songs):
    {"type": "shake", "s": 0..1}  — a shaker's hit (maracas: the phone sounds it, and so does the player page that
                                    sounds the applause), how hard; 8 at once, 12/s
    {"type": "cheer", "e": 0..1}  — applause by shaking: how hard, about 5 times a second; 0 = stopped
    {"type": "light", "on": bool, "a": degrees −90..90} — a lighter held up (a flame on its screen), its sway from
      upright (its top to the right: +), about 15 times a second; on false = put down
    (the ends — cheer 0, light off — always go through; more than the limits is dropped)
  The room's rating of the song that just ended (app 3.2+; any phone, a spectator too):
    server → phone: {"type": "vote", "phase": "open", "id", "title": "<artist — title>", "singers": [names sang into
                     the phones], "left": s, "sang": bool (this phone sang it: it does not vote, it sees the result),
                     "mine": its stars so far, 0 none}   (also on joining while a vote is open)
                    {"type": "vote", "phase": "closed", "id", "n": votes, "avg": 1..5 | null}
    phone → server: {"type": "vote", "id", "stars": 1..5} — again: changes them; 4 at once, then 1 a second
    The /party page: GET /party/vote → {"id", "title", "singers", "left", "mine"} or {"id": null, "last": {"id",
    "title", "n", "avg"} | null}; POST /party/vote (id, stars). Asking every few seconds makes it one who can vote.

  A spectator: the same socket, no microphone, no slot (any number of them up to MAX_FANS, besides the 4 microphones):
    hello {"type": "hello", "proto": 1, "id", "name", "app", "fan": true}   (no "rate": it sends no sound)
    server → phone: {"type": "welcome", "fan": true, "slot": 0, "num": n (stable per id), "color", "name"}
                 or {"type": "error", "error"} (the audience is full) and the socket closes.
    Then only "react", "shake", "cheer", "light", "vote" and "name"; no pings, no status, no games' state.
    Which games are open on the screen (app 3.4+), on joining and whenever a game page opens or closes:
      server → phone: {"type": "games", "race": id | null, "hunt": id | null, "planets": id | null,
                       "turkeys": id | null, "hockey": id | null}
    A game needs a player's place (one of the 4 slots): the app takes one by reconnecting as a microphone, and goes
    back to the audience when the game closes.

Stage (the browser player) — ``/ws/stage``
  stage → server, on play / pause / seek / mix change and every 2 s while playing:
    {"type": "playback", "song": <song id>, "pos": <seconds>, "playing": bool, "mix": 0..1 (share of the original
     with vocals), "out_lat": <AudioContext output latency, s>}
    Several player pages may be open: the one that last reported "playing" counts until it pauses or closes.
  server → stage: {"type": "phones", "list": [{"slot", "name", "color", "connected", "synced", "level",
                                                "wheel" (the app has the race wheel),
                                                "tone" (the app plays the race's note itself: 1.9+),
                                                "gun" (the app is the hunt's gun: 2.0+), "cal" (the server can
                                                aim that gun: it has seen the crates since the last reset),
                                                "planets" (the app has the planets game's cannon: 3.0+),
                                                "hockey" (the app has the air hockey's paddle: 3.8+)}],
                   "fans": the number of spectators}
                    ("synced": the phone hears the music and the lock holds right now)
                  {"type": "pitch", "slot": n, "song": id, "synced": bool,
                   "f": [[song seconds, MIDI or null, level dBFS], ...]}   (100 frames a second, sent 10 times a second)
                    ("synced": the times include the phone's measured delay — now or from earlier; false = only
                     what the stage and the phone's clock say, possibly a few hundred ms late)
                  {"type": "react", "kind", "name": the sender's, "color": a phone's | null (a guest),
                   "sound": bool} — to every page that reported playback; "sound" on one of them (the one playing,
                   else the last to report): there "clap" sounds an ovation
                  {"type": "fan", "id": "f<n>" (a spectator) | "p<slot>" (a microphone), "name", "color",
                   "what": "shake", "s"  |  "what": "cheer", "e"  |  "what": "light", "on", "a",  "sound": bool}
                    — to the same pages: a shaker's hit (the page places it in song time on the notes: on a note's
                    start = on the beat), the shaking for the ovation meter (the loud page sounds the room's level),
                    a lighter swaying among the others
  The room's rating: at the end of a song played at least half through, the player page asks for a vote
  stage → server: {"type": "vote", "cmd": "open", "song": id, "singers": [{"slot", "name"}] (sang into the phones)}
                  {"type": "vote", "cmd": "close"} — the time is up (VOTE_S; sooner once everyone has voted); the page
                    leaving, or another page opening one, closes it too
  server → stage: {"type": "vote", "phase": "skip"} — nobody can vote (no phones, no /party page lately): no vote
                  {"type": "vote", "phase": "open", "id", "left": s, "voters": who can vote, "n", "avg", "dist"}
                  {"type": "vote", "phase": "tally", "id", "voters", "n", "avg", "dist": [votes for 1★ … 5★]}
                  {"type": "vote", "phase": "closed", "id", "n", "avg", "dist"}  — only to the page that opened it

  The warm-up page (/warmup) is a stage that never reports playback; it asks for a phone's voice instead:
  stage → server: {"type": "listen", "slot": n | null (all), "for": "race" | "turkeys" | "hockey" (a game: the phones
                   are not told "warmup")}   ·   {"type": "listen", "off": true}
  server → stage: {"type": "voice", "slot": n, "now": <server clock at sending, s>,
                   "f": [[server time the sound was captured, MIDI or null, level dBFS], ...]}
                    (with or without a song; MIDI is the plain pitch above silence, unsmoothed: no music to tell
                     the voice from. The page places a frame at its own now − (now − time).)
                    While an air hockey page listens, each frame has two numbers more: [time, MIDI, dBFS, low, rough] —
                    the share of the sound below 400 Hz and how deep its loudness flaps 15–60 times a second
                    (pitch.timbre_of: what tells a raspberry blown into the phone from speech)

  The race page (/race, static/race.js) runs a game: the phones are steering wheels and the voice is the gas. It
  listens to every phone ({"type": "listen", "slot": null, "for": "race"}: the phones are not told "warmup") and
  stage → server: {"type": "race", "id": "<page session>", "phase": "lobby" | "count" | "run" | "done",
                   "note": MIDI to hold (any octave counts) | null, "next": the next note | null,
                   "next_in": s until it | null, "laps": n,
                   "players": {"<slot>": {"lap", "place", "gas": 0..1, "cents": off the note | null, "done",
                                          "rpm": the engine's revs for the vibration (1000 idle … 6000, 0 off)}},
                   "tone": [request number, MIDI] | null — the phones play this note now (a new number: play it;
                           sent for a moment after the page asks, when every racing phone can: else the TV plays)}
                  (on every change and a few times a second while racing) · {"type": "race", "phase": "off"}
  server → phone: {"type": "race", "id", "phase", "note", "next", "next_in", "laps", "n": racers, "tone",
                   "me": that phone's line | null (not racing: joined late)}   ·   {"type": "race", "phase": "off"}
                  (also right after "welcome" when a race page is open)
  phone → server: {"type": "steer", "a": -1..1 (wheel turned left … right), "dir": 1 | -1 (forward / back)}
                    (when it changes, up to ~30 a second, and every 0.2 s)   ·   {"type": "race", "cmd": "start"}
  phone → server: {"type": "engine", "on": true | false} — the race's engine: the phone vibrates (app 1.7+; on change
    and every second while on). Its microphone hears the motor: meanwhile a voice must be clearly above the hum
  phone → server: {"type": "tone", "k": stream index, "n": samples} — the phone plays the note from k (app 1.9+): its
    microphone hears it, so those frames are no voice
  server → race page: {"type": "steer", "slot", "a", "dir"}   ·   {"type": "race_cmd", "slot", "cmd": "start"}

  The hunt page (/hunt, static/hunt.js) runs another game: the phones are guns (app 2.0+), ducks fly on the screen.
  Its four corners hold ammo crates with stickers (hunt.py: sticker(i), 0 top left, then clockwise); a reload is a
  phone's back camera turned to the TV: the stickers in its frame tie the phone's orientation to points of the screen.
  stage → server: {"type": "hunt", "id": "<page session>", "phase": "lobby" | "count" | "run" | "done",
                   "marks": {"<sticker 0..3>": [[x, y] × 4: its corners from its top left, clockwise; 0..1 of the
                                                 game's field (the picture the whole TV shows when full screen)]},
                   "players": {"<slot>": {"ammo", "max", "score", "place", "hits"}}}
                  (on every change and a few times a second) · {"type": "hunt", "phase": "off"}
                  Stickers that move (the field changed size) forget every gun's aim: all reload.
  server → phone: {"type": "hunt", "id", "phase", "n": hunters, "me": that phone's line | null, "cal": bool}
                  · {"type": "hunt", "phase": "off"}   (also right after "welcome" when a hunt page is open)
  phone → server: {"type": "aim" | "shot", "q": [w, x, y, z]} — which way the phone is turned (Android's game
                    rotation vector: the phone's axes → the world's); the barrel is the phone's top edge (+y).
                    "aim" up to 40 a second and every 0.2 s; "shot" on the trigger (a tap, a volume key)
                  {"type": "gun_frame", "jpeg": base64, "q": as above, at the frame,
                   "cam": {"w", "h", "fx", "fy", "cx", "cy" (pixels of that frame), "rot": the sensor's
                           SENSOR_ORIENTATION 0/90/180/270}} — a reload: the back camera turned to the TV, held still
                  {"type": "gun_reset"} — the phone's orientation sensor started over: its aim no longer holds
                  {"type": "hunt", "cmd": "start"} — the start button (app 3.11), in the lobby and after a hunt
  server → phone: {"type": "gun_cal", "ok": bool, "seen": stickers found, "c": [x, y, z] where the TV is (a world
                   direction, when ok)}
  server → hunt page: {"type": "aim" | "shot", "slot", "x", "y"} (0..1 of the field; null: the gun is not
                   loaded yet)   ·   {"type": "gun_cal", "slot", "ok", "seen"}   ·   {"type": "hunt_cmd", "slot", "cmd": "start"}

  The planets page (/planets, static/planets.js) runs a third game: an artillery duel between planets in the screen's
  corners, seen from above; the shells fly up toward the viewer and fall back on the mark they were aimed at, unless an
  asteroid's pull takes them off it. The phones (app 3.0+) drive the cannons with a joystick and aim them, both at
  once: the phone turned like a steering wheel says which way, the knob how far (the page works out the arc, through
  the planets' pull).
  stage → server: {"type": "planets", "id": "<page session>", "phase": "lobby" | "count" | "run" | "break" | "done",
                   "round", "rounds", "left": s of the round,
                   "map": {"a": the field's width per its height,
                           "planets": [[x, y, radius, owner's slot (0 none), look 0..3], …],
                           "tanks": [[slot (0: the practice target), x, y, hp], …], "rocks": [[x, y, radius], …]}
                           (x, y: in the field's heights, 0..a and 0..1, y down),
                   "players": {"<slot>": {"hp", "max", "wins", "rocks": asteroids left, "reload": s until the next
                                          shot, "place", "dmg", "alive",
                                          "aim": {"az": degrees on the screen (0 right, 90 down), "el": degrees above
                                                  it (the barrel, as worked out for the mark), "power": the knob,
                                                  "path": [[x, y], …] where the shell would fly (as long as the page's
                                                          hint allows: maybe none)} | null}}}
                  (on every change and a few times a second) · {"type": "planets", "phase": "off"}
  server → phone: {"type": "planets", "id", "phase", "round", "rounds", "left", "map", "n": players,
                   "me": that phone's line | null}   ·   {"type": "planets", "phase": "off"}
                  (also right after "welcome" when a planets page is open)
  phone → server: {"type": "tank", "j": [x, y] (the joystick: −1..1, x right, y up) | null,
                   "tilt": [the roll: right edge down, degrees from level; 0 (unused)] — the way: from the
                           planet's centre to the field's middle, turned 2.5° clockwise a degree of roll (at most
                           100° either way) | null (not aiming), "charge": how far the knob is turned, 0..1 (0: let go), while aiming
                           | null, "rock": true when the next shot is an asteroid (the path shown is its flight)}
                    (on change up to ~30 a second, and every 0.2 s)
                  {"type": "fire", "tilt": as above, "power": the knob, 0..1, "what": "shell" | "rock" (an asteroid)}
                  (the mark: from the cannon that way, 0.2 + power × (the field's diagonal − 0.2) far)
                  {"type": "planets", "cmd": "start"}
  server → planets page: {"type": "tank", "slot", "j", "tilt", "charge", "rock"}   ·   {"type": "fire", "slot", "tilt", "power",
                   "what"}   ·   {"type": "planets_cmd", "slot", "cmd": "start"}

  The turkey race page (/turkeys, static/turkeys.js) runs a fourth game, by voice alone: each phone drives a flock of
  three turkeys along its lane ("bo-bo-bo" on one's own note walks, a note above it jumps the hay, long strokes swim,
  a long note below it calls the strays). It listens to every phone ({"type": "listen", "slot": null, "for":
  "turkeys"}) and works the voice out itself.
  stage → server: {"type": "turkeys", "id": "<page session>", "phase": "lobby" | "count" | "run" | "done", "n": racers,
                   "players": {"<slot>": {"place", "need": what the flock needs now — "walk" | "swim" | "jump" |
                                          "gather" | "keep" (on the grain: keep talking) | "done" | "wait",
                                          "note": the player's own note (MIDI) | null (not learnt yet),
                                          "jump": the note a jump starts from (MIDI) | null,
                                          "tune": tuning the voice now — "own" (say "bo-bo-bo" in your usual
                                                  voice) | "high" ("bo!" higher, as for a jump) | null (tuned),
                                          "zone": what the last syllable was — "own" | "high" | "low" | "odd" | null,
                                          "flock": turkeys with the flock, "strays", "in": home, "done",
                                          "time": s to bring them all home | null}}}
                  (on every change and a few times a second) · {"type": "turkeys", "phase": "off"}
  server → phone: {"type": "turkeys", "id", "phase", "n", "me": that phone's line | null}
                  · {"type": "turkeys", "phase": "off"}   (also right after "welcome" when the page is open)
                  The app shows "need" from 3.5 (TURKEYS_APP), "tune" and "jump" from 3.7; any app plays: the game
                  needs only the microphone.
  phone → server: {"type": "turkeys", "cmd": "start" | "tune" (the 🎚️ button, 3.7: learn my voice afresh)}
  server → turkeys page: {"type": "turkeys_cmd", "slot", "cmd": "start" | "tune"}

  The air hockey page (/hockey, static/hockey.js) runs a fifth game: up to four paddles guard goals on the sides of
  a rectangle. A phone (app 3.8+) moves its paddle along its side by tilting (like a steering wheel); its round
  button catches the puck when pressed as it touches or nearly touches the paddle, holds it while pressed, and the
  finger's place on the button is the point of the puck the shot goes into (its spin: it curves; above or below the
  middle: harder or softer); let go, the shot. A raspberry blown into the phone speeds up the puck its player sent.
  It listens to every phone ({"type": "listen", "slot": null, "for": "hockey"}) and works the voice out itself.
  stage → server: {"type": "hockey", "id": "<page session>", "phase": "lobby" | "count" | "run" | "goal" | "done",
                   "lives": each player's lives at the start, "tilt": the tilt that takes a paddle to an end of
                   its side (degrees, the screen's setting), "goal": a goal's width (field heights, the screen's
                   setting), "a": the arena's width per its height,
                   "bot": true when the computer plays the next side (a phone alone; not in "players"),
                   "players": {"<slot>": {"side": "left" | "right" | "bottom" | "top", "lives": left, "goals": scored,
                                          "lost": let in, "place", "alive",
                                          "hold": s the puck may still be held (it is held now) | null,
                                          "own": the puck is this player's (it hit it last: its voice speeds it up),
                                          "puff": 0..1 the boost its voice gives now,
                                          "hits": the paddle's touches so far (the phone buzzes on each)}}}
                  (on every change and a few times a second) · {"type": "hockey", "phase": "off"}
  server → phone: {"type": "hockey", "id", "phase", "lives", "tilt", "goal", "a", "bot", "n": players (the bot too),
                   "me": that phone's line | null}
                  · {"type": "hockey", "phase": "off"}   (also right after "welcome" when the page is open)
  phone → server: {"type": "paddle", "tilt": the roll, its right edge down, degrees from level (the phone's
                   "reverse" turns the sign)}
                    (on change up to ~30 a second, and every 0.2 s)
                  {"type": "grip", "on": bool (the button held / let go), "at": [x, y] — where the finger is on the
                   button: −1..1 from its middle, x right, y up (the point of the puck the hit goes into)}
                    (on press, on release, and while held as the finger moves, up to ~30 a second)
                  {"type": "hockey", "cmd": "start"}
  server → hockey page: {"type": "paddle", "slot", "tilt"}   ·   {"type": "grip", "slot", "on", "at"}
                   ·   {"type": "hockey_cmd", "slot", "cmd": "start"}

The page with the Android app is /app (the player shows it as a QR code: /api/live/join).
"""
