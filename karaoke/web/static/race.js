/* Гонка голосом: a game for the TV. The phones (the Cat RaOke app) are the steering wheels — tilt to turn, buttons
   for forward / back — and the voice is the gas: a car goes while its singer holds the note on the screen (any octave;
   the closer, the faster). The track is a random closed loop (its number is in the address: ?t=…), as wide as the
   number of players needs. The first to drive LAPS laps wins.
   The server (karaoke/live) only passes things on: the phones' voices ("voice"), wheels ("steer") and start buttons
   ("race_cmd") to this page, and this page's state ("race") to the phones. */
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

  // ---------- notes ----------
  var RU = [_('до'), _('до♯'), _('ре'), _('ре♯'), _('ми'), _('фа'), _('фа♯'), _('соль'), _('соль♯'), _('ля'), _('ля♯'), _('си')];
  var EN = ['C', 'C♯', 'D', 'D♯', 'E', 'F', 'F♯', 'G', 'G♯', 'A', 'A♯', 'B'];
  var TWO = RU[0] !== EN[0];  // solfège languages show both names
  function pc(m) { return ((Math.round(m) % 12) + 12) % 12; }
  function noteHtml(m) { return TWO ? esc(RU[pc(m)].toUpperCase()) + '<small>' + EN[pc(m)] + '</small>' : EN[pc(m)]; }
  function noteText(m) { return TWO ? RU[pc(m)] + ' (' + EN[pc(m)] + ')' : EN[pc(m)]; }
  // how far m is from the note, in semitones, in whatever octave is nearest: -6 … +6
  function dev(m, note) { var d = (((m - note) % 12) + 12) % 12; return d >= 6 ? d - 12 : d; }
  var NOTE_LO = 55;  // the notes asked for: G3 … F♯4 (one of each), played with the octave above

  // ---------- settings (this screen) ----------
  var LEVELS = { easy: [50, 150], normal: [30, 100], hard: [15, 60] };  // cents: full gas within, none beyond
  var LS_KEY = 'karaoke.race';
  // the wheel: [curve, turn rate at full lock (rad/s)]. The curve makes small tilts gentle; the phone gives full lock at 40°
  var STEER = { soft: [2.2, 1.6], normal: [1.7, 2.0], sharp: [1.0, 2.6] };
  // the wheel unwinds by itself, like a car's: the phone held still this long (s) …, then back to straight with this
  // time constant (s); tilting it further than ST_MOVE (of full lock, ~1.5°) counts as turning on
  var ST_HOLD = 0.25, ST_UNWIND = 0.7, ST_MOVE = 0.04;
  var cfg = { level: 'normal', every: 20, sound: true, steer: 'normal' };
  try {
    var saved = JSON.parse(localStorage.getItem(LS_KEY) || 'null');
    if (saved) for (var key in saved) if (key in cfg) cfg[key] = saved[key];
  } catch (e) { /* ignore */ }
  if (!LEVELS[cfg.level]) cfg.level = 'normal';
  if (!STEER[cfg.steer]) cfg.steer = 'normal';
  function save() { try { localStorage.setItem(LS_KEY, JSON.stringify(cfg)); } catch (e) { /* ignore */ } }
  var AUTO = /[?&]auto=1\b/.test(location.search);  // tests: the page steers every car along the track

  // ---------- the world ----------
  var LAPS = 3, WW = 1600, WH = 1100;   // the world; WW follows the field's shape (fitWorld): the track fills the width
  var STEP = 6;                 // the centre line: a point every 6 units
  var GRASS = 28;               // the sand between the kerb and the barrier (slow)
  var CAR_L = 32, CAR_W = 18, CAR_R = 11;
  var VMAX = 220, VMAX_OFF = 80, VREV = 90, ACC = 215, DRAG = 0.32, DRAG_OFF = 1.8, TURN = 2.6;
  var WINDOW = 0.22;            // s of voice behind the gas
  var BLEED_DB = 7;             // the same note heard this much louder by another phone = that one's singer
  var FINISH_WAIT = 25;         // s the others get after the winner
  function widthFor(n) { return 50 + 22 * clamp(n, 1, 4); }   // four cars side by side at the most
  var W_MAX = widthFor(4), TUBE = W_MAX / 2 + GRASS;
  var R_MIN = TUBE + 18;        // the tightest bend (centre line): wider than the road and the sand around it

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

  // ---------- the track: a random loop of control points → a smooth closed line, checked to be drivable ----------
  function spline(pts) {  // closed centripetal Catmull-Rom (no loops or cusps)
    var out = [], n = pts.length;
    function tj(t, a, b) { return t + Math.sqrt(Math.hypot(b[0] - a[0], b[1] - a[1])); }
    function mix(a, b, ta, tb, t) { var u = (t - ta) / (tb - ta); return [a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u]; }
    for (var i = 0; i < n; i++) {
      var p0 = pts[(i + n - 1) % n], p1 = pts[i], p2 = pts[(i + 1) % n], p3 = pts[(i + 2) % n];
      var t0 = 0, t1 = tj(t0, p0, p1), t2 = tj(t1, p1, p2), t3 = tj(t2, p2, p3);
      for (var k = 0; k < 24; k++) {
        var t = t1 + (t2 - t1) * k / 24;
        var a1 = mix(p0, p1, t0, t1, t), a2 = mix(p1, p2, t1, t2, t), a3 = mix(p2, p3, t2, t3, t);
        var b1 = mix(a1, a2, t0, t2, t), b2 = mix(a2, a3, t1, t3, t);
        out.push(mix(b1, b2, t1, t2, t));
      }
    }
    return out;
  }
  function resample(dense) {  // → points every STEP along the closed line
    var n = dense.length, seg = [], L = 0, i;
    for (i = 0; i < n; i++) {
      var a = dense[i], b = dense[(i + 1) % n], d = Math.hypot(b[0] - a[0], b[1] - a[1]);
      seg.push(d); L += d;
    }
    var m = Math.max(8, Math.round(L / STEP)), step = L / m, xs = [], ys = [], j = 0, acc = 0;
    for (i = 0; i < m; i++) {
      var want = i * step;
      while (j < n - 1 && acc + seg[j] < want) { acc += seg[j]; j++; }
      var u = seg[j] ? (want - acc) / seg[j] : 0, p = dense[j], q = dense[(j + 1) % n];
      xs.push(p[0] + (q[0] - p[0]) * u); ys.push(p[1] + (q[1] - p[1]) * u);
    }
    return { x: xs, y: ys, step: step };
  }
  function radius(c, i, k) {  // circumradius through the points k before and k after i
    var n = c.x.length, a = (i - k + n) % n, b = (i + k) % n;
    var ax = c.x[a], ay = c.y[a], bx = c.x[i], by = c.y[i], cx = c.x[b], cy = c.y[b];
    var cr = Math.abs((bx - ax) * (cy - ay) - (by - ay) * (cx - ax));
    if (cr < 1e-6) return Infinity;
    return Math.hypot(bx - ax, by - ay) * Math.hypot(cx - bx, cy - by) * Math.hypot(ax - cx, ay - cy) / (2 * cr);
  }
  function drivable(c) {
    var n = c.x.length, L = n * c.step, i, j;
    var k = WW / 1600;
    if (L < 2300 * k || L > 5200 * k) return false;
    for (i = 0; i < n; i++) {
      if (c.x[i] < TUBE + 12 || c.x[i] > WW - TUBE - 12 || c.y[i] < TUBE + 12 || c.y[i] > WH - TUBE - 12) return false;
      if (radius(c, i, 5) < R_MIN) return false;
    }
    // parts of the loop far apart along it stay apart on the ground: no shortcuts, every barrier where it belongs
    var gap = Math.ceil(Math.PI * R_MIN / c.step), sep2 = Math.pow(2 * TUBE + 16, 2);
    for (i = 0; i < n; i += 2) {
      for (j = i + gap; j <= i + n - gap && j < n; j += 2) {
        var dx = c.x[i] - c.x[j], dy = c.y[i] - c.y[j];
        if (dx * dx + dy * dy < sep2) return false;
      }
    }
    return true;
  }
  function shape(r) {
    var k = 7 + Math.floor(r() * 6), rot = r() * Math.PI * 2, rad = [], pts = [], i;
    for (i = 0; i < k; i++) rad.push(0.3 + 0.7 * r());
    if (r() < 0.9) rad[Math.floor(r() * k)] = 0.12 + 0.15 * r();   // a deep bay: a hairpin
    for (i = 0; i < k; i++) {
      var rr = 0.7 * rad[i] + 0.15 * (rad[(i + k - 1) % k] + rad[(i + 1) % k]);
      var a = rot + (i + (r() - 0.5) * 0.7) / k * Math.PI * 2;
      pts.push([rr * Math.cos(a), rr * Math.sin(a)]);
    }
    // stretched over the whole field: the longest track and the gentlest bends this shape can have
    var d = spline(pts), x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity, m = TUBE + 14;
    d.forEach(function (p) { x0 = Math.min(x0, p[0]); x1 = Math.max(x1, p[0]); y0 = Math.min(y0, p[1]); y1 = Math.max(y1, p[1]); });
    var sx = (WW - 2 * m) / (x1 - x0), sy = (WH - 2 * m) / (y1 - y0);
    return relax(resample(d.map(function (p) { return [m + (p[0] - x0) * sx, m + (p[1] - y0) * sy]; })));
  }
  function relax(c) {  // bends tighter than R_MIN: smoothed where they are, a little at a time
    for (var it = 0; it < 40; it++) {
      var n = c.x.length, tight = [], i, j;
      for (i = 0; i < n; i++) if (radius(c, i, 5) < R_MIN * 1.04) tight.push(i);
      if (!tight.length) break;
      var mark = new Uint8Array(n);
      tight.forEach(function (i) { for (var d = -8; d <= 8; d++) mark[(i + d + n) % n] = 1; });
      for (var pass = 0; pass < 6; pass++) {
        var x = c.x.slice(), y = c.y.slice();
        for (i = 0; i < n; i++) {
          if (!mark[i]) continue;
          var a = (i + n - 1) % n, b = (i + 1) % n;
          x[i] = 0.5 * c.x[i] + 0.25 * (c.x[a] + c.x[b]); y[i] = 0.5 * c.y[i] + 0.25 * (c.y[a] + c.y[b]);
        }
        c.x = x; c.y = y;
      }
      if (it % 5 === 4) {
        var pts = [];
        for (j = 0; j < c.x.length; j++) pts.push([c.x[j], c.y[j]]);
        c = resample(pts);
      }
    }
    var q = [];
    for (var k = 0; k < c.x.length; k++) q.push([c.x[k], c.y[k]]);
    return resample(q);
  }
  // the outline of a few joined squares (an L, a U, a T…) with rounded corners: straights, hairpins and bays
  function cellsSimple(cells, C, R) {  // one piece without holes, no two squares touching only at a corner
    function has(x, y) { return !!cells[x + ',' + y]; }
    var x, y;
    for (y = -1; y < R; y++) {
      for (x = -1; x < C; x++) {
        var a = has(x, y), b = has(x + 1, y), c = has(x, y + 1), d = has(x + 1, y + 1);
        if ((a && d && !b && !c) || (b && c && !a && !d)) return false;
      }
    }
    var seen = {}, stack = [[-1, -1]], free = 0, filled = Object.keys(cells).length;
    seen['-1,-1'] = 1;
    while (stack.length) {  // the empty squares all reach the edge: no holes
      var q = stack.pop();
      free++;
      [[1, 0], [-1, 0], [0, 1], [0, -1]].forEach(function (dd) {
        var nx = q[0] + dd[0], ny = q[1] + dd[1], k = nx + ',' + ny;
        if (nx < -1 || ny < -1 || nx > C || ny > R || seen[k] || cells[k]) return;
        seen[k] = 1; stack.push([nx, ny]);
      });
    }
    return free === (C + 2) * (R + 2) - filled;
  }
  function outline(cells) {  // the squares' border as one loop of corner points (clockwise on the screen)
    function has(x, y) { return !!cells[x + ',' + y]; }
    var next = {}, first = null;
    Object.keys(cells).forEach(function (k) {
      var x = +k.split(',')[0], y = +k.split(',')[1];
      if (!has(x, y - 1)) next[x + ',' + y] = [x + 1, y];
      if (!has(x + 1, y)) next[(x + 1) + ',' + y] = [x + 1, y + 1];
      if (!has(x, y + 1)) next[(x + 1) + ',' + (y + 1)] = [x, y + 1];
      if (!has(x - 1, y)) next[x + ',' + (y + 1)] = [x, y];
    });
    first = Object.keys(next)[0];
    var pts = [], k = first, guard = 0;
    do { var v = k.split(',').map(Number); pts.push(v); k = next[k].join(','); } while (k !== first && ++guard < 400);
    return pts.filter(function (p, i) {  // only the corners
      var a = pts[(i + pts.length - 1) % pts.length], b = pts[(i + 1) % pts.length];
      return (p[0] - a[0]) * (b[1] - p[1]) - (p[1] - a[1]) * (b[0] - p[0]) !== 0;
    });
  }
  function blocks(r) {
    var R = 3, C = Math.max(4, Math.round(R * (WW - 250) / (WH - 250)));   // square-ish cells on this field
    var want = 4 + Math.floor(r() * (C + 2)), cells = {}, list = [], guard;
    var sx = Math.floor(r() * C), sy = Math.floor(r() * R);
    cells[sx + ',' + sy] = 1; list.push([sx, sy]);
    for (guard = 0; list.length < want && guard < 300; guard++) {
      var b = list[Math.floor(r() * list.length)], d = [[1, 0], [-1, 0], [0, 1], [0, -1]][Math.floor(r() * 4)];
      var nx = b[0] + d[0], ny = b[1] + d[1], k = nx + ',' + ny;
      if (nx < 0 || ny < 0 || nx >= C || ny >= R || cells[k]) continue;
      cells[k] = 1;
      if (!cellsSimple(cells, C, R)) { delete cells[k]; continue; }
      list.push([nx, ny]);
    }
    if (list.length < 4) return null;
    var g = outline(cells);
    if (g.length === 4 && r() < 0.85) return null;   // a plain rectangle (an oval on the screen): mostly not
    var x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity, m = TUBE + 14, i;
    g.forEach(function (p) { x0 = Math.min(x0, p[0]); x1 = Math.max(x1, p[0]); y0 = Math.min(y0, p[1]); y1 = Math.max(y1, p[1]); });
    var P = g.map(function (p) { return [m + (p[0] - x0) / (x1 - x0) * (WW - 2 * m), m + (p[1] - y0) / (y1 - y0) * (WH - 2 * m)]; });
    var n = P.length, out = [];
    for (i = 0; i < n; i++) {
      var A = P[(i + n - 1) % n], V = P[i], B = P[(i + 1) % n];
      var la = Math.hypot(V[0] - A[0], V[1] - A[1]), lb = Math.hypot(B[0] - V[0], B[1] - V[1]);
      var most = Math.min(la, lb) / 2;                    // each corner takes at most half of each side
      if (most < R_MIN) return null;
      var rad = Math.max(R_MIN, most * (0.75 + 0.25 * r()));
      var d1 = [(V[0] - A[0]) / la, (V[1] - A[1]) / la], d2 = [(B[0] - V[0]) / lb, (B[1] - V[1]) / lb];
      var p1 = [V[0] - d1[0] * rad, V[1] - d1[1] * rad], cc = [p1[0] + d2[0] * rad, p1[1] + d2[1] * rad];
      var a0 = Math.atan2(p1[1] - cc[1], p1[0] - cc[0]), a1 = Math.atan2(V[1] + d2[1] * rad - cc[1], V[0] + d2[0] * rad - cc[0]);
      var sw = a1 - a0;
      while (sw > Math.PI) sw -= 2 * Math.PI;
      while (sw < -Math.PI) sw += 2 * Math.PI;
      for (var q = 0; q <= 16; q++) out.push([cc[0] + rad * Math.cos(a0 + sw * q / 16), cc[1] + rad * Math.sin(a0 + sw * q / 16)]);
    }
    return resample(out);
  }
  function makeTrack(seed) {
    var r = rng(seed), c = null, tries;
    for (tries = 0; tries < 800 && !c; tries++) {
      c = r() < 0.7 ? blocks(r) : shape(r);       // mostly squares' outlines, sometimes a smooth loop
      if (c && !drivable(c)) c = null;
    }
    if (!c) {  // never seen; an oval just in case
      var o = [];
      for (var q = 0; q < 12; q++) o.push([WW / 2 + WW * 0.35 * Math.cos(q / 12 * 6.283), WH / 2 + 300 * Math.sin(q / 12 * 6.283)]);
      c = resample(spline(o));
    }
    if (r() < 0.5) { c.x.reverse(); c.y.reverse(); }
    var n = c.x.length, best = 0, bestV = Infinity, i, j;
    for (i = 0; i < n; i++) {  // the start: the middle of the straightest stretch
      var s = 0;
      for (j = -15; j <= 15; j += 3) s += 1 / radius(c, (i + j + n) % n, 5);
      if (s < bestV) { bestV = s; best = i; }
    }
    var x = c.x.slice(best).concat(c.x.slice(0, best)), y = c.y.slice(best).concat(c.y.slice(0, best));
    var tx = [], ty = [];
    for (i = 0; i < n; i++) {
      var dx = x[(i + 1) % n] - x[(i + n - 1) % n], dy = y[(i + 1) % n] - y[(i + n - 1) % n], d = Math.hypot(dx, dy) || 1;
      tx.push(dx / d); ty.push(dy / d);
    }
    return { seed: seed, n: n, x: x, y: y, tx: tx, ty: ty, step: c.step, L: n * c.step, tries: tries };
  }
  // the nearest centre-line point near index `hint` (or anywhere): its index, the distance along the loop, and the
  // side offset (+ = to the right of the driving direction)
  function nearest(tr, px, py, hint) {
    var n = tr.n, best = 0, bd = Infinity, lo = 0, hi = n - 1, i, j;
    if (hint != null) { lo = hint - 45; hi = hint + 45; }
    for (j = lo; j <= hi; j++) {
      i = ((j % n) + n) % n;
      var dx = px - tr.x[i], dy = py - tr.y[i], d = dx * dx + dy * dy;
      if (d < bd) { bd = d; best = i; }
    }
    var ex = px - tr.x[best], ey = py - tr.y[best];
    var u = ex * tr.tx[best] + ey * tr.ty[best], lat = -ex * tr.ty[best] + ey * tr.tx[best];
    var s = best * tr.step + u;
    return { i: best, u: u, s: ((s % tr.L) + tr.L) % tr.L, lat: lat };
  }
  function pointAt(tr, s, lat) {
    s = ((s % tr.L) + tr.L) % tr.L;
    var f = s / tr.step, i = Math.floor(f) % tr.n, k = (i + 1) % tr.n, u = f - Math.floor(f);
    var x = tr.x[i] + (tr.x[k] - tr.x[i]) * u, y = tr.y[i] + (tr.y[k] - tr.y[i]) * u;
    var tx = tr.tx[i] + (tr.tx[k] - tr.tx[i]) * u, ty = tr.ty[i] + (tr.ty[k] - tr.ty[i]) * u, d = Math.hypot(tx, ty) || 1;
    tx /= d; ty /= d;
    return { x: x - ty * (lat || 0), y: y + tx * (lat || 0), h: Math.atan2(ty, tx), i: i };
  }

  // ---------- state ----------
  var SID = Math.random().toString(36).slice(2, 10);   // this page: the phones open the wheel once per page
  var track = null, width = widthFor(1);
  var phase = 'lobby';                                  // lobby → count → run → done
  var players = {};                                     // by slot: every phone seen (racers keep theirs when gone)
  var racers = [];                                      // slots in the race (lobby: the connected phones)
  var goT = 0, raceT0 = 0, endT = Infinity, finished = 0, bannerUntil = 0;
  var notes = [], nextNote = null, nextChange = Infinity;
  var quietWins = [];                                   // page-clock windows when the TV itself makes a sound
  var particles = [];
  var rand = Math.random;

  function newPlayer(slot) {
    return { slot: slot, name: '', color: '#ffffff', connected: false, fr: [], offs: [], lags: [], lag: 0.3, heardAt: -1e9,
             steer: 0, dir: 1, steerAt: -1e9, wheel: true, tone: false, gas: 0, target: 0, cents: null, car: null };
  }
  function racerList() { return racers.map(function (s) { return players[s]; }).filter(Boolean); }
  function connectedList() {
    return Object.keys(players).map(function (k) { return players[k]; })
      .filter(function (p) { return p.connected; }).sort(function (a, b) { return a.slot - b.slot; });
  }

  // ---------- the note ----------
  function pickNote(prev) {
    if (prev == null) return NOTE_LO + Math.floor(rand() * 12);
    var step = (2 + Math.floor(rand() * 6)) * (rand() < 0.5 ? -1 : 1);
    return NOTE_LO + ((((prev + step) - NOTE_LO) % 12) + 12) % 12;
  }
  function noteAt(t) {
    for (var i = notes.length - 1; i >= 0; i--) if (notes[i].t <= t) return notes[i].m;
    return notes.length ? notes[0].m : null;
  }
  function curNote() { return noteAt(now()); }

  // ---------- sound (the phones hear it too: the voice is not counted while the TV sounds) ----------
  var ac = null, master = null;
  function audio() {
    if (!ac) {
      try {
        ac = new (window.AudioContext || window.webkitAudioContext)();
        master = ac.createGain(); master.gain.value = 0.6; master.connect(ac.destination);
      } catch (e) { ac = null; return null; }
    }
    if (ac.state === 'suspended') ac.resume().catch(function () { /* needs a click */ });
    return ac;
  }
  function tone(midi, dur, vol, delay, type) {
    if (!cfg.sound) return;
    var a = audio();
    if (!a || a.state !== 'running') return;
    var t0 = a.currentTime + 0.02 + (delay || 0), o = a.createOscillator(), gn = a.createGain();
    o.type = type || 'triangle';
    o.frequency.value = 440 * Math.pow(2, (midi - 69) / 12);
    gn.gain.setValueAtTime(0, t0);
    gn.gain.linearRampToValueAtTime(vol, t0 + 0.03);
    gn.gain.setValueAtTime(vol, Math.max(t0 + 0.03, t0 + dur - 0.12));
    gn.gain.linearRampToValueAtTime(0, t0 + dur);
    o.connect(gn); gn.connect(master);
    o.start(t0); o.stop(t0 + dur + 0.05);
    var s = now() + (delay || 0);
    quietWins.push([s, s + dur + 0.5]);  // speakers, the room, the phone: a margin for every delay on the way
  }
  // the note: from the phones when every one in the race can (app 1.9+: each in the singer's hand), else from the TV
  var TONE_S = 0.9, toneId = 0, toneM = null, toneAt = -1e9;
  function phonesPlay() {
    var ps = phase === 'lobby' ? connectedList() : racerList().filter(function (p) { return p.connected; });
    return ps.length > 0 && ps.every(function (p) { return p.tone; });
  }
  function playNote(m) {
    if (!phonesPlay()) { tone(m, TONE_S, 0.32); tone(m + 12, TONE_S, 0.1); return; }
    toneId++; toneM = m; toneAt = now();
    quietWins.push([toneAt, toneAt + TONE_S + 1.0]);   // the way to the phones, their speakers, the room
    sendState(true);
  }
  var noise = null;
  function click(vol, dur) {  // a click of noise: no pitch, so the voices need not be ignored while it sounds
    if (!cfg.sound) return;
    var a = audio();
    if (!a || a.state !== 'running') return;
    if (!noise) {
      noise = a.createBuffer(1, Math.round(a.sampleRate * 0.5), a.sampleRate);
      var d = noise.getChannelData(0);
      for (var i = 0; i < d.length; i++) d[i] = Math.random() * 2 - 1;
    }
    var src = a.createBufferSource(), f = a.createBiquadFilter(), gn = a.createGain(), t0 = a.currentTime + 0.02;
    src.buffer = noise; f.type = 'bandpass'; f.frequency.value = 2400; f.Q.value = 0.8;
    gn.gain.setValueAtTime(vol, t0); gn.gain.exponentialRampToValueAtTime(0.001, t0 + dur);
    src.connect(f); f.connect(gn); gn.connect(master);
    src.start(t0); src.stop(t0 + dur + 0.02);
  }
  function quiet(t) {
    for (var i = 0; i < quietWins.length; i++) if (t >= quietWins[i][0] && t <= quietWins[i][1]) return true;
    return false;
  }

  // ---------- the voices ----------
  function onVoice(m) {
    var p = players[m.slot];
    if (!p || !m.f || !m.f.length) return;
    var at = now(), o = p.offs;
    o.push(at - m.now);  // this page's clock minus the server's, plus the trip here
    if (o.length > 50) o.shift();
    var off = Math.min.apply(null, o);  // the quickest trip: the least jitter
    if (at - m.now - off > 2) { p.offs = [at - m.now]; off = at - m.now; }  // a clock jumped (the page slept)
    for (var i = 0; i < m.f.length; i++) p.fr.push({ t: m.f[i][0] + off, m: m.f[i][1], db: m.f[i][2] });
    if (p.fr.length > 1200) p.fr.splice(0, p.fr.length - 900);
    p.lags.push(at - (m.f[0][0] + off));
    if (p.lags.length > 20) p.lags.shift();
    p.lag = clamp(Math.max.apply(null, p.lags) + 0.03, 0.05, 1.5);
    p.heardAt = at;
  }
  function loudestNear(p, t, m) {  // p's loudest frame with m's pitch (any octave) within 60 ms of t: its level
    var a = p.fr, lo = 0, hi = a.length, best = null;
    while (lo < hi) { var mid = (lo + hi) >> 1; if (a[mid].t < t - 0.06) lo = mid + 1; else hi = mid; }
    for (var i = lo; i < a.length && a[i].t <= t + 0.06; i++) {
      if (a[i].m != null && Math.abs(dev(a[i].m, m)) < 0.7 && (best == null || a[i].db > best)) best = a[i].db;
    }
    return best;
  }
  function heardElsewhere(f, p) {  // the note in p's phone is someone else's voice: another phone has it much louder
    if (f.bl != null) return f.bl;
    var others = connectedList(), bl = false;
    for (var i = 0; i < others.length && !bl; i++) {
      if (others[i] === p) continue;
      var db = loudestNear(others[i], f.t, f.m);
      bl = db != null && db >= f.db + BLEED_DB;
    }
    if (now() - f.t > 0.4) f.bl = bl;  // by then every phone's frames of that moment are here: settled
    return bl;
  }
  function quality(f, p) {
    if (f.m == null || quiet(f.t)) return 0;
    var nt = noteAt(f.t);
    if (nt == null) return 0;
    var a = Math.abs(dev(f.m, nt) * 100), lv = LEVELS[cfg.level];
    var q = a <= lv[0] ? 1 : a >= lv[1] ? 0 : 1 - (a - lv[0]) / (lv[1] - lv[0]);
    return q > 0 && heardElsewhere(f, p) ? 0 : q;
  }
  function evalGas(p, t, dt) {
    var fr = p.fr, target = 0, cents = null;
    if (fr.length && p.connected && t - p.heardAt < 0.6) {
      var end = fr[fr.length - 1].t, sum = 0, n = 0, cs = [];
      for (var i = fr.length - 1; i >= 0 && fr[i].t > end - WINDOW; i--) {
        var f = fr[i];
        n++;
        sum += quality(f, p);
        if (f.m != null && !quiet(f.t) && noteAt(f.t) != null && !heardElsewhere(f, p)) cs.push(dev(f.m, noteAt(f.t)) * 100);
      }
      target = n ? sum / n : 0;
      if (cs.length >= 4) cents = median(cs);
    }
    p.target = target; p.cents = cents;
    p.gas += (target - p.gas) * (1 - Math.exp(-dt / (target > p.gas ? 0.08 : 0.2)));
    if (p.gas < 0.01) p.gas = 0;
  }

  // ---------- cars ----------
  function placeGrid() {
    var rs = racerList(), n = rs.length;
    rs.forEach(function (p, k) {
      var s = -CAR_L * 1.3, lat = (k - (n - 1) / 2) * (width / Math.max(n, 1));
      var at = pointAt(track, s, lat);
      p.car = { x: at.x, y: at.y, h: at.h, v: 0, i: at.i, s: ((s % track.L) + track.L) % track.L, prog: s, lane: lat * 0.8,
                laps: 0, lapT: 0, best: null, done: false, time: null, place: 0, grid: { x: at.x, y: at.y, h: at.h } };
    });
  }
  function steerOf(p, t) {
    if (AUTO && p.car) {  // follow the line ahead
      var ahead = pointAt(track, p.car.s + 70, p.car.lane), want = Math.atan2(ahead.y - p.car.y, ahead.x - p.car.x);
      var d = want - p.car.h;
      while (d > Math.PI) d -= 2 * Math.PI;
      while (d < -Math.PI) d += 2 * Math.PI;
      return clamp(d * 2.2, -1, 1);
    }
    return t - p.steerAt < 1.5 && p.connected ? p.steer : 0;
  }
  // The phone's tilt → the wheel. Tilting further turns it; held still, the wheel unwinds to straight by itself; bringing
  // the phone back toward level turns nothing (a new grip): to steer on, tilt further, or level it and tilt again.
  function wheelOf(p, a, t, dt) {
    var w = p.grip || (p.grip = { ref: 0, peak: 0, moved: -1e9 }), m = Math.abs(a);
    if (a * w.ref < 0) { w.ref = 0; w.peak = 0; }               // past level: the other way, from straight
    if (m < Math.abs(w.ref)) w.ref = a;                          // back toward level: no turn
    if (m > w.peak + ST_MOVE) { w.peak = m; w.moved = t; }       // turned further
    else if (m < w.peak - ST_MOVE) w.peak = m;
    if (t - w.moved > ST_HOLD) w.ref += (a - w.ref) * Math.min(1, dt / ST_UNWIND);   // held: unwinds
    return a - w.ref;
  }
  function physics(dt, t) {
    var rs = racerList(), half = width / 2, wall = half + GRASS - CAR_W / 2;
    rs.forEach(function (p) {
      var c = p.car;
      if (!c || c.done) { if (c) c.v *= Math.exp(-3 * dt); return; }
      var nr = nearest(track, c.x, c.y, c.i), road = Math.abs(nr.lat) <= half + 5;
      // the speed the voice is worth: the closer to the note, the faster; above it (a breath, a miss) the car rolls on
      var dir = AUTO ? 1 : p.dir, want = p.gas * (road ? VMAX : VMAX_OFF), fwd = c.v * dir;
      if (dir < 0) want = Math.min(want, VREV);
      if (fwd < want) fwd = Math.min(want, fwd + ACC * dt);
      else fwd -= (fwd - want) * Math.min(1, (road ? DRAG : DRAG_OFF) * dt);
      c.v = fwd * dir;
      var grip = clamp(Math.abs(c.v) / 70, 0, 1);
      var a = steerOf(p, t), sv = STEER[cfg.steer];
      if (AUTO) c.wheel = a;   // the tests' autopilot steers as it always did
      else {
        a = wheelOf(p, a, t, dt);
        a = (a < 0 ? -1 : 1) * Math.pow(Math.abs(a), sv[0]);
        c.wheel = (c.wheel || 0) + (a - (c.wheel || 0)) * Math.min(1, dt / 0.1);   // no twitching from the sensor
      }
      c.h += c.wheel * (AUTO ? TURN : sv[1]) * grip * (c.v >= 0 ? 1 : -1) * dt;
      c.x += Math.cos(c.h) * c.v * dt;
      c.y += Math.sin(c.h) * c.v * dt;
      nr = nearest(track, c.x, c.y, nr.i);
      if (Math.abs(nr.lat) > wall) {  // the barrier: back inside, most of the speed gone
        var back = pointAt(track, nr.s, (nr.lat > 0 ? 1 : -1) * wall);
        c.x = back.x; c.y = back.y; c.v *= 0.3;
      }
      c.x = clamp(c.x, CAR_R, WW - CAR_R); c.y = clamp(c.y, CAR_R, WH - CAR_R);
      var ds = nr.s - c.s;
      if (ds > track.L / 2) ds -= track.L;
      if (ds < -track.L / 2) ds += track.L;
      c.prog += ds; c.s = nr.s; c.i = nr.i;
      var laps = Math.max(0, Math.floor(c.prog / track.L));
      if (laps > c.laps) {  // a lap done (driving back over the line and again does not count twice)
        var lt = t - raceT0 - c.lapT;
        c.best = c.best == null ? lt : Math.min(c.best, lt);
        c.lapT = t - raceT0; c.laps = laps;
        if (laps >= LAPS) {
          c.done = true; c.time = t - raceT0; c.place = ++finished;
          if (finished === 1) {
            endT = t + FINISH_WAIT;
            banner(_('🏆 {name} — победа!', { name: p.name }), 4);
            [72, 76, 79, 84].forEach(function (m, k) { tone(m, 0.18, 0.22, k * 0.12, 'square'); });
          } else banner(_('{name} — финиш, {n}-е место', { name: p.name, n: c.place }), 2.5);
        } else if (laps === LAPS - 1) banner(_('{name}: последний круг!', { name: p.name }), 2);
      }
    });
    for (var a = 0; a < rs.length; a++) {  // cars push each other apart
      for (var b = a + 1; b < rs.length; b++) {
        var A = rs[a].car, B = rs[b].car;
        if (!A || !B) continue;
        var dx = B.x - A.x, dy = B.y - A.y, d = Math.hypot(dx, dy);
        if (d > 0 && d < 2 * CAR_R) {
          var push = (2 * CAR_R - d) / 2, ux = dx / d, uy = dy / d;
          A.x -= ux * push; A.y -= uy * push; B.x += ux * push; B.y += uy * push;
          A.v *= 1 - 0.6 * dt; B.v *= 1 - 0.6 * dt;
        }
      }
    }
  }
  function standings() {  // racers in order: the finished by time, then by how far they got
    return racerList().filter(function (p) { return p.car; }).sort(function (a, b) {
      if (a.car.done !== b.car.done) return a.car.done ? -1 : 1;
      if (a.car.done) return a.car.time - b.car.time;
      return b.car.prog - a.car.prog;
    });
  }

  // ---------- phases ----------
  function fitWorld() {  // the world as wide as the field (a TV: wider than tall), so the track uses the whole screen
    var rect = $('rcField').getBoundingClientRect();
    var a = rect.width && rect.height ? rect.width / rect.height : 1600 / WH;
    var ww = Math.round(WH * clamp(a, 1.3, 2.4) / 10) * 10, changed = ww !== WW;
    WW = ww;
    return changed;
  }
  function setTrack(seed) {
    fitWorld();
    track = makeTrack(seed);
    $('rcTrackNo').textContent = _('трасса №{n}', { n: seed });
    try { history.replaceState(null, '', '/race?t=' + seed); } catch (e) { /* ignore */ }
    layout(true);
  }
  function toLobby() {
    phase = 'lobby'; finished = 0; endT = Infinity; nextChange = Infinity; nextNote = null;
    racers = connectedList().map(function (p) { return p.slot; });
    width = widthFor(racers.length);
    placeGrid(); layout(true);
    $('rcLobby').hidden = false; $('rcResults').hidden = true; $('rcCount').hidden = true;
    sendState(true);
  }
  function newTrack() {
    setTrack(1 + Math.floor(Math.random() * 99999));
    notes = [{ t: -1e9, m: pickNote(null) }];
    toLobby();
  }
  function start() {
    if (phase === 'count' || phase === 'run') return;
    var rs = connectedList();
    if (!rs.length) {
      $('rcLobby').hidden = false; $('rcResults').hidden = true;
      noPhones = true;
      return;
    }
    noPhones = false;
    audio();
    racers = rs.map(function (p) { return p.slot; });
    width = widthFor(racers.length);
    finished = 0; endT = Infinity; nextNote = null; nextChange = Infinity;
    racers.forEach(function (s) { players[s].gas = 0; players[s].grip = null; });
    placeGrid(); layout(true);
    var t = now();
    notes = [{ t: -1e9, m: notes.length ? notes[notes.length - 1].m : pickNote(null) }];
    phase = 'count'; goT = t + 3;
    $('rcLobby').hidden = true; $('rcResults').hidden = true; $('rcCount').hidden = false;
    playNote(notes[0].m);
    sendState(true);
  }
  function stop() {  // "Stop", Esc: back to the lobby, the same track
    if (phase === 'lobby') return;
    toLobby();
  }
  function restart() {  // "Again", R: the cars back on the grid and a new countdown
    if (phase !== 'lobby') toLobby();
    start();
  }
  function wheelTrouble(p, t) {  // why this phone does not steer, or ''
    if (AUTO || !p.connected) return '';
    if (!p.wheel) return _('обновите приложение');
    if (t - p.steerAt > 1.5) return _('руль не открыт');
    return '';
  }
  var barPhase = null, noPhones = false;
  function bar() {  // the top bar's buttons follow the race
    if (barPhase === phase) return;
    barPhase = phase;
    var on = phase === 'count' || phase === 'run', b = $('rcStart');
    b.textContent = on ? '■ ' + _('Стоп') : '▶ ' + (phase === 'done' ? _('Ещё раз') : _('Старт'));
    b.title = on ? _('Остановить заезд (клавиша Esc)') : _('Клавиша Enter');
    b.classList.toggle('primary', !on);
    b.classList.toggle('rc-stop', on);
    $('rcRestart').hidden = phase === 'lobby';
    $('rcNew').disabled = on;
  }
  var lastCount = null;
  function tick(t) {
    if (phase === 'count') {
      var left = goT - t, n = Math.ceil(left);
      if (left <= 0) {
        phase = 'run'; raceT0 = goT;
        nextChange = cfg.every > 0 ? goT + cfg.every : Infinity;
        $('rcCount').hidden = true; lastCount = null;
        banner(_('Поехали!'), 1.2);
        click(0.9, 0.4);
        sendState(true);
      } else if (n !== lastCount) {
        lastCount = n;
        put($('rcCount'), String(n));
        if (n < 3) click(0.7, 0.1);
      }
    }
    if (phase === 'run') {
      if (nextNote == null && nextChange < Infinity) nextNote = pickNote(notes[notes.length - 1].m);
      if (t >= nextChange) {
        notes.push({ t: nextChange, m: nextNote });
        if (notes.length > 50) notes.shift();
        playNote(nextNote);
        nextNote = null; nextChange += cfg.every;
        sendState(true);
      }
      var rs = racerList();
      if (t >= endT || (rs.length && rs.every(function (p) { return !p.car || p.car.done || (!p.connected && t - p.heardAt > 20); }))) finish();
    }
  }
  function finish() {
    phase = 'done';
    var rows = standings().map(function (p, k) {
      var c = p.car, time = c.done ? fmtT(c.time) : _('{n} из {all} кругов', { n: c.laps, all: LAPS });
      return '<tr><td>' + (c.done ? ['🥇', '🥈', '🥉'][k] || (k + 1) : '—') + '</td>' +
             '<td><span class="dot" style="background:' + esc(p.color) + '"></span>' + esc(p.name) + '</td>' +
             '<td class="t">' + time + '</td>' +
             '<td class="t">' + (c.best != null ? _('лучший круг {t}', { t: fmtT(c.best) }) : '') + '</td></tr>';
    }).join('');
    var win = standings()[0];
    put($('rcResults'), '<div class="rc-card rc-res"><h2>' +
      (win && win.car.done ? _('🏆 Победа: {name}!', { name: esc(win.name) }) : _('Гонка окончена')) + '</h2>' +
      '<table>' + rows + '</table><div class="acts">' +
      '<button class="btn primary" type="button" data-act="again">▶ ' + _('Ещё раз') + ' <span class="muted">Enter</span></button>' +
      '<button class="btn" type="button" data-act="new">🔀 ' + _('Новая трасса') + ' <span class="muted">N</span></button></div></div>');
    $('rcResults').hidden = false;
    sendState(true);
  }
  function fmtT(s) {
    var m = Math.floor(s / 60), r = s - m * 60;
    return m + ':' + (r < 10 ? '0' : '') + r.toFixed(1);
  }
  function banner(text, secs) {
    var b = $('rcBanner');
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
      send({ type: 'listen', slot: null, 'for': 'race' });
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
    else if (m.type === 'steer') {
      var p = players[m.slot];
      if (p) { p.steer = clamp(+m.a || 0, -1, 1); p.dir = m.dir === -1 ? -1 : 1; p.steerAt = now(); }
    } else if (m.type === 'race_cmd' && m.cmd === 'start') {
      if (phase === 'lobby' || phase === 'done') start();
    }
  }
  function onPhones(list) {
    var seen = {};
    list.forEach(function (x) {
      if (!x.connected) return;
      var p = players[x.slot] || (players[x.slot] = newPlayer(x.slot));
      p.name = x.name || _('Игрок {n}', { n: x.slot }); p.color = x.color || '#ffffff'; p.connected = true;
      p.wheel = x.wheel !== false;   // false: an app without the wheel (before 1.5)
      p.tone = x.tone === true;      // the app plays the note itself (1.9+)
      seen[x.slot] = true;
    });
    Object.keys(players).forEach(function (k) { if (!seen[k]) players[k].connected = false; });
    if (phase === 'lobby') {
      var slots = connectedList().map(function (p) { return p.slot; });
      if (slots.join() !== racers.join()) {
        racers = slots; width = widthFor(racers.length);
        placeGrid(); layout(true);
      }
    }
    sendState(true);
  }
  function rpmOf(p) {  // the engine's revs, for the phone's vibration: idling 1000, the top speed 6000, 0 = off
    var c = p.car, r;
    if (phase === 'run' && c && !c.done) r = Math.max(Math.abs(c.v) / VMAX, 0.45 * p.gas);   // stuck: still revving
    else if (phase === 'lobby' || phase === 'count') r = 0.8 * p.gas;                       // standing: the voice revs it
    else return 0;                                                                         // finished
    return Math.round(1000 + 5000 * clamp(r, 0, 1));
  }
  function sendState(force) {
    var t = now();
    if (!force && t - lastSent < 0.2) return;
    lastSent = t;
    var ps = {}, st = standings();
    (phase === 'lobby' ? connectedList() : racerList()).forEach(function (p) {
      var c = p.car;
      ps[p.slot] = { lap: c ? clamp(c.laps + 1, 1, LAPS) : 1, place: phase === 'lobby' ? 0 : st.indexOf(p) + 1,
                     gas: Math.round(p.gas * 100) / 100, cents: p.cents == null ? null : Math.round(p.cents),
                     done: !!(c && c.done), rpm: rpmOf(p) };
    });
    var showNext = nextNote != null && nextChange - t <= 4;
    send({ type: 'race', id: SID, phase: phase, note: curNote(), next: showNext ? nextNote : null,
           next_in: showNext ? Math.max(0, Math.round((nextChange - t) * 10) / 10) : null, laps: LAPS, players: ps,
           tone: t - toneAt < 1.5 ? [toneId, toneM] : null });   // for a moment: a phone plays a number once
  }

  // ---------- drawing ----------
  var cv = $('rcCanvas'), g = cv.getContext('2d'), bg = document.createElement('canvas');
  var view = { k: 1, s: 1, ox: 0, oy: 0, w: 0, h: 0 };
  function layout(force) {
    var rect = cv.getBoundingClientRect(), k = window.devicePixelRatio || 1;
    if (!rect.width || !track) return;
    var W = Math.round(rect.width * k), H = Math.round(rect.height * k);
    if (!force && W === cv.width && H === cv.height) return;
    cv.width = W; cv.height = H;
    var s = Math.min(rect.width / WW, rect.height / WH);
    view = { k: k, s: s, ox: (rect.width - WW * s) / 2, oy: (rect.height - WH * s) / 2, w: rect.width, h: rect.height };
    drawTrack();
  }
  function toWorld(c) { c.setTransform(view.k * view.s, 0, 0, view.k * view.s, view.k * view.ox, view.k * view.oy); }
  function loopPath(c) {
    c.beginPath();
    c.moveTo(track.x[0], track.y[0]);
    for (var i = 1; i < track.n; i++) c.lineTo(track.x[i], track.y[i]);
    c.closePath();
  }
  function stroke(c, w, col, dash) {
    c.lineWidth = w; c.strokeStyle = col; c.setLineDash(dash || []); c.stroke(); c.setLineDash([]);
  }
  function drawTrack() {
    bg.width = cv.width; bg.height = cv.height;
    var c = bg.getContext('2d'), r = rng(track.seed * 7 + 3), i;
    c.setTransform(1, 0, 0, 1, 0, 0);
    c.fillStyle = '#2c6431'; c.fillRect(0, 0, bg.width, bg.height);
    toWorld(c);
    c.save();
    c.translate(WW / 2, WH / 2); c.rotate(-0.5);
    c.fillStyle = '#307037';
    for (i = -26; i < 26; i += 2) c.fillRect(i * 70, -2000, 70, 4000);  // mown stripes
    c.restore();
    for (i = 0; i < Math.round(60 * WW / 1600); i++) {  // shrubs
      var bx = r() * WW, by = r() * WH, near = nearest(track, bx, by);
      if (Math.abs(near.lat) < width / 2 + GRASS + 40) continue;
      c.fillStyle = r() < 0.5 ? '#245a2a' : '#3b7f3f';
      c.beginPath(); c.arc(bx, by, 10 + r() * 16, 0, 2 * Math.PI); c.fill();
    }
    c.lineJoin = 'round'; c.lineCap = 'round';
    loopPath(c);
    stroke(c, width + 2 * GRASS + 16, '#f2f2f5');
    stroke(c, width + 2 * GRASS + 16, '#d64545', [24, 24]);          // the barrier
    stroke(c, width + 2 * GRASS, '#d8c38d');                          // sand
    stroke(c, width + 14, '#f2f2f5');
    stroke(c, width + 14, '#d64545', [16, 16]);                       // kerbs
    stroke(c, width, '#3b3f48');                                      // asphalt
    stroke(c, 3, 'rgba(255,255,255,0.2)', [22, 30]);
    // the start line: two rows of black and white squares across the road
    var p0 = pointAt(track, 0, 0), sq = width / 10;
    c.save(); c.translate(p0.x, p0.y); c.rotate(p0.h);
    for (var row = 0; row < 2; row++) {
      for (var col = 0; col < 10; col++) {
        c.fillStyle = (row + col) % 2 ? '#111' : '#f5f5f5';
        c.fillRect(-sq + row * sq, -width / 2 + col * sq, sq, sq);
      }
    }
    c.restore();
    // which way to drive: faint chevrons
    c.strokeStyle = 'rgba(255,255,255,0.16)'; c.lineWidth = 6;
    [0.22, 0.47, 0.72].forEach(function (f) {
      for (var k = 0; k < 3; k++) {
        var a = pointAt(track, track.L * f + k * 26, 0);
        c.save(); c.translate(a.x, a.y); c.rotate(a.h);
        c.beginPath(); c.moveTo(-8, -16); c.lineTo(8, 0); c.lineTo(-8, 16); c.stroke();
        c.restore();
      }
    });
    // the grid boxes
    c.strokeStyle = 'rgba(255,255,255,0.55)'; c.lineWidth = 2;
    racerList().forEach(function (p) {
      if (!p.car) return;
      var q = p.car.grid;
      c.save(); c.translate(q.x, q.y); c.rotate(q.h);
      c.beginPath(); c.moveTo(CAR_L / 2 + 6, -CAR_W / 2 - 5); c.lineTo(-CAR_L / 2 - 4, -CAR_W / 2 - 5);
      c.lineTo(-CAR_L / 2 - 4, CAR_W / 2 + 5); c.lineTo(CAR_L / 2 + 6, CAR_W / 2 + 5); c.stroke();
      c.restore();
    });
  }
  function rrect(c, x, y, w, h, r) {
    c.beginPath();
    if (c.roundRect) c.roundRect(x, y, w, h, r); else c.rect(x, y, w, h);
  }
  function drawCar(p, t) {
    var c = p.car, L = CAR_L, W = CAR_W;
    g.save(); g.translate(c.x, c.y); g.rotate(c.h);
    g.fillStyle = 'rgba(0,0,0,0.35)'; rrect(g, -L / 2 + 3, -W / 2 + 4, L, W, 7); g.fill();
    g.fillStyle = '#15171c';                                           // wheels
    [[-L * 0.3, -W / 2 - 2.5], [L * 0.24, -W / 2 - 2.5], [-L * 0.3, W / 2 - 1.5], [L * 0.24, W / 2 - 1.5]].forEach(function (q) {
      g.fillRect(q[0] - 5, q[1], 10, 4);
    });
    g.fillStyle = p.connected || phase === 'done' ? p.color : '#777b88';
    rrect(g, -L / 2, -W / 2, L, W, 7); g.fill();
    g.fillStyle = 'rgba(255,255,255,0.25)'; rrect(g, L * 0.12, -W / 2 + 3, L * 0.22, W - 6, 3); g.fill();  // windscreen
    // the driver: a cat's head with its ears forward
    g.fillStyle = 'rgba(18,20,26,0.8)';
    g.beginPath(); g.arc(-3, 0, W * 0.3, 0, 2 * Math.PI); g.fill();
    g.beginPath(); g.moveTo(1, -6.5); g.lineTo(9, -7.5); g.lineTo(3, -1.5); g.fill();
    g.beginPath(); g.moveTo(1, 6.5); g.lineTo(9, 7.5); g.lineTo(3, 1.5); g.fill();
    g.fillStyle = '#fff6b0';                                           // headlights
    g.beginPath(); g.arc(L / 2 - 2, -W / 2 + 4, 2.2, 0, 2 * Math.PI); g.arc(L / 2 - 2, W / 2 - 4, 2.2, 0, 2 * Math.PI); g.fill();
    if (p.dir < 0 && !AUTO) { g.fillStyle = '#ff5c5c'; g.fillRect(-L / 2 - 1, -W / 2 + 2, 3, W - 4); }  // reversing
    g.restore();
    // the name above
    g.font = '700 17px system-ui, sans-serif'; g.textAlign = 'center'; g.textBaseline = 'middle';
    var label = p.name + (p.connected ? '' : ' 📵'), tw = g.measureText(label).width + 16;
    g.fillStyle = 'rgba(18,20,26,0.75)'; rrect(g, c.x - tw / 2, c.y - 44, tw, 24, 12); g.fill();
    g.fillStyle = p.color; g.fillText(label, c.x, c.y - 32);
  }
  function spawn(p, dt) {
    var c = p.car;
    if (!c || p.gas < 0.3 || rand() > p.gas * dt * 9) return;
    var bx = c.x - Math.cos(c.h) * CAR_L * 0.6, by = c.y - Math.sin(c.h) * CAR_L * 0.6;
    particles.push({ x: bx, y: by, vx: (rand() - 0.5) * 30 - Math.cos(c.h) * 20, vy: -25 - rand() * 25,
                     life: 1, col: p.color, ch: rand() < 0.5 ? '♪' : '♫' });
  }
  function drawWorld(t, dt) {
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.clearRect(0, 0, cv.width, cv.height);
    g.drawImage(bg, 0, 0);
    toWorld(g);
    racerList().forEach(function (p) { if (phase !== 'done') spawn(p, dt); });
    g.textAlign = 'center'; g.textBaseline = 'middle'; g.font = '700 22px system-ui, sans-serif';
    particles = particles.filter(function (q) {
      q.life -= dt * 0.9; q.x += q.vx * dt; q.y += q.vy * dt;
      if (q.life <= 0) return false;
      g.globalAlpha = q.life; g.fillStyle = q.col; g.fillText(q.ch, q.x, q.y);
      return true;
    });
    g.globalAlpha = 1;
    racerList().forEach(function (p) { if (p.car) drawCar(p, t); });
  }

  // ---------- the side: the note, the voices (as on the warm-up page), the players ----------
  var pc2 = $('rcPitch'), pg = pc2.getContext('2d');
  function drawPitch(t) {
    var rect = pc2.getBoundingClientRect(), k = window.devicePixelRatio || 1;
    if (!rect.width) return;
    var W = Math.round(rect.width * k), H = Math.round(rect.height * k);
    if (pc2.width !== W || pc2.height !== H) { pc2.width = W; pc2.height = H; }
    pg.setTransform(k, 0, 0, k, 0, 0);
    var w = rect.width, h = rect.height, GUT = clamp(h / 4.2, 30, 46), nt = curNote(), lv = LEVELS[cfg.level];
    pg.clearRect(0, 0, w, h);
    if (nt == null) return;
    var rowH = h / 13, Y = function (d) { return h / 2 - d * rowH; };
    pg.font = Math.round(clamp(rowH * 0.85, 9, 13)) + 'px system-ui, sans-serif'; pg.textBaseline = 'middle'; pg.textAlign = 'left';
    for (var d = -6; d <= 6; d++) {
      var m = nt + d, p = pc(m), black = p === 1 || p === 3 || p === 6 || p === 8 || p === 10;
      if (black) { pg.fillStyle = 'rgba(255,255,255,0.03)'; pg.fillRect(GUT, Y(d) - rowH / 2, w - GUT, rowH); }
      pg.fillStyle = d === 0 ? '#ff4d8d' : '#6c7182';
      if (d === 0 || (rowH >= 16 || (!black && rowH >= 11)) || (rowH < 11 && d % 3 === 0)) pg.fillText(TWO ? RU[p] : EN[p], 6, Y(d));
    }
    var band = lv[0] / 100 * rowH;  // full gas: the note's band
    pg.fillStyle = 'rgba(255,77,141,0.22)'; pg.fillRect(GUT, Y(0) - band, w - GUT, 2 * band);
    pg.fillStyle = 'rgba(255,77,141,0.85)'; pg.fillRect(GUT, Y(0) - 1, w - GUT, 2);
    var SPAN = 6, lag = 0, rs = (phase === 'lobby' ? connectedList() : racerList());
    rs.forEach(function (q) { if (q.connected) lag = Math.max(lag, q.lag); });
    var tR = t - lag, X = function (s) { return GUT + (s - (tR - SPAN)) / SPAN * (w - GUT - 6); };
    for (var i = 1; i < notes.length; i++) {  // where the note changed
      if (notes[i].t < tR - SPAN) continue;
      pg.strokeStyle = 'rgba(245,185,66,0.6)'; pg.setLineDash([4, 4]); pg.lineWidth = 1;
      pg.beginPath(); pg.moveTo(X(notes[i].t), 0); pg.lineTo(X(notes[i].t), h); pg.stroke(); pg.setLineDash([]);
    }
    pg.save(); pg.beginPath(); pg.rect(GUT, 0, w - GUT, h); pg.clip();
    pg.lineWidth = 3; pg.lineCap = 'round';
    rs.forEach(function (q) {
      var fr = q.fr, prev = null;
      pg.strokeStyle = q.color;
      pg.beginPath();
      for (var j = 0; j < fr.length; j++) {
        var f = fr[j];
        if (f.t < tR - SPAN - 0.1 || f.t > tR) { prev = null; continue; }
        if (f.m == null || quiet(f.t) || heardElsewhere(f, q)) { prev = null; continue; }
        var y = Y(dev(f.m, noteAt(f.t)));
        if (prev && f.t - prev.t < 0.06 && Math.abs(y - prev.y) < 1.5 * rowH) pg.lineTo(X(f.t), y);
        else pg.moveTo(X(f.t), y);
        prev = { t: f.t, y: y };
      }
      pg.stroke();
    });
    pg.restore();
  }
  function centsClass(c) {
    var a = Math.abs(c), lv = LEVELS[cfg.level];
    return a <= lv[0] ? 'ok' : a <= lv[1] ? 'near' : 'off';
  }
  function centsText(c) {
    if (c == null) return '';
    var a = Math.abs(c);
    if (a >= 60) { var n = Math.round(a / 100); return (c > 0 ? '↑ ' : '↓ ') + _('{n} полутон.', { n: n || 1 }); }
    return (c >= 0 ? '+' : '−') + Math.round(a) + '¢';
  }
  var rowsKey = '';
  function sidePanel(t) {
    var nt = curNote();
    put($('rcNote'), nt == null ? '—' : noteHtml(nt));
    var nx = '&nbsp;';
    if (phase === 'run' && nextNote != null && nextChange - t <= 4) {
      nx = _('следующая: {note} через {s}', { note: esc(noteText(nextNote)), s: Math.max(1, Math.ceil(nextChange - t)) });
    } else if (phase === 'lobby' || phase === 'count') nx = _('октава любая');
    put($('rcNext'), nx);
    var st = standings(), list = phase === 'lobby' ? connectedList() : racerList();
    var keyNow = list.map(function (p) { return p.slot + p.name + p.color; }).join('|');
    var box = $('rcPlayers');
    if (keyNow !== rowsKey) {
      rowsKey = keyNow;
      box.innerHTML = list.length ? list.map(function (p) {
        return '<div class="rc-p" data-slot="' + p.slot + '"><span class="b" style="background:' + esc(p.color) + '">' + p.slot +
               '</span><span class="nm">' + esc(p.name) + '</span><span class="lp"></span>' +
               '<span class="gs"><span class="gas"><i style="background:' + esc(p.color) + '"></i></span><span class="ct"></span></span></div>';
      }).join('') : '<div class="muted">' + _('Ждём телефоны…') + '</div>';
    }
    list.forEach(function (p) {
      var row = box.querySelector('[data-slot="' + p.slot + '"]');
      if (!row) return;
      row.classList.toggle('gone', !p.connected);
      var c = p.car, lp = '';
      if (phase === 'lobby') lp = t - p.heardAt < 1 ? _('слышу') : '';
      else if (c && c.done) lp = ['🥇', '🥈', '🥉'][c.place - 1] || _('{n}-е место', { n: c.place });
      else if (c) lp = _('круг {n}/{all}', { n: clamp(c.laps + 1, 1, LAPS), all: LAPS }) + ' · ' + (st.indexOf(p) + 1);
      var wt = c && c.done ? '' : wheelTrouble(p, t);
      if (wt) lp = '<span class="warn">⚠ ' + wt + '</span>';
      if (!p.connected) lp = _('нет связи');
      put(row.querySelector('.lp'), lp);
      row.querySelector('.gas i').style.width = Math.round(p.gas * 100) + '%';
      var ct = row.querySelector('.ct');
      put(ct, p.cents == null ? '' : centsText(p.cents));
      ct.className = 'ct ' + (p.cents == null ? '' : centsClass(p.cents));
    });
    var who = $('rcWho');
    if (!$('rcLobby').hidden) {
      var cl = connectedList();
      put(who, cl.length ? cl.map(function (p) {
        var wt = wheelTrouble(p, t);
        return '<span class="rc-chip' + (t - p.heardAt < 1 && p.target > 0.2 ? ' heard' : '') + '"><i style="background:' +
               esc(p.color) + '"></i>' + esc(p.name) + (wt ? ' <small>⚠ ' + wt + '</small>' : '') + '</span>';
      }).join('') : '<span class="muted">' + _('Телефонов пока нет') + '</span>');
      var old = cl.filter(function (p) { return !p.wheel; }), shut = cl.filter(function (p) { return p.wheel && wheelTrouble(p, t); });
      var names = function (a) { return a.map(function (p) { return p.name; }).join(', '); };
      var msg = '';
      if (!cl.length) msg = noPhones ? _('Подключите хотя бы один телефон.') : '';
      else if (old.length && !AUTO) {
        msg = _('{names}: в приложении нет руля — машина не будет поворачивать. Обновите его: QR-код ниже → «Скачать» → установить поверх старого.', { names: names(old) });
      } else if (shut.length && !AUTO) {
        msg = _('{names}: откройте в приложении «Гонка — открыть руль».', { names: names(shut) });
      }
      put($('rcMsg'), esc(msg));
    }
  }

  // ---------- the loop ----------
  var lastT = now(), acc = 0, H = 1 / 120;
  function frame() {
    requestAnimationFrame(frame);
    var t = now(), dt = Math.min(0.1, t - lastT);
    lastT = t;
    quietWins = quietWins.filter(function (w) { return w[1] > t - 10; });
    Object.keys(players).forEach(function (k) { evalGas(players[k], t, dt); });
    tick(t);
    bar();
    if (phase === 'run') {
      acc += dt;
      while (acc >= H) { physics(H, t); acc -= H; }
    } else acc = 0;
    layout(false);
    if (track) drawWorld(t, dt);
    drawPitch(t);
    sidePanel(t);
    if (bannerUntil && t > bannerUntil) { $('rcBanner').hidden = true; bannerUntil = 0; }
    sendState(false);
  }

  // ---------- controls ----------
  $('rcLevel').value = cfg.level;
  $('rcLevel').onchange = function () { cfg.level = this.value; save(); };
  $('rcSteer').value = cfg.steer;
  $('rcSteer').onchange = function () { cfg.steer = this.value; save(); };
  $('rcEvery').value = String(cfg.every);
  $('rcEvery').onchange = function () { cfg.every = +this.value; save(); if (phase === 'run') { nextNote = null; nextChange = cfg.every > 0 ? now() + cfg.every : Infinity; } };
  function soundBtn() { $('rcSound').textContent = cfg.sound ? '🔊' : '🔇'; }
  soundBtn();
  $('rcSound').onclick = function () { cfg.sound = !cfg.sound; save(); soundBtn(); if (cfg.sound) audio(); this.blur(); };
  $('rcNew').onclick = function () { this.blur(); if (phase !== 'count' && phase !== 'run') newTrack(); };
  $('rcStart').onclick = function () { this.blur(); if (phase === 'count' || phase === 'run') stop(); else start(); };
  $('rcRestart').onclick = function () { this.blur(); restart(); };
  $('rcHear').onclick = function () { this.blur(); audio(); var m = curNote(); if (m != null && phase !== 'run') playNote(m); };
  $('rcFull').onclick = function () {
    this.blur();
    if (document.fullscreenElement) document.exitFullscreen(); else document.documentElement.requestFullscreen().catch(function () { /* ignore */ });
  };
  $('rcResults').onclick = function (e) {
    var b = e.target.closest('[data-act]');
    if (!b) return;
    if (b.dataset.act === 'again') start(); else newTrack();
  };
  document.addEventListener('pointerdown', function () { audio(); }, { once: true });
  document.addEventListener('keydown', function (e) {
    if (e.target.tagName === 'SELECT' || e.target.tagName === 'INPUT') return;
    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); if (phase === 'lobby' || phase === 'done') start(); }
    else if (e.code === 'KeyN') { if (phase === 'lobby' || phase === 'done') newTrack(); }  // N in any keyboard layout
    else if (e.code === 'KeyR') { if (phase !== 'lobby') restart(); }
    else if (e.key === 'Escape') stop();
  });
  window.addEventListener('resize', function () {
    // another shape of screen (the full screen, a window): before a race the same track is drawn again to fit it
    if ((phase === 'lobby' || phase === 'done') && track) {
      var was = WW;
      if (fitWorld() && Math.abs(WW - was) > was * 0.04) { WW = was; setTrack(track.seed); toLobby(); return; }
      WW = was;
    }
    layout(true);
  });

  fetch('/api/live/join').then(function (r) { return r.json(); }).then(function (j) {
    $('rcQr').src = j.qr; $('rcUrl').textContent = j.url;
  }).catch(function () { /* the QR is a convenience */ });

  // a test hook: what is going on (read-only)
  window.__race = function () {
    return { phase: phase, seed: track && track.seed, L: track && track.L, tries: track && track.tries, width: width,
             note: curNote(), racers: racerList().map(function (p) {
               var c = p.car || {};
               return { slot: p.slot, name: p.name, gas: p.gas, cents: p.cents, connected: p.connected, laps: c.laps,
                        prog: c.prog, v: c.v, done: c.done, place: c.place, time: c.time };
             }) };
  };

  var seed = +document.body.dataset.seed || 1 + Math.floor(Math.random() * 99999);
  setTrack(seed);
  notes = [{ t: -1e9, m: pickNote(null) }];
  toLobby();
  connect();
  requestAnimationFrame(frame);
})();
