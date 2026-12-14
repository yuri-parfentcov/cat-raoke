"""Phones as microphones: each phone streams its microphone to the server over Wi-Fi; the server finds the pitch of
the voice and where in the song it belongs, and sends that to the player (the "stage"), which draws it over the notes.

Nothing here needs low latency: the voice is not played back, only measured. The phone hears the music from the
speakers, and that is how the server learns every delay on the way (TV, Bluetooth speakers, Wi-Fi, the phone's
buffers) without any calibration: see `sync.py`.

Protocol (version 1), all over WebSockets on the web server's port:

Phone — ``/ws/phone``
  phone → server, first message (text, JSON):
    {"type": "hello", "proto": 1, "id": "<stable per install, e.g. a UUID>", "name": "<shown on screen>",
     "rate": 16000}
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

Stage (the browser player) — ``/ws/stage``
  stage → server, on play / pause / seek / mix change and every 2 s while playing:
    {"type": "playback", "song": <song id>, "pos": <seconds>, "playing": bool, "mix": 0..1 (share of the original
     with vocals), "out_lat": <AudioContext output latency, s>}
    Several player pages may be open: the one that last reported "playing" counts until it pauses or closes.
  server → stage: {"type": "phones", "list": [{"slot", "name", "color", "connected", "synced", "level"}]}
                    ("synced": the phone hears the music and the lock holds right now)
                  {"type": "pitch", "slot": n, "song": id, "synced": bool,
                   "f": [[song seconds, MIDI or null, level dBFS], ...]}   (100 frames a second, sent 10 times a second)
                    ("synced": the times include the phone's measured delay — now or from earlier; false = only
                     what the stage and the phone's clock say, possibly a few hundred ms late)

  The warm-up page (/warmup) is a stage that never reports playback; it asks for a phone's voice instead:
  stage → server: {"type": "listen", "slot": n | null (all)}   ·   {"type": "listen", "off": true}
  server → stage: {"type": "voice", "slot": n, "now": <server clock at sending, s>,
                   "f": [[server time the sound was captured, MIDI or null, level dBFS], ...]}
                    (with or without a song; MIDI is the plain pitch above silence, unsmoothed: no music to tell
                     the voice from. The page places a frame at its own now − (now − time).)

The page with the Android app is /app (the player shows it as a QR code: /api/live/join).
"""
