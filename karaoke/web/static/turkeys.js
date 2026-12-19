/* Индюшачьи бега: a game for the TV. Each player has a lane and a flock of FLOCK turkeys; the voice is the only
   control, measured against the player's own note and jump, tuned in the lobby ("bo-bo-bo" in one's usual voice, then
   "bo!" higher; the phone's 🎚️ or a click on the name tunes again): short syllables on one's note are
   steps (the quicker, the faster), long strokes "oo-ooh" swim the ponds, a clearly higher note jumps the hay bales,
   a long lower note calls back the turkeys that wandered off — and they do wander off and peck when nobody talks to
   them, at once on the grain bed. Anything else: the turkeys gobble back and question marks fly. A flock is home when
   its last turkey is over the line: the first flock home wins.
   The phones are plain microphones: the server passes every phone's voice frames ("voice") to this page and this
   page's state ("turkeys") to the phones. */
(function () {
  'use strict';

  function $(id) { return document.getElementById(id); }
  function clamp(x, a, b) { return Math.max(a, Math.min(b, x)); }
  function now() { return performance.now() / 1000; }
  function esc(s) {
    return String(s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; });
  }
  function put(el, html) { if (el._h !== html) { el._h = html; el.innerHTML = html; } }
  function median(a) { var v = a.slice().sort(function (x, y) { return x - y; }); return v[v.length >> 1]; }
  function rng(seed) {  // mulberry32
    var a = seed >>> 0;
    return function () {
      a = (a + 0x6D2B79F5) >>> 0;
      var t = a;
      t = Math.imul(t ^ (t >>> 15), t | 1);
      t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  // ---------- settings (this screen) ----------
  // semitones from the player's own note: [one's note within, a command (higher / lower) from]; between: not understood
  var LEVELS = { easy: [2.5, 3.0], normal: [2.0, 3.0] };
  // the course: its length (in turkeys) and how many of each obstacle
  var COURSES = { short: { len: 24, bale: 2, pond: 1, grain: 1 }, normal: { len: 33, bale: 3, pond: 2, grain: 1 },
                  long: { len: 44, bale: 4, pond: 2, grain: 2 } };
  var LS_KEY = 'karaoke.turkeys';
  var cfg = { level: 'normal', course: 'normal', sound: true };
  try {
    var saved = JSON.parse(localStorage.getItem(LS_KEY) || 'null');
    if (saved) for (var key in saved) if (key in cfg) cfg[key] = saved[key];
  } catch (e) { /* ignore */ }
  if (!LEVELS[cfg.level]) cfg.level = 'normal';
  if (!COURSES[cfg.course]) cfg.course = 'normal';
  function save() { try { localStorage.setItem(LS_KEY, JSON.stringify(cfg)); } catch (e) { /* ignore */ } }

  // ---------- the rules (distances in turkeys: a body is 1) ----------
  var FLOCK = 3;
  var STEP_D = 0.36;          // a step
  var TOGETHER = 2.2;         // a turkey walks no further than this ahead of the last one of its flock (it waits)
  var SWIM_V = 1.15;          // a second of a stroke
  var STROKE_IN = 0.22;       // s of a held note before a stroke pulls (shorter: floundering)
  var STROKE_MAX = 1.6;       // s: a stroke pulls no longer
  var TRAMPLE = 0.5;          // s: a note held on land past this — the turkeys stamp on the spot
  var TK = 1.6;               // a turkey's picture is this tall (and ~1.1 times as long): its beak is BLOCK ahead of it
  var BLOCK = 0.78;
  var HOP_REACH = 1.4;        // a hay bale this near the beak is jumped over (further: a hop on the spot, "?")
  var GATHER_S = 0.45;        // s of a held note (one's own or lower: nobody has to sing low) to call the strays back
  var IDLE_S = 3.2;           // s without a command: the turkeys start to wander off …
  var GRAIN_IDLE = 0.8;       // … on the grain bed at once
  var STRAY_EVERY = 1.3;      // s between two turkeys wandering off
  var WANDER_V = 0.7, RUN_V = 3.2;
  var FINISH_WAIT = 40;       // s the others get after the first flock is home
  // whose voice: every phone hears every player, its own the loudest (Android sets a voice microphone's sensitivity
  // the same on every phone, so the levels compare as they are). A moment another phone hears BLEED_DB louder, within
  // BLEED_WIN, is that phone's player — whatever note the far phone makes of it: its pitch finder often hears another
  // note, an octave off or none (the old rule, "the same note 7 dB louder", let a third of a neighbour's syllables in)
  var BLEED_DB = 3, BLEED_WIN = 0.05;
  // tuning, each player: TUNE_OWN syllables on one note give one's note, then TUNE_UP syllables at least UP_MIN above
  // it give how high one jumps (a "bo" wanders a semitone and a half either way: less is no jump); see zones
  var TUNE_OWN = 4, TUNE_UP = 2, UP_MIN = 2;
  // one's note follows the voice in a race only from syllables this near it, and no further than DRIFT_MAX from where
  // it was tuned: a jump that falls short must not drag it up (the next one would have to be higher still)
  var DRIFT_NEAR = 1.2, DRIFT = 0.1, DRIFT_MAX = 2;
  // a syllable: voiced frames; it ends at a gap of GAP s, or where the level dips DIP dB under its peak and rises RISE
  // again (the "b" between two "bo")
  var GAP = 0.05, DIP = 9, RISE = 5, START_FRAMES = 4;
  var NEED = {
    walk: { icon: '🚶', text: _('«бо-бо-бо»') }, swim: { icon: '🏊', text: _('«у-у-ух… у-у-ух»') },
    jump: { icon: '⤴', text: _('выше!') }, gather: { icon: '📣', text: _('«у-у-у» долго') },
    keep: { icon: '🌾', text: _('не молчи!') }, done: { icon: '🏁', text: _('дома!') }, wait: { icon: '', text: '' }
  };

  // ---------- the course ----------
  function makeCourse(seed) {
    var r = rng(seed), C = COURSES[cfg.course], items = [], i;
    for (i = 0; i < C.bale; i++) items.push({ k: 'bale', w: 0.9 });
    for (i = 0; i < C.pond; i++) items.push({ k: 'pond', w: 2.6 + r() * 0.8 });
    for (i = 0; i < C.grain; i++) items.push({ k: 'grain', w: 3.4 + r() * 1.0 });
    for (i = items.length - 1; i > 0; i--) { var j = Math.floor(r() * (i + 1)), tmp = items[i]; items[i] = items[j]; items[j] = tmp; }
    var used = items.reduce(function (s, it) { return s + it.w; }, 0), first = 4, last = 2.5, gapMin = 2.2;
    var extra = Math.max(0, C.len - first - last - used - gapMin * (items.length - 1));
    var shares = items.map(function () { return 0.5 + r(); }), sum = shares.reduce(function (a, b) { return a + b; }, 0) || 1;
    var x = first + extra * 0.15;
    items.forEach(function (it, k) {
      it.x0 = x; it.x1 = x + it.w;
      it.seed = Math.floor(r() * 1e6);
      x = it.x1 + gapMin + extra * 0.85 * shares[k] / sum;
    });
    return { seed: seed, len: Math.max(C.len, x - gapMin + last), items: items };
  }
  function itemAt(x, kind) {
    for (var i = 0; i < course.items.length; i++) {
      var it = course.items[i];
      if (x >= it.x0 && x < it.x1 && (!kind || it.k === kind)) return it;
    }
    return null;
  }
  function baleAhead(x) {  // the first hay bale in front of a turkey at x (it stands up to BLOCK before it)
    for (var i = 0; i < course.items.length; i++) {
      var it = course.items[i];
      if (it.k === 'bale' && it.x0 > x - 0.05) return it;
    }
    return null;
  }
  function pondAhead(a, b) {  // a pond whose edge lies between a and b
    for (var i = 0; i < course.items.length; i++) {
      var it = course.items[i];
      if (it.k === 'pond' && ((it.x0 > a && it.x0 <= b) || (it.x1 >= a && it.x1 < b))) return it;
    }
    return null;
  }
  function inWater(t) { return !t.hop && !!itemAt(t.x, 'pond'); }
  function onGrain(t) { return !t.hop && !!itemAt(t.x, 'grain'); }

  // ---------- state ----------
  var SID = Math.random().toString(36).slice(2, 10);
  var course = null, phase = 'lobby', players = {}, racers = [];
  var goT = 0, endT = Infinity, bannerUntil = 0, firstHome = null;
  var quietWins = [], particles = [], noPhones = false;

  function newPlayer(slot) {
    return { slot: slot, name: '', color: '#ffffff', connected: false, fr: [], queue: [], lastFt: -1e9, lags: [], lag: 0.3,
             heardAt: -1e9, seg: { on: false }, vt: 0, horizon: 0, peaks: [], trace: [],
             // tuning: 'own' (learning one's note), 'high' (learning the jump), null (tuned); home: one's note, home0:
             // as tuned, up: how high the jump went in tuning (semitones; null: the level's rule)
             tune: 'own', home: null, home0: null, up: null, firsts: [], nFirst: 0, ups: [],
             zone: null, zoneAt: -1e9, lastCmd: 0, nextStray: 0, turkeys: [], done: false, time: null,
             sylls: { own: 0, high: 0, low: 0, odd: 0, short: 0 },   // how the voice was heard (the test hook shows it)
             stat: { odd: 0, strays: 0, bumps: 0 }, need: 'walk', place: 0 };
  }
  function racerList() { return racers.map(function (s) { return players[s]; }).filter(Boolean); }
  function connectedList() {
    return Object.keys(players).map(function (k) { return players[k]; })
      .filter(function (p) { return p.connected; }).sort(function (a, b) { return a.slot - b.slot; });
  }
  function lanePlayers() { return phase === 'lobby' ? connectedList() : racerList(); }
  function flock(p) { return p.turkeys.filter(function (t) { return t.st === 'flock'; }); }
  function strays(p) { return p.turkeys.filter(function (t) { return t.st === 'stray' || t.st === 'back'; }); }

  function placeFlock(p) {
    var ys = [0.18, 0.55, 0.9], r = rng(p.slot * 7919 + (course ? course.seed : 1));
    p.turkeys = [];
    for (var i = 0; i < FLOCK; i++) {
      var x = -0.9 - i * 0.85 - r() * 0.15;
      p.turkeys.push({ i: i, x: x, dx: x, y: ys[(i + p.slot) % FLOCK], st: 'flock', pose: 'stand', frame: 0, face: 1,
                       hop: null, until: 0, marks: [], bubble: null, wander: null, bob: r() * 6, homeAt: null,
                       // the picture's own wobble around the turkey's place (Brownian, see jiggle), how slowly the
                       // picture follows the place (each turkey its own), a step's legs a moment later, looking back
                       jx: 0, jy: 0, vx: 0, vy: 0, lag: 0.06 + r() * 0.14, flipAt: 0, lookUntil: 1 + r() * 4 });
    }
    p.done = false; p.time = null; p.place = 0; p.stat = { odd: 0, strays: 0, bumps: 0 };
  }

  // ---------- sound (the phones hear it too: a quieter frame than the player's own voice is not counted meanwhile) ----------
  var ac = null, master = null, noise = null;
  function audio() {
    if (!ac) {
      try {
        ac = new (window.AudioContext || window.webkitAudioContext)();
        master = ac.createGain(); master.gain.value = 0.55; master.connect(ac.destination);
      } catch (e) { ac = null; return null; }
      loadCalls(ac);
    }
    if (ac.state === 'suspended') ac.resume().catch(function () { /* needs a click */ });
    return ac;
  }
  function ready() {
    if (!cfg.sound) return null;
    var a = audio();
    if (!a || a.state !== 'running') return null;
    if (!noise) {
      noise = a.createBuffer(1, Math.round(a.sampleRate * 0.6), a.sampleRate);
      var d = noise.getChannelData(0);
      for (var i = 0; i < d.length; i++) d[i] = Math.random() * 2 - 1;
    }
    return a;
  }
  function burst(at, dur, vol, type, freq, q) {  // a burst of filtered noise
    var a = ready();
    if (!a) return;
    var src = a.createBufferSource(), f = a.createBiquadFilter(), gn = a.createGain(), t0 = a.currentTime + 0.01 + at;
    src.buffer = noise; f.type = type; f.frequency.value = freq; f.Q.value = q || 0.8;
    gn.gain.setValueAtTime(0.0001, t0); gn.gain.exponentialRampToValueAtTime(vol, t0 + 0.005);
    gn.gain.exponentialRampToValueAtTime(0.0001, t0 + dur);
    src.connect(f); f.connect(gn); gn.connect(master);
    src.start(t0, Math.random() * 0.3, dur + 0.05);
  }
  function hush(secs) { var s = now(); quietWins.push([s, s + secs + 0.5]); if (quietWins.length > 40) quietWins.shift(); }
  // real turkeys (branding/make_turkeys_sounds.py): gobbles, a gobble's startled first "gl-", a hen's soft cluck
  var CALL_N = { gobble: 8, bump: 3, cluck: 1 }, CALL_V = 1, calls = { gobble: [], bump: [], cluck: [] }, callsAsked = false;
  var lastCall = {}, voices = 0, played = {};
  function loadCalls(a) {
    if (callsAsked) return;
    callsAsked = true;
    Object.keys(CALL_N).forEach(function (kind) {
      for (var i = 0; i < CALL_N[kind]; i++) {
        fetch('/static/turkeys/snd/' + kind + '_' + i + '.mp3?v=' + CALL_V)
          .then(function (r) { if (!r.ok) throw new Error(r.status); return r.arrayBuffer(); })
          .then(function (buf) { return new Promise(function (ok, no) { a.decodeAudioData(buf, ok, no); }); })
          .then(function (snd) { calls[kind].push(snd); })
          .catch(function () { /* that one stays silent (the gobble falls back to a drawn one) */ });
      }
    });
  }
  function panOf(k) { return k && view.w ? clamp(X(k.dx + k.jx) / view.w * 2 - 1, -1, 1) * 0.6 : 0; }
  // one call: a random recording (never the same twice running), its pitch a little off (turkeys differ in size);
  // returns when it ends (s from now), 0 if it did not play
  function call(kind, at, vol, rate, pan) {
    var a = ready(), list = calls[kind];
    if (!a || !list.length || voices >= 6) return 0;
    var n = Math.floor(Math.random() * list.length);
    if (list.length > 1 && n === lastCall[kind]) n = (n + 1 + Math.floor(Math.random() * (list.length - 1))) % list.length;
    lastCall[kind] = n;
    var src = a.createBufferSource(), gn = a.createGain(), t0 = a.currentTime + 0.01 + at;
    src.buffer = list[n]; src.playbackRate.value = rate; gn.gain.value = vol;
    src.connect(gn);
    if (a.createStereoPanner) { var pn = a.createStereoPanner(); pn.pan.value = pan || 0; gn.connect(pn); pn.connect(master); }
    else gn.connect(master);
    voices++; played[kind] = (played[kind] || 0) + 1;
    src.onended = function () { voices--; };
    src.start(t0);
    return at + list[n].duration / rate;
  }
  var snd = {
    step: function () { burst(0, 0.06, 0.18, 'lowpass', 500); },
    splash: function () { burst(0, 0.28, 0.25, 'bandpass', 1300, 0.6); burst(0.06, 0.2, 0.15, 'bandpass', 2600, 0.8); },
    flap: function () { for (var i = 0; i < 3; i++) burst(i * 0.07, 0.06, 0.22, 'bandpass', 1500, 1.2); },
    bump: function (k, cry) {   // a thud, and (cry) the turkey's startled "gl-"
      burst(0, 0.1, 0.35, 'lowpass', 300);
      if (!cry) return;
      var end = call('bump', 0.03, 0.55, 0.92 + Math.random() * 0.22, panOf(k));
      if (end) hush(end);
    },
    cluck: function (k) { var end = call('cluck', 0, 0.35, 0.9 + Math.random() * 0.25, panOf(k)); if (end) hush(end); },
    gobble: function (ks, most) {  // "gobble-gobble": the turkeys answer one after another, each with its own voice
      var a = ready();
      if (!a) return;
      var end = 0;
      ks.slice(0, most || 3).forEach(function (k, j) {
        end = Math.max(end, call('gobble', j * (0.12 + Math.random() * 0.22), 0.62 - j * 0.1, 0.88 + Math.random() * 0.3, panOf(k)));
      });
      if (!end) {        // the recordings did not load: a trill of noise through a beak's formants, going down
        for (var i = 0; i < 7; i++) burst(i * 0.055, 0.045, 0.3 - i * 0.02, 'bandpass', 1500 - i * 90, 4);
        end = 0.45;
      }
      hush(end);
    },
    tick: function (vol) { burst(0, 0.1, vol || 0.6, 'bandpass', 2400); },
    fanfare: function () {
      var a = ready();
      if (!a) return;
      [72, 76, 79, 84].forEach(function (m, k) {
        var o = a.createOscillator(), gn = a.createGain(), t0 = a.currentTime + 0.02 + k * 0.12;
        o.type = 'square'; o.frequency.value = 440 * Math.pow(2, (m - 69) / 12);
        gn.gain.setValueAtTime(0, t0); gn.gain.linearRampToValueAtTime(0.12, t0 + 0.02);
        gn.gain.linearRampToValueAtTime(0, t0 + 0.2);
        o.connect(gn); gn.connect(master); o.start(t0); o.stop(t0 + 0.25);
      });
      hush(0.8);
    }
  };
  function quiet(f, p) {  // the TV's own sound in that frame: only a frame clearly quieter than the player's voice
    var ref = p.peaks.length >= 3 ? median(p.peaks) : -30;
    if (f.db >= ref - 6) return false;
    for (var i = 0; i < quietWins.length; i++) if (f.t >= quietWins[i][0] && f.t <= quietWins[i][1]) return true;
    return false;
  }

  // ---------- the voices: frames → syllables → commands ----------
  // this page's clock minus the server's (plus the quickest trip here): one for all the phones, from the quickest of
  // the last messages; a page busy for a moment gets its messages late, which says nothing about the clocks. Only when
  // every message for a while comes much later than that did a clock jump
  var clk = { off: null, recent: [] };
  function serverOffset(d) {
    clk.recent.push(d);
    if (clk.recent.length > 30) clk.recent.shift();
    var was = clk.off;
    if (clk.off == null || d < clk.off) clk.off = d;
    else if (clk.recent.length >= 30 && Math.min.apply(null, clk.recent) - clk.off > 1) clk.off = Math.min.apply(null, clk.recent);
    // moved a lot (the first messages came while the page was still busy loading): the frames placed so far are on
    // another clock, so the voices start afresh (a small move is only smoothed over: frames never go back in time)
    if (was != null && Math.abs(clk.off - was) > 0.1) {
      Object.keys(players).forEach(function (k) {
        var p = players[k];
        p.fr = []; p.queue = []; p.seg = { on: false }; p.lastFt = -1e9;
      });
    }
    return clk.off;
  }
  function onVoice(m) {
    var p = players[m.slot];
    if (!p || !m.f || !m.f.length) return;
    var at = now(), off = serverOffset(at - m.now);
    for (var i = 0; i < m.f.length; i++) {
      // a phone's frames never go back in time (a better estimate of the clocks can move them a little earlier)
      var f = { t: Math.max(m.f[i][0] + off, p.lastFt + 0.001), m: m.f[i][1], db: m.f[i][2] };
      p.lastFt = f.t;
      p.fr.push(f); p.queue.push(f);
    }
    if (p.fr.length > 1200) p.fr.splice(0, p.fr.length - 900);
    if (p.queue.length > 600) p.queue.splice(0, p.queue.length - 300);
    p.lags.push(at - (m.f[0][0] + off));
    if (p.lags.length > 20) p.lags.shift();
    p.lag = clamp(Math.max.apply(null, p.lags) + 0.03, 0.05, 1.5);
    p.heardAt = at;
  }
  function loudestNear(p, t) {  // p's loudest frame within BLEED_WIN of t, whatever its pitch (or none)
    var a = p.fr, lo = 0, hi = a.length, best = null;
    while (lo < hi) { var mid = (lo + hi) >> 1; if (a[mid].t < t - BLEED_WIN) lo = mid + 1; else hi = mid; }
    for (var i = lo; i < a.length && a[i].t <= t + BLEED_WIN; i++) if (best == null || a[i].db > best.db) best = a[i];
    return best;
  }
  function heardElsewhere(f, p) {  // someone else's voice in p's phone: another phone hears that moment louder
    var others = connectedList();
    for (var i = 0; i < others.length; i++) {
      if (others[i] === p) continue;
      var b = loudestNear(others[i], f.t);
      if (b && b.db >= f.db + BLEED_DB) return true;
    }
    return false;
  }
  function gate(p) { return p.peaks.length >= 3 ? Math.max(-50, median(p.peaks) - 16) : -48; }
  // the pitch finder sometimes hears a voice an octave off (its second harmonic): an octave away is the same note
  function fold(d) { while (d > 9.5) d -= 12; while (d < -9.5) d += 12; return d; }
  function pitchOf(p, ms) {  // a syllable's pitch from its frames: the frames an octave above it are the same note
    // (the pitch finder slips up an octave far more often than down, most of all on a low voice whose fundamental a
    // phone's microphone hardly hears): the lowest pitch with frames of its own, those an octave higher counting
    // almost as much
    var best = ms[0], bs = -1;
    ms.forEach(function (r) {
      var sc = 0;
      ms.forEach(function (m) { var d = m - r; if (Math.abs(d) < 1.5) sc += 1; else if (Math.abs(d - 12) < 1.5) sc += 0.9; });
      if (sc > bs + 1e-9 || (Math.abs(sc - bs) < 1e-9 && r < best)) { bs = sc; best = r; }
    });
    var near = ms.map(function (m) { return m - best > 6 ? m - 12 : m; }).filter(function (m) { return Math.abs(m - best) < 1.5; });
    return median(near.length ? near : ms);
  }
  // the player's zones, semitones from one's note: one's note from -down to +up, a jump from hi, lower from -low. The
  // level's rule, but a voice that went up less in tuning gets a lower jump, down to UP_MIN (and a narrower band above
  // its note to make room for it); never a higher one: in the heat of a race nobody jumps higher than when tuning
  function zones(p) {
    var lv = LEVELS[cfg.level], z = { down: lv[0], up: lv[0], hi: lv[1], low: lv[1] };
    if (p.up != null) {
      z.hi = Math.min(lv[1], Math.max(UP_MIN, p.up * 0.7));
      z.up = Math.min(lv[0], z.hi - 0.5);
    }
    return z;
  }
  function classify(p, m) {
    if (p.home == null) return 'own';            // the first syllables: one's note is being learnt from them
    var d = fold(m - p.home), z = zones(p);
    if (p.tune === 'high' && d >= UP_MIN) return 'high';   // tuning the jump: what was asked (the turkeys hop)
    if (d >= -z.down && d <= z.up) return 'own';
    if (d >= z.hi) return 'high';
    if (d <= -z.low) return 'low';
    return 'odd';
  }
  function zoneOf(p, d) {  // a frame's place against one's note, for the trace on the screen
    var z = zones(p);
    return d >= -z.down && d <= z.up ? 'own' : d >= z.hi ? 'high' : d <= -z.low ? 'low' : 'odd';
  }
  function voiceTick(p, t) {
    // frames are taken a little late: by then every other phone's frames of that moment (and BLEED_WIN after it) are
    // here — someone else's voice is told by them
    var delay = 0.12;
    connectedList().forEach(function (o) { delay = Math.max(delay, o.lag + BLEED_WIN); });
    delay = Math.min(delay, 1.0);   // (a slow page or network: the turkeys answer later, but they still understand)
    while (p.queue.length && p.queue[0].t <= t - delay) frame(p, p.queue.shift());
    p.horizon = t - delay;   // the voice is known up to here
    // the phone went quiet: nothing from it for a while (its stream always carries the silences too, so a frame
    // that is merely late, behind a busy page or network, is not the end of a syllable)
    var s = p.seg;
    if (s.on && !p.queue.length && t - p.heardAt > 0.5 && t - delay - s.last >= GAP) endSyl(p, s.last);
  }
  function frame(p, f) {
    p.vt = f.t;
    var s = p.seg, loud = f.db >= gate(p) && !quiet(f, p);
    var other = f.m != null && loud && heardElsewhere(f, p), v = f.m != null && loud && !other;
    if (other && s.on) s.other++;   // a syllable mostly someone else's is not this player's (hold, endSyl)
    if (v && p.home != null) {
      p.trace.push({ t: f.t, d: fold(f.m - p.home) });
      if (p.trace.length > 400) p.trace.splice(0, 100);
    }
    // a frame as loud as the voice whose pitch the finder lost (a low voice, others talking near the phone): inside
    // a syllable the syllable goes on; it adds no pitch, and a syllable never starts on one
    var hum = !v && s.on && f.m == null && loud;
    if (!s.on) {
      if (v) begin(p, f);
      return;
    }
    if (v || hum) {
      if (s.dip == null) {
        if (f.db < s.peak - DIP) { s.dip = f.db; s.dipT = f.t; }
      } else {
        if (f.db < s.dip) { s.dip = f.db; s.dipT = f.t; }
        if (f.db >= s.dip + RISE && f.t - s.dipT >= 0.02 && f.t - s.t0 > 0.08) {   // up again: the next syllable
          endSyl(p, s.dipT);
          begin(p, f);
          return;
        }
        if (f.db >= s.peak - DIP + 2) s.dip = null;   // back up without a real dip: the same syllable
      }
      if (s.dip == null) { if (v) s.ms.push(f.m); s.peak = Math.max(s.peak, f.db); }
      s.last = f.t;
      hold(p, f.t);
    } else if (f.t - s.last >= GAP) {
      endSyl(p, s.last);
    } else if (f.db < s.peak - DIP && (s.dip == null || f.db < s.dip)) {
      s.dip = f.db; s.dipT = f.t;   // a moment of quiet (the "b" of "bo-bo", shorter than a gap): the voice coming
    }                               // back up after it is the next syllable
  }
  function begin(p, f) {
    p.seg = { on: true, t0: f.t, last: f.t, ms: f.m != null ? [f.m] : [], peak: f.db, dip: null, started: false, cls: null,
              did: {}, other: 0 };
  }
  function hold(p, t) {
    var s = p.seg;
    if (!s.started && s.other < s.ms.length && (s.ms.length >= START_FRAMES || (s.ms.length >= 2 && t - s.t0 >= 0.2))) {
      s.started = true;
      s.m = pitchOf(p, s.ms);
      s.cls = classify(p, s.m);
      sylStart(p, s);
    }
    if (s.started) sylHold(p, s, t - s.t0);
  }
  function endSyl(p, tEnd) {
    var s = p.seg;
    p.seg = { on: false };
    if (!s.started) {
      p.sylls.short++;
      if (s.ms.length < 3) return;               // a click, a breath
      if (s.other >= s.ms.length) { p.sylls.other = (p.sylls.other || 0) + 1; return; }   // another player's
      s.m = pitchOf(p, s.ms); s.cls = classify(p, s.m);
      sylStart(p, s);
    }
    var dur = tEnd - s.t0;
    (p.slog = p.slog || []).push([s.cls, Math.round(s.m * 10) / 10, Math.round(dur * 100) / 100]);
    if (p.slog.length > 40) p.slog.shift();
    p.peaks.push(s.peak);
    if (p.peaks.length > 12) p.peaks.shift();
    learn(p, s.ms, pitchOf(p, s.ms), s.cls, dur);
    sylEnd(p, s, dur);
  }
  // tuning, each player in turn as they like (the phone and the lane say what to say): first one's own note — the
  // frames of TUNE_OWN syllables on one note (all together: an octave slip in one of them does not move it); then the
  // jump — TUNE_UP syllables clearly above it say how high this voice goes. A race can start before: a player without a
  // note learns it in the race (every syllable is a step meanwhile), one without a jump keeps the level's rule. In a
  // race the syllables right on one's note keep it where the voice drifts, never far (see DRIFT_NEAR)
  function learn(p, ms, m, cls, dur) {
    if (dur < 0.05) return;
    if (p.home == null) {
      p.firsts = p.firsts.concat(ms); p.nFirst++;
      if (p.nFirst >= TUNE_OWN) {
        var h = pitchOf(p, p.firsts), near = p.firsts.filter(function (x) { return Math.abs(fold(x - h)) < 2.5; }).length;
        if (near >= p.firsts.length * 0.7) {
          p.home = p.home0 = h; p.firsts = []; p.nFirst = 0; p.ups = [];
          p.tune = phase === 'lobby' ? 'high' : null;   // in a race: no time for the jump, the level's rule
          p.tunedAt = now();
        } else if (p.nFirst >= TUNE_OWN + 3) { p.firsts = ms.slice(); p.nFirst = 1; }   // all over the place: again
      }
      return;
    }
    var d = fold(m - p.home);
    if (p.tune === 'high') {
      if (d >= UP_MIN) {
        p.ups.push(d);
        if (p.ups.length >= TUNE_UP) { p.up = clamp(median(p.ups), UP_MIN, 9); p.tune = null; p.tunedAt = now(); }
      }
      return;
    }
    if (cls === 'own' && Math.abs(d) <= DRIFT_NEAR) p.home = clamp(p.home + DRIFT * d, p.home0 - DRIFT_MAX, p.home0 + DRIFT_MAX);
  }
  function retune(p) {  // the player asked (the phone's button, a click on the name): learn the voice afresh
    p.tune = 'own'; p.home = p.home0 = p.up = null; p.firsts = []; p.nFirst = 0; p.ups = []; p.trace = [];
    p.zone = null; p.tunedAt = null;
  }

  // ---------- commands → the flock ----------
  function moving() { return phase === 'run'; }
  function sylStart(p, s) {
    p.zone = s.cls; p.zoneAt = now(); p.sylls[s.cls]++;
    if (p.done) return;
    var t = now();
    if (s.cls === 'own') { p.lastCmd = t; step(p); }
    else if (s.cls === 'high') { p.lastCmd = t; jump(p); }
    else if (s.cls === 'low') { /* a call: once it is long enough (sylHold) */ }
    else confused(p, true);
  }
  function sylHold(p, s, dur) {
    if (p.done) return;
    var t = now();
    if (s.cls === 'own') {
      p.lastCmd = t;
      if (dur >= GATHER_S && !s.did.gather) { s.did.gather = true; gather(p, false); }   // a call, in one's own voice
      if (dur >= TRAMPLE) flock(p).forEach(function (k) {   // stamping on land; in the water a stroke (physics)
        if (!inWater(k) && !k.hop && t >= k.until) { k.frame ^= 1; k.pose = 'walk'; k.until = t + 0.09; }
      });
    } else if (dur >= GATHER_S && !s.did.gather) {
      // any long note calls the strays: one's own (above), lower, a low voice heard an octave up (higher) or a little
      // off (not understood) — all mean "come here"
      s.did.gather = true; p.lastCmd = t;
      gather(p, s.cls === 'low');
    } else if (s.cls !== 'odd') p.lastCmd = t;
  }
  function sylEnd(p, s, dur) {
    if (p.done || s.cls !== 'own' || dur >= STROKE_IN) return;
    flock(p).forEach(function (k) {   // a short "bo" in the water: floundering
      if (inWater(k)) { k.x += 0.03; k.pose = 'swim'; splash(p, k, 4); }
    });
  }
  function mark(k, text, secs, kind) {
    k.marks.push({ text: text, t0: now(), until: now() + (secs || 1.2), kind: kind || 'q', dx: (Math.random() - 0.5) * 0.5 });
    if (k.marks.length > 4) k.marks.shift();
  }
  function lastX(fl) { return fl.length ? Math.min.apply(null, fl.map(function (k) { return k.x; })) : 0; }
  function step(p) {
    var t = now(), any = false, fl = flock(p), last = lastX(fl);
    fl.forEach(function (k) {
      if (k.hop) return;
      if (inWater(k)) return;                        // the water needs strokes (a short "bo" there: sylEnd)
      k.flipAt = t + Math.random() * 0.14;           // its legs: a moment after the syllable, each turkey its own
      k.pose = 'walk'; k.until = t + 0.35 + Math.random() * 0.1; k.face = 1;
      if (!moving()) { k.dx += 0.05; any = true; return; }   // the lobby: on the spot
      if (k.x - last > TOGETHER) { any = true; return; }     // far ahead of the last one: it stamps and waits
      var to = k.x + STEP_D * (0.85 + Math.random() * 0.3), b = baleAhead(k.x);
      if (b && to > b.x0 - BLOCK) {
        to = Math.max(k.x, b.x0 - BLOCK);
        if (to - k.x < 0.02) {                       // against the bale: it bumps into it and squawks
          k.pose = 'gobble'; k.until = t + 0.45; p.stat.bumps++;
          if (Math.random() < 0.5 && !talking(p)) mark(k, _('Кудах!'), 0.9, 'say');
          var cry = t - (p.cryAt || 0) > 0.8;        // one startled cry at a time, not one a syllable
          if (cry) p.cryAt = t;
          snd.bump(k, cry);
        }
      }
      var pd = pondAhead(k.x, to);
      if (pd && pd.x0 > k.x) splash(p, { x: pd.x0 + 0.1, y: k.y }, 6);
      k.x = to; any = true;
      home(p, k);
    });
    if (any) snd.step();
  }
  function jump(p) {
    var t = now(), over = 0, bad = 0, fl = flock(p), last = lastX(fl);
    fl.forEach(function (k) {
      if (k.hop) return;
      if (inWater(k)) { k.pose = 'confused'; k.until = t + 0.7; mark(k, '?'); bad++; return; }   // no jumping in the water
      if (moving() && k.x - last > TOGETHER) return;   // far ahead: it waits for the others
      var b = moving() ? baleAhead(k.x) : null;
      if (b && b.x0 - BLOCK - k.x <= HOP_REACH) {
        k.hop = { x0: k.x, x1: b.x1 + BLOCK * 0.8 + Math.random() * 0.3, t0: t, dur: 0.62, h: 1.0 };
        over++;
      } else {                                       // nothing to jump over: a hop on the spot, and a "?"
        k.hop = { x0: k.x, x1: k.x, t0: t, dur: 0.38, h: 0.45 };
        if (moving()) { mark(k, '?'); bad++; }
      }
      k.pose = 'jump';
    });
    if (over || bad || !moving()) snd.flap();
    if (bad && !over) p.stat.odd++;
  }
  function gather(p, asked) {
    var ss = strays(p), fl = flock(p);
    if (!ss.length) {                                 // nobody to call: they look around
      if (!asked) return;
      fl.forEach(function (k) { if (!k.hop) { k.pose = 'confused'; k.until = now() + 0.8; } });
      if (fl.length) mark(fl[Math.floor(Math.random() * fl.length)], '?');
      return;
    }
    ss.forEach(function (k) { k.st = 'back'; k.wander = null; mark(k, '!', 0.8, 'say'); });
    snd.bump(ss[0], true);
  }
  function confused(p, loud) {  // not understood: they gobble back, question marks fly
    var t = now(), fl = flock(p).filter(function (k) { return !k.hop; });
    if (!fl.length) fl = strays(p);
    fl.forEach(function (k) { k.pose = 'gobble'; k.until = t + 0.6; mark(k, '?'); });
    if (fl.length && !talking(p)) mark(fl[Math.floor(Math.random() * fl.length)], _('Болды-болды?!'), 1.3, 'say');
    if (moving()) p.stat.odd++;
    // their answer is heard by the phones too: not again before it has died away (it must not answer itself)
    if (loud && fl.length && now() - (p.gobbleAt || 0) > 2.2) { p.gobbleAt = now(); snd.gobble(fl.slice().sort(function () { return Math.random() - 0.5; })); }
  }
  function talking(p) { return p.turkeys.some(function (k) { return k.marks.some(function (m) { return m.kind === 'say'; }); }); }
  function home(p, k) {
    if (k.x < course.len || k.st === 'home') return;
    k.st = 'home'; k.homeAt = now(); k.wander = null;
    k.spot = course.len + 0.55 + k.i * 0.45;
    if (p.turkeys.every(function (q) { return q.st === 'home'; })) {
      p.done = true; p.time = now() - goT;
      if (firstHome == null) { firstHome = now(); endT = firstHome + FINISH_WAIT; }
      banner(_('{name}: вся стая дома!', { name: p.name }), 2.2);
      snd.fanfare();
      snd.gobble([k], 1);
    }
  }
  function splash(p, k, n) {
    for (var i = 0; i < n; i++) {
      particles.push({ slot: p.slot, x: k.x + (Math.random() - 0.3) * 0.5, y: k.y, z: 0.1, vx: (Math.random() - 0.5) * 1.2,
                       vz: 1.2 + Math.random() * 1.5, life: 0.5 + Math.random() * 0.3, age: 0, kind: 'drop' });
    }
    if (Math.random() < 0.6) snd.splash();
  }

  // ---------- the flocks, every frame ----------
  function flockTick(p, t, dt) {
    var s = p.seg, stroke = moving() && s.on && s.started && s.cls === 'own' && !p.done &&
      p.vt - s.t0 >= STROKE_IN && p.vt - s.t0 <= STROKE_MAX && p.horizon - p.vt < 0.35;
    var fl = flock(p), anchor = fl.length ? Math.min.apply(null, fl.map(function (k) { return k.x; })) :
      Math.max.apply(null, p.turkeys.map(function (k) { return k.st === 'home' ? -1e9 : k.x; }));
    // wandering off: nobody talks to them (on the grain they start pecking at once)
    if (moving() && !p.done) {
      fl.forEach(function (k) {
        if (!k.hop && onGrain(k) && t - p.lastCmd > GRAIN_IDLE) toStray(p, k, t);
      });
      if (t - p.lastCmd > IDLE_S && t >= p.nextStray) {
        var can = flock(p).filter(function (k) { return !k.hop && !inWater(k); });
        if (can.length) { toStray(p, can[Math.floor(Math.random() * can.length)], t); p.nextStray = t + STRAY_EVERY; }
      }
    }
    p.turkeys.forEach(function (k) {
      if (k.hop) {
        var u = (t - k.hop.t0) / k.hop.dur;
        if (u >= 1) { k.x = k.hop.x1; k.hop = null; k.pose = 'stand'; k.until = 0; if (moving()) home(p, k); }
        else k.x = k.hop.x0 + (k.hop.x1 - k.hop.x0) * u;
      } else if (k.st === 'flock' && stroke && inWater(k)) {
        k.x += SWIM_V * dt; k.pose = 'swim';
        if (Math.random() < dt * 6) particles.push({ slot: p.slot, x: k.x - 0.45, y: k.y, z: 0, vx: -0.4, vz: 0, life: 0.6, age: 0, kind: 'ring' });
        home(p, k);
      } else if (k.st === 'stray') wander(p, k, t, dt);
      else if (k.st === 'back') runBack(p, k, anchor, dt);
      else if (k.st === 'home') {
        if (k.x < k.spot) { k.x = Math.min(k.spot, k.x + 1.2 * dt); k.pose = 'walk'; if (Math.random() < dt * 5) k.frame ^= 1; }
        else if (t >= k.until) { k.pose = Math.random() < 0.3 ? 'gobble' : 'stand'; k.until = t + 0.6 + Math.random() * 1.2; }
      }
      if (!k.hop && t >= k.until && (k.pose === 'walk' || k.pose === 'gobble' || k.pose === 'confused')) k.pose = 'stand';
      if (!k.hop && inWater(k) && k.st !== 'home') k.pose = 'swim';
      if (k.flipAt && t >= k.flipAt) { k.frame ^= 1; k.flipAt = 0; }
      jiggle(k, t, dt);
      k.dx += (k.x - k.dx) * (1 - Math.exp(-dt / (k.hop ? 0.03 : k.lag)));
      k.marks = k.marks.filter(function (m) { return t < m.until; });
    });
  }
  // Brownian motion: no turkey stands or walks like a soldier. Its picture wanders around its place — a damped random
  // walk, smooth and never far (about JIG_X turkeys along the lane and JIG_Y of the lane's depth across), more while it
  // walks; a turkey standing in the flock now and then looks back. The game's rules see only its place.
  var JIG_X = 0.16, JIG_Y = 0.07, JIG_K = 6, JIG_C = 2.2;
  function gauss() { return (Math.random() + Math.random() + Math.random() + Math.random() - 2) * 1.73; }
  function jiggle(k, t, dt) {
    dt = Math.min(dt, 0.05);
    var free = k.hop || (inWater(k) && k.st !== 'home') ? 0 : k.pose === 'walk' ? 1.5 : 1, sq = Math.sqrt(dt);
    var ax = JIG_X * Math.sqrt(2 * JIG_K * JIG_C), ay = JIG_Y * Math.sqrt(2 * JIG_K * JIG_C);
    k.vx += (-JIG_K * k.jx - JIG_C * k.vx) * dt + gauss() * ax * free * sq;
    k.vy += (-JIG_K * k.jy - JIG_C * k.vy) * dt + gauss() * ay * free * sq;
    k.jx += k.vx * dt; k.jy += k.vy * dt;
    var b = k.hop ? null : baleAhead(k.x);           // never into a hay bale (a jump goes over it)
    if (b && k.x <= b.x0 - BLOCK + 0.05 && k.x + k.jx > b.x0 - BLOCK + 0.05) {
      k.jx = b.x0 - BLOCK + 0.05 - k.x; k.vx = Math.min(0, k.vx);
    }
    if (k.st === 'flock' && !k.hop && k.pose === 'stand' && t >= k.lookUntil) {
      if (k.face < 0) { k.face = 1; k.lookUntil = t + 2 + Math.random() * 5; }
      else if (Math.random() < dt * 0.35) { k.face = -1; k.lookUntil = t + 0.5 + Math.random() * 1.1; }
    }
  }
  function spotY(k) { return clamp(k.y + k.jy, 0.02, 0.99); }
  function toStray(p, k, t) {
    k.st = 'stray'; k.wander = null; p.stat.strays++;
    if (Math.random() < 0.4 && !talking(p)) mark(k, _('Ням!'), 0.9, 'say');
    if (Math.random() < 0.6) snd.cluck(k);
  }
  function sideLimits(x) {  // a wandering turkey stays between the bales and out of the ponds around it
    var lo = -2, hi = course.len - 0.6;
    course.items.forEach(function (it) {
      if (it.k === 'bale' || it.k === 'pond') {
        if (it.x1 <= x) lo = Math.max(lo, it.x1 + (it.k === 'bale' ? BLOCK * 0.8 : 0.3));
        if (it.x0 >= x) hi = Math.min(hi, it.x0 - (it.k === 'bale' ? BLOCK : 0.45));
      }
    });
    return [lo, Math.max(lo, hi)];
  }
  function wander(p, k, t, dt) {
    if (!k.wander) {
      var lim = sideLimits(k.x), grain = itemAt(k.x, 'grain');
      var tx = clamp(k.x + (Math.random() - 0.65) * (grain ? 1.2 : 2.6), lim[0], lim[1]);
      k.wander = { tx: tx, ty: clamp(k.y + (Math.random() - 0.5) * 0.6, 0.08, 0.95), peck: 0 };
    }
    var w = k.wander;
    if (w.peck > 0) {
      w.peck -= dt;
      if (t >= k.until) { k.pose = k.pose === 'peck' ? 'stand' : 'peck'; k.until = t + 0.18 + Math.random() * 0.35; }
      if (w.peck <= 0) k.wander = null;
      return;
    }
    var dx = w.tx - k.x, dy = w.ty - k.y, d = Math.hypot(dx, dy);
    if (d < 0.05) { w.peck = 1 + Math.random() * 2; return; }
    var v = Math.min(d, WANDER_V * dt);
    k.x += dx / d * v; k.y += dy / d * v * 0.5; k.face = dx < 0 ? -1 : 1;
    if (t >= k.until) { k.frame ^= 1; k.pose = 'walk'; k.until = t + 0.22; }
  }
  function runBack(p, k, anchor, dt) {
    var lim = sideLimits(k.x), tx = clamp(anchor, lim[0], lim[1]);
    var dx = tx - k.x;
    k.face = dx < 0 ? -1 : 1; k.pose = 'walk';
    if (Math.random() < dt * 10) k.frame ^= 1;
    if (Math.abs(dx) < 0.25) { k.st = 'flock'; k.face = 1; k.pose = 'stand'; return; }
    k.x += Math.sign(dx) * Math.min(Math.abs(dx), RUN_V * dt);
  }
  function needOf(p) {  // what the flock needs from the voice now (shown on its lane and on the phone)
    if (p.done) return 'done';
    if (phase !== 'run') return phase === 'done' ? 'wait' : 'walk';
    var fl = flock(p), last = lastX(fl);
    if (strays(p).length) return 'gather';
    if (fl.some(inWater)) return 'swim';                 // the flock waits for its swimmers
    if (fl.some(function (k) {
      var b = baleAhead(k.x);
      return !k.hop && k.x - last <= TOGETHER && b && b.x0 - BLOCK - k.x <= HOP_REACH * 0.8;
    })) return 'jump';
    if (fl.some(onGrain)) return 'keep';
    return 'walk';
  }
  function standings() {  // home first by time, then how far the last turkey of each flock got
    return racerList().slice().sort(function (a, b) {
      if (a.done !== b.done) return a.done ? -1 : 1;
      if (a.done) return a.time - b.time;
      return progress(b) - progress(a);
    });
  }
  function progress(p) {
    var xs = p.turkeys.map(function (k) { return Math.min(k.x, course.len); });
    return Math.min.apply(null, xs) * 3 + xs.reduce(function (a, b) { return a + b; }, 0);
  }

  // ---------- the game ----------
  function setCourse(seed) {
    course = makeCourse(seed);
    $('tkCourseNo').textContent = _('трасса №{n}', { n: seed });
    try { history.replaceState(null, '', '/turkeys?t=' + seed); } catch (e) { /* ignore */ }
    lanePlayers().forEach(placeFlock);
    layout(true);
  }
  function toLobby() {
    phase = 'lobby'; endT = Infinity; firstHome = null;
    racers = connectedList().map(function (p) { return p.slot; });
    racers.forEach(function (s) { placeFlock(players[s]); });
    $('tkLobby').hidden = false; $('tkResults').hidden = true; $('tkCount').hidden = true;
    layout(true);
    sendState(true);
  }
  function newCourse() {
    setCourse(1 + Math.floor(Math.random() * 99999));
    toLobby();
  }
  function start() {
    if (phase === 'count' || phase === 'run') return;
    var rs = connectedList();
    if (!rs.length) { noPhones = true; $('tkLobby').hidden = false; $('tkResults').hidden = true; return; }
    noPhones = false;
    audio();
    rs.forEach(function (p) { if (p.tune === 'high') p.tune = null; });   // no jump tuned: the level's rule
    racers = rs.map(function (p) { return p.slot; });
    racers.forEach(function (s) { placeFlock(players[s]); });
    endT = Infinity; firstHome = null;
    phase = 'count'; goT = now() + 3;
    $('tkLobby').hidden = true; $('tkResults').hidden = true; $('tkCount').hidden = false;
    layout(true);
    sendState(true);
  }
  function stop() { if (phase !== 'lobby') toLobby(); }
  function restart() { if (phase !== 'lobby') toLobby(); start(); }

  var lastCount = null, barPhase = null;
  function bar() {
    if (barPhase === phase) return;
    barPhase = phase;
    var on = phase === 'count' || phase === 'run', b = $('tkStart');
    b.textContent = on ? '■ ' + _('Стоп') : '▶ ' + (phase === 'done' ? _('Ещё раз') : _('Старт'));
    b.title = on ? _('Остановить забег (клавиша Esc)') : _('Клавиша Enter');
    b.classList.toggle('primary', !on);
    b.classList.toggle('tk-stop', on);
    $('tkRestart').hidden = phase === 'lobby';
    $('tkNew').disabled = on;
    $('tkCourse').disabled = on;
  }
  function tick(t, dt) {
    if (phase === 'count') {
      var left = goT - t, n = Math.ceil(left);
      if (left <= 0) {
        phase = 'run'; $('tkCount').hidden = true; lastCount = null;
        racerList().forEach(function (p) { p.lastCmd = t; p.nextStray = t; });
        banner(_('Марш!'), 1.2); snd.tick(0.9);
        sendState(true);
      } else if (n !== lastCount) {
        lastCount = n;
        put($('tkCountN'), String(n));
        snd.tick(0.6);
      }
    }
    lanePlayers().forEach(function (p) {
      voiceTick(p, t);
      flockTick(p, t, dt);
      p.need = needOf(p);
    });
    if (phase === 'run') {
      var rs = racerList(), st = standings();
      st.forEach(function (p, k) { p.place = k + 1; });
      if (t >= endT || (rs.length && rs.every(function (p) { return p.done || (!p.connected && t - p.heardAt > 20); }))) finish();
    }
    particles = particles.filter(function (q) {
      q.age += dt; q.x += q.vx * dt; q.z += q.vz * dt; q.vz -= 6 * dt;
      return q.age < q.life && q.z > -0.05;
    });
    if (bannerUntil && t > bannerUntil) { $('tkBanner').hidden = true; bannerUntil = 0; }
  }
  function finish() {
    phase = 'done';
    var st = standings();
    var rows = st.map(function (p, k) {
      var inN = p.turkeys.filter(function (q) { return q.st === 'home'; }).length;
      var res = p.done ? fmtT(p.time) : _('дома {n} из {all}', { n: inN, all: FLOCK });
      return '<tr><td>' + (p.done ? ['🥇', '🥈', '🥉'][k] || (k + 1) : '—') + '</td>' +
        '<td><span class="dot" style="background:' + esc(p.color) + '"></span>' + esc(p.name) + '</td>' +
        '<td class="t">' + res + '</td>' +
        '<td class="t">' + _('❓ не поняли: {n}', { n: p.stat.odd }) + '</td>' +
        '<td class="t">' + _('🌾 разбредались: {n}', { n: p.stat.strays }) + '</td></tr>';
    }).join('');
    var win = st[0];
    put($('tkResults'), '<div class="tk-card tk-res"><img class="tk-judge" src="' + IMG + 'cat_judge.png?v=' + IMG_V + '" alt="">' +
      '<h2>' + (win && win.done ? _('🏆 Первой дома стая {name}!', { name: esc(win.name) }) : _('Забег окончен')) + '</h2>' +
      '<table>' + rows + '</table><div class="acts">' +
      '<button class="btn primary" type="button" data-act="again">▶ ' + _('Ещё раз') + ' <span class="muted">Enter</span></button>' +
      '<button class="btn" type="button" data-act="new">🔀 ' + _('Новая трасса') + ' <span class="muted">N</span></button></div></div>');
    $('tkResults').hidden = false;
    sendState(true);
  }
  function fmtT(s) {
    var m = Math.floor(s / 60), r = s - m * 60;
    return m + ':' + (r < 10 ? '0' : '') + r.toFixed(1);
  }
  function banner(text, secs) {
    var b = $('tkBanner');
    b.textContent = text; b.hidden = false;
    bannerUntil = now() + secs;
  }

  // ---------- the server ----------
  var ws = null, retry = null, lastSent = 0;
  function connect() {
    try { ws = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/ws/stage'); }
    catch (e) { retry = setTimeout(connect, 2000); return; }
    var me = ws;
    ws.onopen = function () {
      send({ type: 'listen', slot: null, 'for': 'turkeys' });
      sendState(true);
    };
    ws.onmessage = function (ev) { var m; try { m = JSON.parse(ev.data); } catch (e) { return; } onMsg(m); };
    ws.onclose = function () {
      if (ws !== me) return;
      ws = null;
      Object.keys(players).forEach(function (k) { players[k].connected = false; });
      clearTimeout(retry); retry = setTimeout(connect, 2000);
    };
  }
  function send(m) { if (ws && ws.readyState === 1) ws.send(JSON.stringify(m)); }
  function onMsg(m) {
    if (m.type === 'phones') onPhones(m.list || []);
    else if (m.type === 'voice') onVoice(m);
    else if (m.type === 'turkeys_cmd' && m.cmd === 'start') { if (phase === 'lobby' || phase === 'done') start(); }
    else if (m.type === 'turkeys_cmd' && m.cmd === 'tune' && players[m.slot]) { retune(players[m.slot]); sendState(true); }
  }
  function onPhones(list) {
    var seen = {};
    list.forEach(function (x) {
      if (!x.connected) return;
      var p = players[x.slot] || (players[x.slot] = newPlayer(x.slot));
      p.name = x.name || _('Игрок {n}', { n: x.slot }); p.color = x.color || '#ffffff';
      if (!p.connected && !p.turkeys.length) placeFlock(p);
      p.connected = true;
      seen[x.slot] = true;
    });
    Object.keys(players).forEach(function (k) { if (!seen[k]) players[k].connected = false; });
    if (phase === 'lobby') {
      var slots = connectedList().map(function (p) { return p.slot; });
      if (slots.join() !== racers.join()) { racers = slots; layout(true); }
    }
    sendState(true);
  }
  function sendState(force) {
    var t = now();
    if (!force && t - lastSent < 0.25) return;
    lastSent = t;
    var ps = {};
    lanePlayers().forEach(function (p) {
      ps[p.slot] = { place: phase === 'lobby' ? 0 : p.place, need: p.need, note: p.home == null ? null : Math.round(p.home * 10) / 10,
                     tune: p.tune, jump: p.home == null ? null : Math.round((p.home + zones(p).hi) * 10) / 10,
                     zone: t - p.zoneAt < 0.6 ? p.zone : null, flock: flock(p).length, strays: strays(p).length,
                     'in': p.turkeys.filter(function (q) { return q.st === 'home'; }).length, done: p.done,
                     time: p.time == null ? null : Math.round(p.time * 10) / 10 };
    });
    send({ type: 'turkeys', id: SID, phase: phase, players: ps });
  }

  // ---------- pictures ----------
  var IMG = '/static/turkeys/', IMG_V = 1, pics = {};
  ['walk_0', 'walk_1', 'peck', 'gobble', 'jump', 'confused', 'bale', 'sack', 'cat_judge'].forEach(function (n) {
    var im = new Image();
    im.onload = function () { pics[n] = im; };
    im.src = IMG + n + '.png?v=' + IMG_V;
  });
  var REEDS = [];
  [0, 1, 2].forEach(function (i) {
    var im = new Image();
    im.onload = function () { REEDS[i] = im; };
    im.src = '/static/hunt/reeds_' + i + '.png?v=1';
  });

  // ---------- drawing ----------
  var cv = $('tkCanvas'), g = cv.getContext('2d');
  var view = { k: 1, w: 0, h: 0, hud: 0, x0: 0, u: 1, lanes: [] };
  var bgCache = null;
  function layout(force) {
    var rect = cv.getBoundingClientRect(), k = window.devicePixelRatio || 1;
    if (!rect.width || !course) return;
    var W = Math.round(rect.width * k), H = Math.round(rect.height * k);
    if (!force && W === cv.width && H === cv.height) return;
    cv.width = W; cv.height = H;
    var n = Math.max(lanePlayers().length, 1), w = rect.width, h = rect.height;
    var hud = clamp(w * 0.13, 130, 250), lo = -3.4, hi = course.len + 1.8;   // lo: the whole flock behind the start
    var laneH = Math.min(h / n, h * 0.42), top = (h - laneH * n) / 2;
    var u = (w - hud - 16) / (hi - lo);
    view = { k: k, w: w, h: h, hud: hud, lo: lo, u: u, x0: hud + 8 - lo * u, laneH: laneH, top: top, n: n };
    bgCache = null;
  }
  function X(x) { return view.x0 + x * view.u; }
  function laneTop(i) { return view.top + i * view.laneH; }
  function feetY(i, y) { return laneTop(i) + view.laneH * (0.42 + 0.46 * y); }
  function depth(y) { return 0.86 + 0.14 * y; }

  function drawBackground() {
    // the field, the lanes and what lies on them: drawn once per layout into an offscreen canvas
    if (bgCache && bgCache.w === cv.width && bgCache.h === cv.height && bgCache.seed === course.seed && bgCache.n === view.n) return bgCache.c;
    var c = document.createElement('canvas'); c.width = cv.width; c.height = cv.height;
    var b = c.getContext('2d');
    b.setTransform(view.k, 0, 0, view.k, 0, 0);
    var grd = b.createLinearGradient(0, 0, 0, view.h);
    grd.addColorStop(0, '#3f7d35'); grd.addColorStop(1, '#2f6a2a');
    b.fillStyle = grd; b.fillRect(0, 0, view.w, view.h);
    var r = rng(course.seed);
    for (var i = 0; i < 900; i++) {   // tufts of grass
      b.fillStyle = r() < 0.5 ? 'rgba(120,190,90,.25)' : 'rgba(20,60,20,.25)';
      b.fillRect(r() * view.w, r() * view.h, 2, 5);
    }
    var ps = lanePlayers();
    for (var li = 0; li < view.n; li++) {
      var y0 = laneTop(li), lh = view.laneH, p = ps[li];
      // the path
      var py0 = y0 + lh * 0.3, py1 = y0 + lh * 0.97;
      b.fillStyle = '#b98e5b'; roundRect(b, view.hud + 4, py0, view.w - view.hud - 8, py1 - py0, 14); b.fill();
      b.fillStyle = 'rgba(0,0,0,.08)';
      for (var j = 0; j < 260; j++) b.fillRect(view.hud + 4 + r() * (view.w - view.hud - 8), py0 + r() * (py1 - py0), 3, 2);
      // the lane's colour along its top edge
      if (p) { b.fillStyle = p.color; b.globalAlpha = 0.85; b.fillRect(view.hud + 4, py0 - 4, view.w - view.hud - 8, 4); b.globalAlpha = 1; }
      course.items.forEach(function (it) {
        var rr = rng(it.seed + li);
        if (it.k === 'pond') {
          var wg = b.createLinearGradient(0, py0, 0, py1);
          wg.addColorStop(0, '#5aa7e0'); wg.addColorStop(0.35, '#3b8fd0'); wg.addColorStop(1, '#2a6fae');
          b.fillStyle = wg; roundRect(b, X(it.x0), py0 + 2, (it.x1 - it.x0) * view.u, py1 - py0 - 4, 26); b.fill();
          b.strokeStyle = '#d9c39a'; b.lineWidth = 4; b.stroke();
          b.strokeStyle = 'rgba(255,255,255,.45)'; b.lineWidth = 2;
          for (var w = 0; w < 7; w++) {
            var wx = X(it.x0) + 14 + rr() * ((it.x1 - it.x0) * view.u - 40), wy = py0 + 14 + rr() * (py1 - py0 - 24);
            b.beginPath(); b.moveTo(wx, wy); b.quadraticCurveTo(wx + 8, wy - 4, wx + 16, wy); b.quadraticCurveTo(wx + 24, wy + 4, wx + 32, wy); b.stroke();
          }
        } else if (it.k === 'grain') {
          b.fillStyle = '#6e4a2b'; roundRect(b, X(it.x0), py0 + 2, (it.x1 - it.x0) * view.u, py1 - py0 - 4, 10); b.fill();
          b.strokeStyle = 'rgba(40,25,10,.5)'; b.lineWidth = 3;
          for (var f = 0; f < 4; f++) {
            var fy = py0 + (py1 - py0) * (0.18 + f * 0.22);
            b.beginPath(); b.moveTo(X(it.x0) + 6, fy); b.lineTo(X(it.x1) - 6, fy); b.stroke();
          }
          for (var s = 0; s < 120; s++) {
            b.fillStyle = rr() < 0.5 ? '#f2c94c' : '#e0a92e';
            b.beginPath(); b.ellipse(X(it.x0) + 4 + rr() * ((it.x1 - it.x0) * view.u - 8), py0 + 6 + rr() * (py1 - py0 - 12), 2.4, 1.6, rr() * 3, 0, 7); b.fill();
          }
        }
      });
      // the start and the finish
      b.strokeStyle = 'rgba(255,255,255,.8)'; b.lineWidth = 3; b.setLineDash([8, 7]);
      b.beginPath(); b.moveTo(X(0), py0); b.lineTo(X(0), py1); b.stroke(); b.setLineDash([]);
      var sq = Math.max(6, (py1 - py0) / 10);
      for (var q = 0; q * sq < py1 - py0; q++) {
        for (var col = 0; col < 2; col++) {
          b.fillStyle = (q + col) % 2 ? '#111' : '#fff';
          b.fillRect(X(course.len) + col * sq - sq, py0 + q * sq, sq, Math.min(sq, py1 - py0 - q * sq));
        }
      }
    }
    bgCache = { c: c, w: cv.width, h: cv.height, seed: course.seed, n: view.n };
    return c;
  }
  function roundRect(c, x, y, w, h, r) {
    r = Math.min(r, w / 2, h / 2);
    c.beginPath(); c.moveTo(x + r, y); c.arcTo(x + w, y, x + w, y + h, r); c.arcTo(x + w, y + h, x, y + h, r);
    c.arcTo(x, y + h, x, y, r); c.arcTo(x, y, x + w, y, r); c.closePath();
  }

  function turkeyH() { return Math.min(view.u * TK, view.laneH * 0.36); }
  function drawTurkey(p, li, k, t) {
    var y = spotY(k), hT = turkeyH() * depth(y), x = X(Math.max(k.dx + k.jx, view.lo + 0.8)), fy = feetY(li, y), lift = 0;
    if (k.hop) { var u = clamp((t - k.hop.t0) / k.hop.dur, 0, 1); lift = Math.sin(Math.PI * u) * k.hop.h * hT * 0.8; }
    var water = !k.hop && inWater(k) && k.st !== 'home';
    // the shadow: the player's colour
    g.fillStyle = p.color; g.globalAlpha = water ? 0.25 : 0.55;
    g.beginPath(); g.ellipse(x, fy, hT * 0.38 * (1 - lift / (hT * 2)), hT * 0.09, 0, 0, 7); g.fill(); g.globalAlpha = 1;
    var name = k.pose === 'walk' ? 'walk_' + k.frame : k.pose === 'stand' || k.pose === 'swim' ? 'walk_0' : k.pose;
    var im = pics[name] || pics.walk_0, by = fy - lift + (water ? hT * 0.3 + Math.sin(t * 5 + k.bob) * 2 : 0);
    g.save();
    if (water) { g.beginPath(); g.rect(x - hT, fy - hT * 2, hT * 2, hT * 2 - hT * 0.05); g.clip(); }
    g.translate(x, by);
    if (k.face < 0) g.scale(-1, 1);
    if (im) {
      var w = hT * im.width / im.height;
      g.drawImage(im, -w / 2, -hT, w, hT);
    } else drawTurkeyShape(hT, k);
    g.restore();
    if (water) {   // the water line around it
      g.strokeStyle = 'rgba(255,255,255,.7)'; g.lineWidth = 2;
      g.beginPath(); g.ellipse(x, fy - hT * 0.05, hT * 0.42, hT * 0.08, 0, 0, 7); g.stroke();
    }
    // question marks and words above it
    k.marks.forEach(function (m) {
      var a = clamp((m.until - t) / 0.4, 0, 1), rise = (t - m.t0) * hT * 0.5;
      var mx = x + m.dx * hT, my = fy - lift - hT * 1.05 - rise;
      g.globalAlpha = a;
      if (m.kind === 'say') {
        g.font = '700 ' + Math.round(hT * 0.24) + 'px system-ui, sans-serif';
        var tw = g.measureText(m.text).width + hT * 0.2;
        g.fillStyle = '#fff'; roundRect(g, mx - tw / 2, my - hT * 0.34, tw, hT * 0.34, hT * 0.1); g.fill();
        g.strokeStyle = '#12141a'; g.lineWidth = 2; g.stroke();
        g.fillStyle = '#12141a'; g.textAlign = 'center'; g.textBaseline = 'middle'; g.fillText(m.text, mx, my - hT * 0.17);
      } else {
        g.font = '900 ' + Math.round(hT * 0.42) + 'px system-ui, sans-serif';
        g.textAlign = 'center'; g.textBaseline = 'alphabetic';
        g.lineWidth = 4; g.strokeStyle = '#12141a'; g.strokeText(m.text, mx, my);
        g.fillStyle = '#ffd166'; g.fillText(m.text, mx, my);
      }
      g.globalAlpha = 1;
    });
  }
  function drawTurkeyShape(h, k) {  // until the pictures load: a turkey of circles
    g.fillStyle = '#8b5a2b'; g.strokeStyle = '#12141a'; g.lineWidth = 2;
    g.beginPath(); g.ellipse(-h * 0.25, -h * 0.55, h * 0.3, h * 0.38, 0, 0, 7); g.fill(); g.stroke();   // tail
    g.beginPath(); g.ellipse(0, -h * 0.42, h * 0.3, h * 0.24, 0, 0, 7); g.fill(); g.stroke();          // body
    var hx = h * 0.22, hy = k.pose === 'peck' ? -h * 0.12 : -h * 0.72;
    g.fillStyle = '#dde6f0'; g.beginPath(); g.arc(hx, hy, h * 0.1, 0, 7); g.fill(); g.stroke();
    g.fillStyle = '#e63946'; g.beginPath(); g.ellipse(hx + h * 0.06, hy + h * 0.1, h * 0.03, h * 0.07, 0, 0, 7); g.fill();
    g.strokeStyle = '#f4a261'; g.lineWidth = 3;
    g.beginPath(); g.moveTo(-h * 0.05, -h * 0.2); g.lineTo(-h * 0.08 - (k.frame ? h * 0.06 : 0), 0);
    g.moveTo(h * 0.07, -h * 0.2); g.lineTo(h * 0.08 + (k.frame ? 0 : h * 0.06), 0); g.stroke();
  }
  function drawBale(li, it, y) {
    var x = X((it.x0 + it.x1) / 2), fy = feetY(li, y), im = pics.bale, w = (it.x1 - it.x0 + 0.35) * view.u * depth(y), h;
    if (im) { h = w * im.height / im.width; g.drawImage(im, x - w / 2, fy - h * 0.92, w, h); }
    else h = w * 0.68;
    if (!im) { g.fillStyle = '#e9c46a'; g.strokeStyle = '#12141a'; g.lineWidth = 2; g.fillRect(x - w / 2, fy - h, w, h); g.strokeRect(x - w / 2, fy - h, w, h); }
  }
  function drawProps(li, it) {
    var hT = turkeyH(), py0 = laneTop(li) + view.laneH * 0.3;
    if (it.k === 'grain' && pics.sack) {
      var h = hT * 0.7, w = h * pics.sack.width / pics.sack.height;
      g.drawImage(pics.sack, X(it.x0) - w * 0.2, py0 - h * 0.55, w, h);
    } else if (it.k === 'pond') {
      for (var i = 0; i < 2; i++) {
        var im = REEDS[(it.seed + i + li) % 3];
        if (!im) continue;
        var rh = hT * (0.9 - i * 0.2), rw = rh * im.width / im.height;
        g.drawImage(im, X(i ? it.x1 : it.x0) - rw / 2, py0 - rh * 0.65, rw, rh);
      }
    }
  }
  function drawHud(p, li, t) {
    var y0 = laneTop(li), lh = view.laneH, w = view.hud, pad = 8;
    g.fillStyle = 'rgba(15,17,24,.82)'; roundRect(g, 4, y0 + 4, w - 4, lh - 8, 12); g.fill();
    g.fillStyle = p.color; g.fillRect(4, y0 + 4, 6, lh - 8);
    var fs = clamp(lh * 0.12, 12, 22);
    g.font = '800 ' + fs + 'px system-ui, sans-serif'; g.textAlign = 'left'; g.textBaseline = 'top';
    g.fillStyle = p.connected ? '#fff' : '#888';
    var nm = (phase !== 'lobby' && p.place ? p.place + '. ' : '') + p.name;
    while (nm.length > 2 && g.measureText(nm).width > w - 26) nm = nm.slice(0, -2) + '…';
    g.fillText(nm, 18, y0 + 10);
    // the voice against one's own note: ⤴ above, the note in the middle, ⬇ below
    var mx = 18, my = y0 + 14 + fs, mw = w - 26, mh = lh - 26 - fs - fs * 1.1, z = zones(p), R = 9;
    var hi = p.tune === 'high' ? UP_MIN : z.hi;   // tuning the jump: anything this far above counts
    function Y(d) { return my + mh / 2 - clamp(d, -R, R) / R * mh / 2; }
    g.fillStyle = 'rgba(255,255,255,.05)'; g.fillRect(mx, my, mw, mh);
    g.fillStyle = p.tune === 'high' ? 'rgba(76,201,240,.45)' : 'rgba(76,201,240,.22)'; g.fillRect(mx, Y(R), mw, Y(hi) - Y(R));
    g.fillStyle = 'rgba(255,183,77,.22)'; g.fillRect(mx, Y(-z.low), mw, Y(-R) - Y(-z.low));
    g.fillStyle = 'rgba(123,211,137,.3)'; g.fillRect(mx, Y(Math.min(z.up, hi)), mw, Y(-z.down) - Y(Math.min(z.up, hi)));
    if (p.home != null) {   // the last seconds of the voice, coloured by what the turkeys made of it
      var span = 2.5, cut = p.vt - span, col = { own: '#7bd389', high: '#4cc9f0', low: '#ffb74d', odd: '#ff5c5c' };
      p.trace.forEach(function (f) {
        if (f.t < cut) return;
        g.fillStyle = p.tune === 'high' && f.d >= UP_MIN ? col.high : col[zoneOf(p, f.d)];
        g.fillRect(mx + mw * (1 - (p.vt - f.t) / span) - 2, Y(f.d) - 2, 4, 4);
      });
    }
    var fs2 = clamp(mh * 0.17, 9, 15);
    g.font = '700 ' + fs2 + 'px system-ui, sans-serif'; g.textBaseline = 'middle';
    function label(text, y, col) {
      var tw = g.measureText(text).width + 8;
      g.fillStyle = 'rgba(15,17,24,.7)'; roundRect(g, mx + 2, y - fs2 * 0.7, tw, fs2 * 1.4, 4); g.fill();
      g.fillStyle = col || 'rgba(255,255,255,.85)'; g.fillText(text, mx + 6, y);
    }
    if (p.tune === 'high') label('⤴ ' + _('«бо!» повыше'), (Y(R) + Y(hi)) / 2, '#ffd166');
    else label('⤴ ' + _('прыжок'), (Y(R) + Y(hi)) / 2);
    label('⬇ ' + _('ниже'), (Y(-R) + Y(-z.low)) / 2);
    if (p.home == null) label(_('скажите «бо-бо»'), Y(0), '#ffd166');
    else label(_('свой голос'), Y(0));
    // what the flock needs
    if (phase === 'run' || phase === 'done') {
      var nd = NEED[p.need] || NEED.wait;
      g.font = '800 ' + clamp(lh * 0.1, 11, 18) + 'px system-ui, sans-serif'; g.textBaseline = 'bottom';
      g.fillStyle = p.need === 'gather' || p.need === 'jump' ? '#ffd166' : '#c9ccd6';
      g.fillText((nd.icon + ' ' + nd.text).trim(), 18, y0 + lh - 8);
    } else if (!p.connected) {
      g.font = '700 ' + clamp(lh * 0.09, 10, 15) + 'px system-ui, sans-serif'; g.textBaseline = 'bottom'; g.fillStyle = '#ff8a8a';
      g.fillText(_('телефон отключён'), 18, y0 + lh - 8);
    }
  }
  function drawLaneHint(p, li, t) {  // over the flock's leader: what it needs now
    if (phase !== 'run' || p.done) return;
    var fl = flock(p), lead = fl.length ? fl.reduce(function (a, b) { return a.x > b.x ? a : b; }) : null;
    if (!lead) { var ss = strays(p); lead = ss[0]; }
    if (!lead) return;
    var nd = NEED[p.need];
    if (!nd || !nd.text) return;
    var hT = turkeyH(), x = X(lead.dx) + hT * 0.9, y = laneTop(li) + view.laneH * 0.16;
    var txt = nd.icon + ' ' + nd.text;
    g.font = '800 ' + Math.round(clamp(hT * 0.3, 12, 24)) + 'px system-ui, sans-serif';
    var tw = g.measureText(txt).width + 16, th = clamp(hT * 0.42, 18, 34);
    x = clamp(x, view.hud + 10, view.w - tw - 6);
    var pulse = p.need === 'jump' || p.need === 'gather' ? 0.75 + 0.25 * Math.sin(t * 8) : 1;
    g.globalAlpha = pulse;
    g.fillStyle = 'rgba(18,20,26,.85)'; roundRect(g, x, y - th / 2, tw, th, th / 2); g.fill();
    g.strokeStyle = p.color; g.lineWidth = 2; g.stroke();
    g.fillStyle = '#fff'; g.textAlign = 'left'; g.textBaseline = 'middle'; g.fillText(txt, x + 8, y + 1);
    g.globalAlpha = 1;
  }
  function draw(t) {
    layout(false);
    if (!course || !view.w) return;
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.drawImage(drawBackground(), 0, 0);
    g.setTransform(view.k, 0, 0, view.k, 0, 0);
    var ps = lanePlayers();
    if (!ps.length) {   // left of the lobby card when it is up, in as many lines as it takes
      var right = view.w, card = $('tkLobby');
      if (!card.hidden) right = card.querySelector('.tk-card').getBoundingClientRect().left - cv.getBoundingClientRect().left;
      var fs = Math.round(view.h * 0.035), cx = (view.hud + right) / 2, maxW = (right - view.hud) * 0.86;
      g.font = '700 ' + fs + 'px system-ui, sans-serif'; g.fillStyle = 'rgba(255,255,255,.85)';
      g.textAlign = 'center'; g.textBaseline = 'middle';
      var words = _('Подключите телефоны-микрофоны — у каждого будет своя дорожка и своя стая').split(' '), lines = [''];
      words.forEach(function (w) {
        var tryL = lines[lines.length - 1] ? lines[lines.length - 1] + ' ' + w : w;
        if (g.measureText(tryL).width > maxW && lines[lines.length - 1]) lines.push(w); else lines[lines.length - 1] = tryL;
      });
      g.lineWidth = Math.max(3, fs * 0.16); g.strokeStyle = 'rgba(20,24,16,.55)'; g.lineJoin = 'round';
      lines.forEach(function (l, i) {
        var y = view.h / 2 + (i - (lines.length - 1) / 2) * fs * 1.3;
        g.strokeText(l, cx, y); g.fillText(l, cx, y);
      });
    }
    ps.forEach(function (p, li) {
      course.items.forEach(function (it) { drawProps(li, it); });
      // the bales and the turkeys, back to front
      var things = [];
      course.items.forEach(function (it) { if (it.k === 'bale') [0.05, 0.5, 0.95].forEach(function (y) { things.push({ y: y, bale: it }); }); });
      p.turkeys.forEach(function (k) { things.push({ y: spotY(k) + 0.001, k: k }); });
      things.sort(function (a, b) { return a.y - b.y; });
      things.forEach(function (o) { if (o.bale) drawBale(li, o.bale, o.y); else drawTurkey(p, li, o.k, t); });
      particles.forEach(function (q) {
        if (q.slot !== p.slot) return;
        var px = X(q.x), py = feetY(li, q.y) - q.z * turkeyH() * 0.5, a = 1 - q.age / q.life;
        g.globalAlpha = a;
        if (q.kind === 'ring') { g.strokeStyle = '#fff'; g.lineWidth = 1.5; g.beginPath(); g.ellipse(px, py, 6 + q.age * 30, 2 + q.age * 8, 0, 0, 7); g.stroke(); }
        else { g.fillStyle = '#bfe3ff'; g.beginPath(); g.arc(px, py, 3, 0, 7); g.fill(); }
        g.globalAlpha = 1;
      });
      drawLaneHint(p, li, t);
      drawHud(p, li, t);
    });
  }

  // ---------- the lobby's list ----------
  var NOTES = [_('до'), _('до♯'), _('ре'), _('ре♯'), _('ми'), _('фа'), _('фа♯'), _('соль'), _('соль♯'), _('ля'), _('ля♯'), _('си')];
  function noteName(m) { return NOTES[((Math.round(m) % 12) + 12) % 12]; }
  function lobbyInfo(t) {
    if ($('tkLobby').hidden) return;
    var ps = connectedList();
    put($('tkWho'), ps.length ? ps.map(function (p) {
      var heard = t - p.heardAt < 1.5 && p.zone && t - p.zoneAt < 1.5;
      var say = p.home == null ? _('скажите «бо-бо-бо» обычным голосом') : p.tune === 'high' ? _('теперь «бо!» повыше — как для прыжка') :
        '✓ ' + _('нота {note}, прыжок от {jump}', { note: noteName(p.home), jump: noteName(p.home + zones(p).hi) });
      return '<button type="button" class="tk-chip' + (p.tune ? '' : ' tuned') + (heard ? ' heard' : '') + '" data-slot="' + p.slot +
        '" title="' + esc(_('Настроить голос заново')) + '"><i style="background:' + esc(p.color) + '"></i>' +
        esc(p.name) + ' <small>' + esc(say) + '</small><b>🎚️</b></button>';
    }).join('') : '<span class="muted">' + _('Пока ни одного телефона') + '</span>');
    put($('tkMsg'), noPhones && !ps.length ? _('Подключите хотя бы один телефон-микрофон') : '');
  }

  // ---------- the loop ----------
  var last = now();
  function loop() {
    var t = now(), dt = clamp(t - last, 0, 0.1);
    last = t;
    tick(t, dt);
    bar();
    draw(t);
    lobbyInfo(t);
    sendState(false);
    requestAnimationFrame(loop);
  }

  // ---------- controls ----------
  var selLevel = $('tkLevel'), selCourse = $('tkCourse');
  selLevel.value = cfg.level; selCourse.value = cfg.course;
  selLevel.onchange = function () { cfg.level = this.value; save(); this.blur(); };
  selCourse.onchange = function () { cfg.course = this.value; save(); this.blur(); if (phase === 'lobby' || phase === 'done') { setCourse(course.seed); toLobby(); } };
  function soundBtn() { $('tkSound').textContent = cfg.sound ? '🔊' : '🔇'; }
  soundBtn();
  $('tkSound').onclick = function () { cfg.sound = !cfg.sound; save(); soundBtn(); if (cfg.sound) audio(); this.blur(); };
  $('tkNew').onclick = function () { this.blur(); if (phase !== 'count' && phase !== 'run') newCourse(); };
  $('tkStart').onclick = function () { this.blur(); if (phase === 'count' || phase === 'run') stop(); else start(); };
  $('tkRestart').onclick = function () { this.blur(); restart(); };
  $('tkFull').onclick = function () {
    this.blur();
    if (document.fullscreenElement) document.exitFullscreen(); else document.documentElement.requestFullscreen().catch(function () { /* ignore */ });
  };
  $('tkWho').onclick = function (e) {   // a click on a player: tune that voice afresh
    var b = e.target.closest('[data-slot]');
    if (b && players[b.dataset.slot]) { retune(players[b.dataset.slot]); sendState(true); }
  };
  $('tkResults').onclick = function (e) {
    var b = e.target.closest('[data-act]');
    if (!b) return;
    if (b.dataset.act === 'again') restart(); else newCourse();
  };
  document.addEventListener('pointerdown', function () { audio(); }, { once: true });
  document.addEventListener('keydown', function (e) {
    if (e.target.tagName === 'SELECT' || e.target.tagName === 'INPUT') return;
    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); if (phase === 'lobby' || phase === 'done') restart(); }
    else if (e.code === 'KeyN') { if (phase === 'lobby' || phase === 'done') newCourse(); }
    else if (e.code === 'KeyR') { if (phase !== 'lobby') restart(); }
    else if (e.key === 'Escape') stop();
  });
  window.addEventListener('resize', function () { layout(true); });

  fetch('/api/live/join').then(function (r) { return r.json(); }).then(function (j) {
    $('tkQr').src = j.qr; $('tkUrl').textContent = j.url;
  }).catch(function () { /* the QR is a convenience */ });

  // a test hook: what is going on (read-only)
  window.__turkeys = function () {
    return { phase: phase, seed: course && course.seed, len: course && course.len, audio: ac && ac.state,
             calls: { gobble: calls.gobble.length, bump: calls.bump.length, cluck: calls.cluck.length, played: played },
             items: course && course.items.map(function (it) { return [it.k, Math.round(it.x0 * 100) / 100, Math.round(it.x1 * 100) / 100]; }),
             players: lanePlayers().map(function (p) {
               return { slot: p.slot, name: p.name, home: p.home, home0: p.home0, tune: p.tune, up: p.up, zones: zones(p),
                        need: p.need, done: p.done, time: p.time, place: p.place,
                        zone: p.zone, stat: p.stat, connected: p.connected, sylls: p.sylls, lag: p.lag,
                        behind: Math.round((now() - p.vt) * 100) / 100,
                        log: (p.slog || []).slice(-12),
                        turkeys: p.turkeys.map(function (k) {
                          return { x: Math.round(k.x * 100) / 100, st: k.st, pose: k.pose, face: k.face,
                                   jx: Math.round(k.jx * 100) / 100, jy: Math.round(k.jy * 100) / 100 };
                        }) };
             }) };
  };

  var seed = +document.body.dataset.seed || 1 + Math.floor(Math.random() * 99999);
  setCourse(seed);
  toLobby();
  connect();
  requestAnimationFrame(loop);
})();
