/* Планеты: a game for the TV. An artillery duel between planets in the screen's corners, seen from above: each
   planet's centre is its corner, so the screen shows a quarter of its upper half — a dome. Each player's cannon
   drives over the dome (the phone's joystick) and aims at a mark: the phone turned like a steering wheel says which
   way (held level: toward the field's middle), its knob (turned
   while held, like a volume knob) how far; the finger leaving the knob fires. A shell flies up toward the viewer (it
   grows) and falls back (it shrinks): down is into the screen. This page works out the arc that brings it down on the
   mark through the planets' pull; the asteroids pull it too, and those are left for the players to reckon with. It
   lands wherever it meets a dome — anywhere on it — or falls into the void between the planets. The blast and its
   shrapnel hurt every cannon near. A shell hitting an asteroid pushes it (a small one breaks): knocked into a planet's
   sky, it falls on that planet. The last cannon standing wins the round; most rounds win the game.
   The phones (the Cat RaOke app, 3.0+): "tank" (the joystick, the phone's roll from level, the knob) and
   "fire"; this page sends them its state ("planets": the map, each cannon's line and aim; karaoke/live). */
(function () {
  'use strict';

  function $(id) { return document.getElementById(id); }
  function clamp(x, a, b) { return Math.max(a, Math.min(b, x)); }
  function now() { return performance.now() / 1000; }
  function esc(s) {
    return String(s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; });
  }
  function put(el, html) { if (el._h !== html) { el._h = html; el.innerHTML = html; } }
  function r3(x) { return Math.round(x * 1000) / 1000; }
  function seeded(s) { return function () { s = (s * 16807) % 2147483647; return (s - 1) / 2147483646; }; }
  function norm3(v) { var n = Math.hypot(v[0], v[1], v[2]) || 1; return [v[0] / n, v[1] / n, v[2] / n]; }
  function dot3(a, b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }
  function dist3(a, b) { return Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]); }
  function canvas(w, h) { var c = document.createElement('canvas'); c.width = Math.max(1, w); c.height = Math.max(1, h); return c; }
  var rand = Math.random;
  var DEG = Math.PI / 180;

  // ---------- settings (this screen) ----------
  var LS_KEY = 'karaoke.planets';
  var GRAV = { weak: 0.06, normal: 0.11, strong: 0.18 };   // how hard the planets pull the shells (see accel)
  var HINTS = { none: 0, short: 0.7, full: 9 };            // seconds of the shell's path the aiming phone shows
  var cfg = { rounds: 3, grav: 'normal', hint: 'short', sound: true };
  try {
    var saved = JSON.parse(localStorage.getItem(LS_KEY) || 'null');
    if (saved) for (var key in saved) if (key in cfg) cfg[key] = saved[key];
  } catch (e) { /* ignore */ }
  if ([3, 5, 7].indexOf(+cfg.rounds) < 0) cfg.rounds = 3;
  if (!(cfg.grav in GRAV)) cfg.grav = 'normal';
  if (!(cfg.hint in HINTS)) cfg.hint = 'short';
  function save() { try { localStorage.setItem(LS_KEY, JSON.stringify(cfg)); } catch (e) { /* ignore */ } }

  // ---------- the world ----------
  // Units: the field's height is 1; x to the right (0..A), y down (0..1), z toward the viewer. The planets' centres
  // lie in the screen's plane. Their pull and a steady pull "down" (into the screen) make the arc; tuned so that the
  // farthest planet takes about 70 % of the charge and 3 s of flight.
  var G0 = 0.30;                    // down, into the screen
  var SOFT2 = 0.45 * 0.45;          // the planets' pull: k / (r² + SOFT²), softened so that it bends, not captures
  var AIM_MIN = 0.2;                // the nearest point a shot is aimed at (the knob at nothing): never at oneself
  var AIM_EL = [30, 45, 60, 75];    // the arc's elevation (degrees): the lowest that comes down on the mark
  var ROCK_K = 0.02, ROCK_SOFT2 = 0.07 * 0.07;    // a hanging asteroid's pull: bends a shell going by, swings one that grazes it
  var EYE = 2.2;                    // the eye's height over the field: what is nearer looks bigger
  var STEP = 1 / 240;
  var HP = 100, RELOAD = 2.5, SPEED = 0.12, TANK_L = 0.05;
  var BLAST = 0.08, DMG = 40, DIRECT = 0.03, DIRECT_BONUS = 10;   // the blast: radius, damage at its centre
  var FRAGS = 12, FRAG_DMG = 5, FRAG_HIT = 0.024;                  // the shrapnel
  var ROCKS = 2, ROCK_R = 0.042, ROCK_LIFE = 30, CHUNKS = 8, CHUNK_DMG = 7;
  // a shell hitting an asteroid: a small one (under SMALL_R) breaks; a bigger one is pushed the shell's way, PUSH for
  // one the size of a launched one (its mass goes as r³: a smaller one flies off faster). Knocked so that over a dome
  // it moves toward its middle at FALL_V or more, it falls on that planet.
  var SMALL_R = 0.026, PUSH = 0.035, FALL_V = 0.05, COURSE_S = 4;
  var PASS_MAX = 3, PASS_GAP = [4, 11];    // asteroids flying by on their own: at most 3 at once, a new one every 4–11 s
  var CRATER_R = 0.045, CRATER_SLOW = 0.55; // a hit's crater: its radius; how much each hit in it slows a cannon down
  var ROUND_S = 180, RESPAWN = 3, CTRL_TTL = 0.6;
  // The phone turned like a steering wheel (its right edge down: clockwise) turns the aim STEER times as far, at most
  // STEER_MAX either way from the field's middle; how far its top leans away does nothing — hands rock it all the time.
  var STEER = 2.5, STEER_MAX = 100;
  var LIGHT = norm3([-0.45, -0.55, 0.7]);           // the sun: top left, toward the viewer
  var CORNERS = [[0, 1], [1, 0], [0, 0], [1, 1]];   // the planets in order: bottom left, top right, top left, bottom right
  var SID = Math.random().toString(36).slice(2, 10);

  // ---------- state ----------
  var phase = 'lobby';                 // lobby → count → run → break → count … → done
  var players = {};                    // by slot: every phone seen
  var fighters = [];                   // slots in the game
  var round = 0, goT = 0, roundT0 = 0, breakUntil = 0, endAt = 0, lastCount = null, bannerUntil = 0, nextPass = 0;
  var planets = [], tanks = {}, shells = [], frags = [], rocks = [], parts = [];

  function newPlayer(slot) {
    return { slot: slot, name: '', color: '#ffffff', connected: false, app: false, wins: 0, dmg: 0, hits: 0, shots: 0,
             ctrl: null, note: '', noteUntil: 0 };
  }
  function connectedList() {
    return Object.keys(players).map(function (k) { return players[k]; })
      .filter(function (p) { return p.connected; }).sort(function (a, b) { return a.slot - b.slot; });
  }
  function lobbySlots() {
    return connectedList().filter(function (p) { return p.app; }).map(function (p) { return p.slot; }).slice(0, 4);
  }
  function shownSlots() { return phase === 'lobby' ? lobbySlots() : fighters.slice(); }
  function note(p, text, secs) { p.note = text; p.noteUntil = now() + secs; }
  function standings() {
    return fighters.map(function (s) { return players[s]; }).filter(Boolean).sort(function (a, b) {
      return b.wins - a.wins || b.dmg - a.dmg || b.hits - a.hits;
    });
  }
  function colorOf(slot) { return slot === 0 ? '#a0a6b4' : players[slot] ? players[slot].color : '#ffffff'; }
  function nameOf(slot) { return slot === 0 ? _('Мишень') : players[slot] ? players[slot].name : '?'; }

  // ---------- the field ----------
  var field = $('plField'), cv = $('plCanvas'), g = cv.getContext('2d');
  var W = 0, H = 0, K = 1, A = 16 / 9, R = 0.37, sky = null, twinkles = [];
  function layout(force) {
    var r = field.getBoundingClientRect();
    if (!r.width || !r.height) return;
    var k = window.devicePixelRatio || 1;
    if (!force && r.width === W && r.height === H && k === K) return;
    var oldA = A;
    W = r.width; H = r.height; K = k;
    cv.width = Math.round(W * K); cv.height = Math.round(H * K);
    A = W / H;
    R = Math.min(0.37, 0.21 * A);
    sprites = {};
    drawSky();
    if (Math.abs(oldA - A) > 1e-6 || !planets.length) rebuild(phase === 'lobby' ? lobbySlots() : fighters, false);
    else planets.forEach(function (pl) { pl.sprite = spriteOf(pl); pl.scorch = null; });
    var panel = $('plPlayers');
    panel.style.left = ((R + 0.02) * H) + 'px';
    panel.style.right = ((R + 0.02) * H) + 'px';
    sendState(true);
  }

  // the planets for these players (a lone one gets a practice target on the second), each cannon on its own
  function rebuild(slots, fresh) {
    var n = Math.max(2, slots.length), keep = fresh ? {} : tanks;
    planets = [];
    for (var i = 0; i < n; i++) {
      var c = CORNERS[i];
      var pl = { i: i, cx: c[0] * A, cy: c[1], sx: c[0] ? -1 : 1, sy: c[1] ? -1 : 1, slot: slots[i] || 0, look: i, scorch: null,
                 craters: [] };
      pl.sprite = spriteOf(pl);
      planets.push(pl);
    }
    tanks = {};
    slots.forEach(function (s, i) {
      var t = keep[s];
      if (t && t.pi === i) { place(t, t.x, t.y); tanks[s] = t; } else tanks[s] = newTank(s, i);
    });
    if (slots.length === 1) tanks[0] = keep[0] && keep[0].pi === 1 ? keep[0] : newTank(0, 1);
  }

  // ---------- the space behind ----------
  function drawSky() {
    sky = canvas(cv.width, cv.height);
    var c = sky.getContext('2d'), w = sky.width, h = sky.height, r = seeded(11), i;
    var bg = c.createRadialGradient(w * 0.5, h * 0.45, 0, w * 0.5, h * 0.5, Math.hypot(w, h) * 0.62);
    bg.addColorStop(0, '#0e1840'); bg.addColorStop(0.5, '#070c26'); bg.addColorStop(1, '#020309');
    c.fillStyle = bg; c.fillRect(0, 0, w, h);
    [['58,42,130', 0.36, 0.3, 0.5], ['30,80,140', 0.7, 0.62, 0.45], ['110,40,110', 0.55, 0.2, 0.3]].forEach(function (n) {
      var x = w * n[1], y = h * n[2], rr = h * n[3], gr = c.createRadialGradient(x, y, 0, x, y, rr);
      gr.addColorStop(0, 'rgba(' + n[0] + ',.22)'); gr.addColorStop(1, 'rgba(' + n[0] + ',0)');
      c.fillStyle = gr; c.fillRect(0, 0, w, h);
    });
    var cols = ['255,255,255', '255,255,255', '255,255,255', '190,210,255', '255,236,200'];
    for (i = 0; i < 190; i++) {      // a light scatter of stars
      var sx = r() * w, sy = r() * h, sz = (0.4 + Math.pow(r(), 3) * 1.4) * K;
      c.fillStyle = 'rgba(' + cols[i % cols.length] + ',' + (0.3 + r() * 0.7).toFixed(2) + ')';
      c.beginPath(); c.arc(sx, sy, sz, 0, 7); c.fill();
    }
    for (i = 0; i < 6; i++) {        // a few bright ones with rays
      var bx = r() * w, by = r() * h, bs = (1.5 + r() * 1.5) * K, gl = c.createRadialGradient(bx, by, 0, bx, by, bs * 5);
      gl.addColorStop(0, 'rgba(255,255,255,.9)'); gl.addColorStop(1, 'rgba(200,220,255,0)');
      c.fillStyle = gl; c.beginPath(); c.arc(bx, by, bs * 5, 0, 7); c.fill();
      c.strokeStyle = 'rgba(220,230,255,.5)'; c.lineWidth = Math.max(1, K * 0.6);
      c.beginPath(); c.moveTo(bx - bs * 7, by); c.lineTo(bx + bs * 7, by); c.moveTo(bx, by - bs * 7); c.lineTo(bx, by + bs * 7); c.stroke();
    }
    twinkles = [];
    for (i = 0; i < 26; i++) twinkles.push({ x: r() * W, y: r() * H, s: 0.8 + r() * 1.2, f: 0.6 + r() * 1.8, ph: r() * 7 });
  }

  // ---------- the planets: a lit sphere, its surface from noise, seen from above ----------
  function hash3(x, y, z, s) {
    var h = Math.imul(x, 374761393) ^ Math.imul(y, 668265263) ^ Math.imul(z, 1440662683) ^ Math.imul(s, 1274126177);
    h = Math.imul(h ^ (h >>> 13), 1274126177);
    return ((h ^ (h >>> 16)) >>> 0) / 4294967296;
  }
  function vnoise(x, y, z, s) {
    var xi = Math.floor(x), yi = Math.floor(y), zi = Math.floor(z), xf = x - xi, yf = y - yi, zf = z - zi;
    var u = xf * xf * (3 - 2 * xf), v = yf * yf * (3 - 2 * yf), w = zf * zf * (3 - 2 * zf);
    function l(a, b, t) { return a + (b - a) * t; }
    return l(l(l(hash3(xi, yi, zi, s), hash3(xi + 1, yi, zi, s), u), l(hash3(xi, yi + 1, zi, s), hash3(xi + 1, yi + 1, zi, s), u), v),
             l(l(hash3(xi, yi, zi + 1, s), hash3(xi + 1, yi, zi + 1, s), u), l(hash3(xi, yi + 1, zi + 1, s), hash3(xi + 1, yi + 1, zi + 1, s), u), v), w);
  }
  function fbm(x, y, z, s) {
    return (vnoise(x, y, z, s) * 0.5 + vnoise(x * 2.03, y * 2.03, z * 2.03, s + 1) * 0.28 +
            vnoise(x * 4.1, y * 4.1, z * 4.1, s + 2) * 0.15 + vnoise(x * 8.3, y * 8.3, z * 8.3, s + 3) * 0.07);
  }
  function ramp(stops, h) {
    h = clamp(h, 0, 1);
    for (var i = 1; i < stops.length; i++) {
      if (h <= stops[i][0]) {
        var a = stops[i - 1], b = stops[i], t = (h - a[0]) / (b[0] - a[0] || 1);
        return [a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t, a[3] + (b[3] - a[3]) * t];
      }
    }
    var e = stops[stops.length - 1];
    return [e[1], e[2], e[3]];
  }
  var LOOKS = [
    { ramp: [[0, 70, 26, 16], [0.38, 132, 50, 26], [0.55, 178, 86, 44], [0.72, 214, 138, 80], [1, 240, 198, 142]], craters: 16, atm: [255, 150, 100] },   // a rust desert
    { ocean: true, atm: [120, 190, 255] },                                                                                                             // an ocean world
    { ramp: [[0, 80, 100, 160], [0.4, 136, 166, 220], [0.68, 198, 216, 246], [1, 242, 247, 255]], craters: 10, cracks: true, atm: [190, 220, 255] },   // ice
    { bands: true, ramp: [[0, 122, 72, 32], [0.22, 198, 134, 62], [0.45, 234, 196, 124], [0.7, 246, 226, 178], [0.85, 196, 140, 80], [1, 150, 90, 40]], atm: [255, 214, 150] },   // a gas giant, from its pole
  ];
  var OCEAN = [[0, 12, 36, 86], [1, 40, 112, 172]], LAND = [[0, 54, 112, 56], [0.45, 112, 142, 62], [0.8, 172, 152, 104], [1, 214, 204, 180]];
  var sprites = {};
  function spriteOf(pl) {           // made once a size: the lighting depends on the corner, so one per planet
    var key = pl.look + ':' + pl.sx + ':' + pl.sy + ':' + Math.round(R * H * K);
    return sprites[key] || (sprites[key] = renderPlanet(pl));
  }
  function renderPlanet(pl) {
    var rp = R * H * K, size = Math.ceil(rp) + 2, cnv = canvas(size, size), c = cnv.getContext('2d');
    var img = c.createImageData(size, size), d = img.data, L = LOOKS[pl.look % LOOKS.length], seed = 17 + pl.look * 31;
    var lx = LIGHT[0] * pl.sx, ly = LIGHT[1] * pl.sy, lz = LIGHT[2];   // the light in the sprite's own (flipped) frame
    for (var v = 0; v < size; v++) {
      for (var u = 0; u < size; u++) {
        var x = (u + 0.5) / rp, y = (v + 0.5) / rp, q = x * x + y * y;
        if (q >= 1) continue;
        var nz = Math.sqrt(1 - q), col, spec = 0, h;
        if (L.bands) {               // the pole is the corner: the bands are rings around it
          var lat = Math.acos(nz);
          h = 0.5 + 0.5 * Math.sin(lat * 15 + fbm(x * 3, y * 3, nz * 3, seed) * 5);
          col = ramp(L.ramp, h * 0.85 + fbm(x * 9, y * 9, nz * 9, seed + 5) * 0.15);
        } else if (L.ocean) {
          h = fbm(x * 2.6, y * 2.6, nz * 2.6, seed);
          if (h < 0.5) { col = ramp(OCEAN, h / 0.5); spec = 1; } else col = ramp(LAND, (h - 0.5) / 0.3);
          if (nz > 0.95 - fbm(x * 6, y * 6, nz * 6, seed + 9) * 0.06) col = [236, 242, 250];   // the polar cap
          var cl = fbm(x * 4 + 7, y * 4, nz * 4, seed + 4);
          if (cl > 0.56) { var ca = Math.min(0.85, (cl - 0.56) * 4); col = [col[0] + (250 - col[0]) * ca, col[1] + (252 - col[1]) * ca, col[2] + (255 - col[2]) * ca]; spec = 0; }
        } else {
          h = fbm(x * 3, y * 3, nz * 3, seed);
          col = ramp(L.ramp, h);
          if (L.cracks && Math.abs(fbm(x * 5 + 3, y * 5, nz * 5, seed + 7) - 0.5) < 0.012) col = [col[0] * 0.6, col[1] * 0.7, col[2] * 0.85];
        }
        var lam = Math.max(0, x * lx + y * ly + nz * lz), sh = 0.14 + 0.86 * lam;
        var rim = Math.pow(1 - nz, 3) * 0.55 * (0.35 + 0.65 * lam), a = L.atm;
        var rr = col[0] * sh + (a[0] - col[0] * sh) * rim, gg = col[1] * sh + (a[1] - col[1] * sh) * rim, bb = col[2] * sh + (a[2] - col[2] * sh) * rim;
        if (spec) {
          var rz = 2 * lam * nz - lz;
          if (rz > 0) { var sp = Math.pow(rz, 28) * 170; rr += sp; gg += sp; bb += sp; }
        }
        var o = (v * size + u) * 4;
        d[o] = rr; d[o + 1] = gg; d[o + 2] = bb;
        d[o + 3] = 255 * clamp((1 - Math.sqrt(q)) * rp, 0, 1);
      }
    }
    c.putImageData(img, 0, 0);
    if (L.craters) {                 // craters: flattened toward the rim, lit from the sun's side
      var r = seeded(seed * 7 + 3);
      c.save(); c.beginPath(); c.arc(0, 0, rp, 0, 7); c.clip();
      for (var i = 0; i < L.craters; i++) {
        var cu = r() * rp, cv2 = r() * rp, cq = (cu * cu + cv2 * cv2) / (rp * rp);
        if (cq > 0.8) continue;
        var cz = Math.sqrt(1 - cq), cr = rp * (0.03 + Math.pow(r(), 2) * 0.09), ang = Math.atan2(cv2, cu);
        c.save(); c.translate(cu, cv2); c.rotate(ang); c.scale(cz, 1);
        var off = cr * 0.25, la = Math.atan2(ly, lx) - ang;
        c.fillStyle = 'rgba(30,10,0,.28)'; c.beginPath(); c.arc(0, 0, cr, 0, 7); c.fill();
        c.fillStyle = 'rgba(0,0,0,.22)'; c.beginPath(); c.arc(Math.cos(la) * off, Math.sin(la) * off, cr * 0.8, 0, 7); c.fill();
        c.strokeStyle = 'rgba(255,240,220,.22)'; c.lineWidth = cr * 0.18;
        c.beginPath(); c.arc(0, 0, cr, la + Math.PI - 1.2, la + Math.PI + 1.2); c.stroke();
        c.restore();
      }
      c.restore();
    }
    return cnv;
  }
  // ---------- the craters: where shells and asteroids came down; the more hits in one, the deeper and the slower ----------
  function addCrater(pl, p, big, size) {
    var cs = pl.craters, best = null, bd = 1e9;
    for (var i = 0; i < cs.length; i++) {
      var d = Math.hypot(p[0] - cs[i].x, p[1] - cs[i].y);
      if (d < cs[i].r * 0.6 && d < bd) { best = cs[i]; bd = d; }
    }
    if (best) { best.n++; best.r = Math.min(best.r * 1.08, CRATER_R * 1.6); }   // fell in one: deeper, a little wider
    else cs.push({ x: p[0], y: p[1], r: CRATER_R * (big ? 1.25 : 1) * (1 + 0.4 * (size || 0)) * (0.9 + rand() * 0.2), n: 1,
                   seed: 1 + Math.floor(rand() * 1e9) });
    pl.scorch = null;                // drawn again with it
  }
  function slowness(t) {             // a cannon's speed here: 1 on clean ground, less in craters — the more hits, the less
    var cs = planets[t.pi].craters, f = 0;
    for (var i = 0; i < cs.length; i++) {
      var d = Math.hypot(t.x - cs[i].x, t.y - cs[i].y) / cs[i].r;
      if (d < 1) f += cs[i].n * (1 - d * d);
    }
    return 1 / (1 + CRATER_SLOW * f);
  }
  function paintCraters(pl) {        // the planet's craters on a layer of their own (flattened where the dome slopes away)
    var rp = R * H * K, cnv = canvas(pl.sprite.width, pl.sprite.width), c = cnv.getContext('2d');
    c.beginPath(); c.arc(0, 0, rp, 0, 7); c.clip();
    pl.craters.forEach(function (cr) {
      var u = (cr.x - pl.cx) * pl.sx * H * K, v = (cr.y - pl.cy) * pl.sy * H * K, z = Math.max(0, dome(pl, cr.x, cr.y));
      var nz = clamp(z / R, 0.2, 1), r = cr.r * H * K, deep = Math.min(1, 0.25 + 0.25 * cr.n), rnd = seeded(cr.seed), i;
      c.save(); c.translate(u, v); c.rotate(Math.atan2(v, u)); c.scale(nz, 1);
      var soot = c.createRadialGradient(0, 0, r * 0.6, 0, 0, r * 1.9);            // the soot thrown around
      soot.addColorStop(0, 'rgba(14,8,4,' + (0.45 + 0.3 * deep).toFixed(2) + ')'); soot.addColorStop(1, 'rgba(14,8,4,0)');
      c.fillStyle = soot; c.beginPath(); c.arc(0, 0, r * 1.9, 0, 7); c.fill();
      c.lineCap = 'round';                                                          // the earth thrown out: short fading rays
      for (i = 0; i < 11; i++) {
        var a = i / 11 * Math.PI * 2 + rnd() * 0.45, l = r * (1.25 + rnd() * 0.5 + 0.1 * Math.min(cr.n, 4));
        var x0 = Math.cos(a) * r * 0.95, y0 = Math.sin(a) * r * 0.95, x1 = Math.cos(a) * l, y1 = Math.sin(a) * l;
        var ray = c.createLinearGradient(x0, y0, x1, y1);
        ray.addColorStop(0, 'rgba(12,7,3,' + (0.3 + 0.25 * deep).toFixed(2) + ')'); ray.addColorStop(1, 'rgba(12,7,3,0)');
        c.strokeStyle = ray; c.lineWidth = Math.max(1, r * (0.06 + rnd() * 0.06));
        c.beginPath(); c.moveTo(x0, y0); c.lineTo(x1, y1); c.stroke();
      }
      var rim = c.createRadialGradient(0, 0, r * 0.78, 0, 0, r * 1.15);            // the raised rim: a soft light band
      rim.addColorStop(0, 'rgba(255,225,190,0)'); rim.addColorStop(0.4, 'rgba(255,225,190,.26)'); rim.addColorStop(1, 'rgba(255,225,190,0)');
      c.fillStyle = rim; c.beginPath(); c.arc(0, 0, r * 1.15, 0, 7); c.fill();
      var core = Math.min(0.75, 0.25 + 0.13 * cr.n);                                // the pit: the more hits, the wider its dark bottom
      var pit = c.createRadialGradient(r * 0.12, 0, 0, 0, 0, r * 0.86);
      pit.addColorStop(0, 'rgba(3,2,1,' + (0.75 + 0.25 * deep).toFixed(2) + ')');
      pit.addColorStop(core, 'rgba(8,4,2,' + (0.65 + 0.3 * deep).toFixed(2) + ')');
      pit.addColorStop(1, 'rgba(40,22,10,.45)');
      c.fillStyle = pit; c.beginPath(); c.arc(0, 0, r * 0.86, 0, 7); c.fill();
      c.restore();
    });
    return cnv;
  }

  function dome(pl, x, y) { var dx = x - pl.cx, dy = y - pl.cy, q = R * R - dx * dx - dy * dy; return q > 0 ? Math.sqrt(q) : -1; }
  function under(x, y) {            // the planet below this point and its surface's height there
    for (var i = 0; i < planets.length; i++) { var z = dome(planets[i], x, y); if (z >= 0) return { pl: planets[i], z: z }; }
    return null;
  }
  function persp(z) { return EYE / (EYE - clamp(z, -1.5, EYE - 0.6)); }

  // ---------- the cannons ----------
  function newTank(slot, pi) {
    var pl = planets[pi], d = 0.55 * R, a = 45 * DEG;
    var t = { slot: slot, pi: pi, x: 0, y: 0, z: 0, nz: 1, heading: 0, az: 0, el: 45 * DEG, dir: 0, sol: null,
              aiming: false, charge: null, hp: HP, alive: true, reloadAt: 0, rocks: ROCKS, deadAt: 0, hitAt: -9, tread: 0,
              dummy: slot === 0, wander: null };
    place(t, pl.cx + pl.sx * d * Math.cos(a), pl.cy + pl.sy * d * Math.sin(a));
    t.dir = t.az = t.heading = Math.atan2(0.5 - pl.cy, A / 2 - pl.cx);      // toward the middle of the field (midWay)
    return t;
  }
  function place(t, x, y) {         // on its own dome, away from its rim and the screen's edges
    var pl = planets[t.pi];
    for (var k = 0; k < 2; k++) {
      var dx = x - pl.cx, dy = y - pl.cy, d = Math.hypot(dx, dy) || 1e-6, dd = clamp(d, 0.12 * R, 0.9 * R);
      x = clamp(pl.cx + dx / d * dd, 0.03, A - 0.03);
      y = clamp(pl.cy + dy / d * dd, 0.03, 0.97);
    }
    t.x = x; t.y = y; t.z = Math.max(0, dome(pl, x, y)); t.nz = t.z / R;
  }
  function normalAt(t) { var pl = planets[t.pi]; return [(t.x - pl.cx) / R, (t.y - pl.cy) / R, t.z / R]; }
  function centre(t) { var n = normalAt(t); return [t.x + n[0] * 0.012, t.y + n[1] * 0.012, t.z + n[2] * 0.012]; }
  function dirOf(az, el) { return [Math.cos(el) * Math.cos(az), Math.cos(el) * Math.sin(az), Math.sin(el)]; }
  // ---------- the aim: a mark the shot comes down on ----------
  // The phone's roll says which way (like a steering wheel), the knob how far; the page works out the launch that
  // brings the shot down on the mark through the planets' pull. The asteroids are left out: they pull it off the mark.
  function reach() { return Math.hypot(A, 1); }                   // the knob turned up fully: corner to corner
  function midWay(t) { var pl = planets[t.pi]; return Math.atan2(0.5 - pl.cy, A / 2 - pl.cx); }  // held level: this way
  function aimDir(t, tilt) {        // tilt: [the roll from level (degrees, the right edge down), unused]
    return tilt ? midWay(t) + clamp(STEER * tilt[0], -STEER_MAX, STEER_MAX) * DEG : t.dir;
  }
  function aimPoint(t, dir, power) {  // the mark: on a dome — its surface; on an asteroid or its way ahead — its height
    var d = AIM_MIN + clamp(power || 0, 0, 1) * (reach() - AIM_MIN), x = t.x + Math.cos(dir) * d, y = t.y + Math.sin(dir) * d;
    var u = under(x, y), z = u ? u.z : 0;
    for (var i = 0; i < rocks.length; i++) {
      var rk = rocks[i];
      if (rk.state !== 'pass' && rk.state !== 'park') continue;
      var vx = rk.v[0], vy = rk.v[1], ex = x - rk.p[0], ey = y - rk.p[1], vv = vx * vx + vy * vy;
      var k = vv > 1e-9 ? clamp((ex * vx + ey * vy) / vv, 0, 4) : 0;    // the nearest it comes to the mark in the next 4 s
      if (Math.hypot(ex - vx * k, ey - vy * k) < rk.r + 0.02) z = Math.max(z, rk.p[2] + rk.v[2] * k);
    }
    return [x, y, z];
  }
  function muzzle(t, d) { var n = normalAt(t); return [t.x + n[0] * 0.02 + d[0] * 0.025, t.y + n[1] * 0.02 + d[1] * 0.025, t.z + n[2] * 0.02 + d[2] * 0.025]; }
  function fall(p, v, z, rock) {    // a flight through the planets' pull alone: where a shell comes down to the height z
    var b = { p: p.slice(), v: v.slice(), age: 0 }, h = 1 / 120;    // (or meets a dome first); where an asteroid stops
    while (b.age < 8) {
      move(b, h, 0, true);
      if (rock ? b.v[2] <= 0 : b.v[2] < 0 && b.p[2] <= z) break;
      if (hitPlanet(b.p) || lost(b.p)) break;
    }
    return b.p;
  }
  function solve(t, T, rock) {      // the launch { az, el, v } that brings a shot down on T (an asteroid: stops over T)
    var n = normalAt(t), best = null;
    for (var e = 0; e < AIM_EL.length; e++) {
      var el = AIM_EL[e] * DEG, az = Math.atan2(T[1] - t.y, T[0] - t.x), D = Math.hypot(T[0] - t.x, T[1] - t.y), v;
      var c = Math.cos(el), s = Math.sin(el);
      if (rock) v = Math.sqrt(2 * G0 * D / (2 * s * c));            // the first guess: the steady pull alone
      else {
        var q = D * s / c - (T[2] - t.z);
        if (q < 0.02) continue;                                     // too low an arc to get there
        v = Math.sqrt(G0 * D * D / (2 * c * c * q));
      }
      for (var k = 0; k < 12; k++) {
        var d = dirOf(az, el);
        if (dot3(d, n) < 0.08) break;                               // into its own ground: a steeper arc
        var p0 = muzzle(t, d), L = fall(p0, [d[0] * v, d[1] * v, d[2] * v], T[2], rock);
        var miss = Math.hypot(L[0] - T[0], L[1] - T[1]) + (rock ? 0 : Math.max(0, T[2] - L[2] - 0.01));   // short of its height: a miss
        if (!best || miss < best.miss) best = { az: az, el: el, v: v, miss: miss };
        if (miss < 0.003) return best;
        var dl = Math.hypot(L[0] - p0[0], L[1] - p0[1]), dt = Math.hypot(T[0] - p0[0], T[1] - p0[1]);
        if (dl < 1e-3) { v *= 1.4; continue; }
        var da = Math.atan2(T[1] - p0[1], T[0] - p0[0]) - Math.atan2(L[1] - p0[1], L[0] - p0[0]);
        az += Math.atan2(Math.sin(da), Math.cos(da));
        v *= clamp(Math.sqrt(dt / dl), 0.6, 1.6);
      }
    }
    return best;
  }
  function aimAt(t, tm) {           // the barrel follows the mark (worked out again a few times a second, as it moves)
    var T = aimPoint(t, t.dir, t.charge), rock = !!t.rockNext;
    if (t.sol && t.sol.rock === rock && (tm - t.sol.at < 0.05 || dist3(T, t.sol.T) < 0.002)) return;
    var s = solve(t, T, rock);
    if (!s) return;
    s.T = T; s.at = tm; s.rock = rock; t.sol = s; t.az = s.az; t.el = s.el;
  }
  function control(t) {             // the phone's last word, while fresh
    var p = players[t.slot];
    return p && p.ctrl && now() - p.ctrl.at < CTRL_TTL ? p.ctrl : null;
  }
  function drive(t, dt, tm) {
    var j = null, c = control(t);
    t.aiming = false; t.charge = null;
    if (!t.alive) return;
    if (t.dummy) {                  // the practice target rolls about now and then
      if (!t.wander || tm > t.wander.until) {
        var pl = planets[t.pi], d = R * (0.2 + rand() * 0.65), a = (10 + rand() * 70) * DEG;
        t.wander = { x: pl.cx + pl.sx * d * Math.cos(a), y: pl.cy + pl.sy * d * Math.sin(a), until: tm + 3 + rand() * 4 };
      }
      var wx = t.wander.x - t.x, wy = t.wander.y - t.y, wd = Math.hypot(wx, wy);
      if (wd > 0.01) j = [wx / wd * 0.6, -wy / wd * 0.6];
    } else if (c) {
      if (c.tilt) {                 // aiming — and driving at the same time
        t.dir = aimDir(t, c.tilt); t.aiming = true; t.charge = c.charge; t.rockNext = c.rock;
      }
      j = c.j;
    }
    if (t.aiming) aimAt(t, tm);
    if (!j || Math.hypot(j[0], j[1]) < 0.08) return;
    var sp = SPEED * slowness(t), vx = j[0] * sp, vy = -j[1] * sp, ox = t.x, oy = t.y;
    place(t, t.x + vx * dt, t.y + vy * dt);
    var moved = Math.hypot(t.x - ox, t.y - oy);
    if (moved > 1e-5) {
      var want = Math.atan2(t.y - oy, t.x - ox), dh = Math.atan2(Math.sin(want - t.heading), Math.cos(want - t.heading));
      t.heading += clamp(dh, -6 * dt, 6 * dt);
      t.tread += moved;
    }
  }

  // ---------- the flight: shells, shrapnel, asteroids ----------
  var acc = [0, 0, 0];
  function accel(p, skip, ahead, bare) {   // bare: the planets' pull alone (the aim's reckoning)
    var ax = 0, ay = 0, az = -G0, k = GRAV[cfg.grav], i, dx, dy, dz, r2, r, f;
    for (i = 0; i < planets.length; i++) {
      dx = planets[i].cx - p[0]; dy = planets[i].cy - p[1]; dz = -p[2];
      r2 = dx * dx + dy * dy + dz * dz; r = Math.sqrt(r2) || 1e-6; f = k / (r2 + SOFT2) / r;
      ax += dx * f; ay += dy * f; az += dz * f;
    }
    for (i = 0; !bare && i < rocks.length; i++) {
      var rk = rocks[i];
      if (rk.state === 'fly' || rk === skip) continue;
      var q = at(rk, ahead);
      dx = q[0] - p[0]; dy = q[1] - p[1]; dz = q[2] - p[2];
      r2 = dx * dx + dy * dy + dz * dz; r = Math.sqrt(r2) || 1e-6; f = (rk.k || ROCK_K) / (r2 + ROCK_SOFT2) / r;
      ax += dx * f; ay += dy * f; az += dz * f;
    }
    acc[0] = ax; acc[1] = ay; acc[2] = az;
  }
  var atp = [0, 0, 0];
  function at(rk, ahead) {           // where an asteroid is (a passing one: will be, so many seconds ahead)
    if ((rk.state !== 'pass' && rk.state !== 'park') || !ahead) return rk.p;   // (a parked one pushed: drifting)
    atp[0] = rk.p[0] + rk.v[0] * ahead; atp[1] = rk.p[1] + rk.v[1] * ahead; atp[2] = rk.p[2] + rk.v[2] * ahead;
    return atp;
  }
  function move(b, h, ahead, bare) {
    accel(b.p, b.rock, ahead, bare);
    b.v[0] += acc[0] * h; b.v[1] += acc[1] * h; b.v[2] += acc[2] * h;
    b.p[0] += b.v[0] * h; b.p[1] += b.v[1] * h; b.p[2] += b.v[2] * h;
    b.age += h;
  }
  function hitPlanet(p) {
    for (var i = 0; i < planets.length; i++) {
      var pl = planets[i], dx = p[0] - pl.cx, dy = p[1] - pl.cy;
      if (dx * dx + dy * dy + p[2] * p[2] < R * R) return pl;
    }
    return null;
  }
  function onSurface(pl, p) {       // the point of the planet's surface right under p (along its radius)
    var dx = p[0] - pl.cx, dy = p[1] - pl.cy, d = Math.hypot(dx, dy, p[2]) || 1e-6;
    return [pl.cx + dx / d * R, pl.cy + dy / d * R, p[2] / d * R];
  }
  // an asteroid hit — anyone's (the shooter's own too), hanging, rising, passing by or falling. A shell (flat) hits one
  // wherever it crosses it on the screen, above the field: seen from above, what goes through an asteroid hits it.
  function hitRock(p, pad, ahead, flat) {
    for (var i = 0; i < rocks.length; i++) {
      var rk = rocks[i], q = at(rk, ahead);
      if (flat ? p[2] > 0 && Math.hypot(p[0] - q[0], p[1] - q[1]) < rk.r + pad : dist3(p, q) < rk.r + pad) return rk;
    }
    return null;
  }
  function hitTank(p, pad, skip) {
    for (var k in tanks) {
      var t = tanks[k];
      if (t.alive && !(skip && skip[t.slot]) && dist3(p, centre(t)) < pad) return t;
    }
    return null;
  }
  function own(b) { if (b.age < 0.25) { var o = {}; o[b.owner] = 1; return o; } return null; }   // just out of its barrel
  function lost(p) { return p[2] < -0.9 || p[0] < -0.6 || p[0] > A + 0.6 || p[1] < -0.6 || p[1] > 1.6; }

  function launch(t, what, sol) {
    var d = dirOf(sol.az, sol.el), v = sol.v, p = muzzle(t, d);
    var b = { p: p, v: [d[0] * v, d[1] * v, d[2] * v], owner: t.slot, age: 0, trail: [] };
    if (what === 'rock') {
      b.state = 'fly'; b.r = ROCK_R; b.k = ROCK_K; b.spin = rand() * 7; b.spinV = (rand() - 0.5) * 1.6; b.parkAt = 0;
      b.shape = []; for (var i = 0; i < 10; i++) b.shape.push(0.78 + rand() * 0.3);
      b.rock = b;
      rocks.push(b);
      sfxRock();
    } else {
      shells.push(b);
      sfxFire();
    }
    // the muzzle's flash and smoke
    parts.push({ kind: 'flash', x: p[0], y: p[1], z: p[2], t0: now(), life: 0.18, r: 0.03 });
    for (var k = 0; k < 4; k++) parts.push({ kind: 'smoke', x: p[0], y: p[1], z: p[2], vx: d[0] * 0.05 + (rand() - 0.5) * 0.03, vy: d[1] * 0.05 + (rand() - 0.5) * 0.03, vz: 0.03, t0: now(), life: 0.9, r: 0.012 });
  }

  function predict(t, secs) {        // where a shot fired now would fly, asteroids and all: the aiming phone's hint
    if (secs <= 0 || !t.sol) return [];   // (a shell: till it strikes or falls into the void; an asteroid: till it stops)
    var d = dirOf(t.sol.az, t.sol.el), v = t.sol.v;
    var b = { p: muzzle(t, d), v: [d[0] * v, d[1] * v, d[2] * v], age: 0 };
    var out = [[r3(b.p[0]), r3(b.p[1])]], every = secs > 3 ? 0.08 : 0.04, next = every, h = 1 / 120;
    while (b.age < secs && out.length < 160) {
      move(b, h, b.age);
      if (hitPlanet(b.p) || hitRock(b.p, 0.008, b.age, true) || lost(b.p) || (t.sol.rock ? b.v[2] <= 0 : b.v[2] < 0 && b.p[2] <= 0)) {
        out.push([r3(b.p[0]), r3(b.p[1])]); break;
      }
      if (b.age >= next) { out.push([r3(b.p[0]), r3(b.p[1])]); next += every; }
    }
    return out;
  }

  function physics(dt) {
    var n = Math.max(1, Math.ceil(dt / STEP)), h = dt / n, i, b, pl, rk, tk;
    for (var s = 0; s < n; s++) {
      for (i = 0; i < shells.length; i++) {
        b = shells[i];
        if (b.dead) continue;
        move(b, h);
        if ((pl = hitPlanet(b.p))) { explode(onSurface(pl, b.p), b.owner, { pl: pl }); b.dead = true; continue; }
        if ((rk = hitRock(b.p, 0.008, 0, true))) { explode([b.p[0], b.p[1], rk.p[2]], b.owner, { air: true }); knock(rk, b); b.dead = true; continue; }
        if ((tk = hitTank(b.p, DIRECT, own(b)))) { explode(b.p.slice(), b.owner, { direct: tk, pl: planets[tk.pi] }); b.dead = true; continue; }
        if (lost(b.p) || b.age > 14) b.dead = true;
      }
      for (i = 0; i < frags.length; i++) {
        b = frags[i];
        if (b.dead) continue;
        move(b, h);
        if ((tk = hitTank(b.p, FRAG_HIT, b.skip))) {
          hurt(tk, b.dmg, b.owner); b.dead = true; sfxTink();
          spark(b.p, 4); continue;
        }
        if ((pl = hitPlanet(b.p))) { b.dead = true; if (b.p[2] > 0) spark(onSurface(pl, b.p), b.big ? 5 : 2); continue; }
        if (hitRock(b.p, 0.004) || lost(b.p) || b.age > 4) b.dead = true;
      }
      for (i = 0; i < rocks.length; i++) {
        b = rocks[i];
        if (b.dead) continue;
        if (b.state === 'pass' || b.state === 'park') {   // flying by, or hanging (once pushed: drifting) — straight on,
          b.p[0] += b.v[0] * h; b.p[1] += b.v[1] * h; b.p[2] += b.v[2] * h; b.age += h;   // whatever pulls
          if ((b.state === 'park' || b.age > 3) && lost(b.p)) { b.dead = true; continue; }
          if (b.knocked && (pl = grazes(b))) { crash(b, onSurface(pl, b.p), { pl: pl }); continue; }
          if (sinking(b, b.p)) { b.state = 'fall'; b.trail = []; sfxFall(); }    // knocked into a planet's sky: down it goes
          continue;
        }
        if (b.state === 'fall') {                    // knocked down: falls like a shell, a heavy one
          move(b, h);
          if ((pl = grazes(b))) { crash(b, onSurface(pl, b.p), { pl: pl }); continue; }
          if ((tk = hitTank(b.p, DIRECT + b.r * 0.5))) { crash(b, b.p.slice(), { direct: tk, pl: planets[tk.pi] }); continue; }
          if (lost(b.p) || b.age > 40) b.dead = true;
          continue;
        }
        if (b.state !== 'fly') continue;
        move(b, h);
        if ((pl = hitPlanet(b.p))) { explode(onSurface(pl, b.p), b.owner, { pl: pl, big: true }); b.dead = true; continue; }
        if ((tk = hitTank(b.p, DIRECT + b.r * 0.5, own(b)))) { explode(b.p.slice(), b.owner, { direct: tk, pl: planets[tk.pi], big: true }); b.dead = true; continue; }
        if (lost(b.p) || b.age > 12) { b.dead = true; continue; }
        if (b.v[2] <= 0) { b.state = 'park'; b.v = [0, 0, 0]; b.parkAt = now(); sfxPark(); }   // the top of its arc: it hangs there
      }
    }
    shells = shells.filter(function (x) { return !x.dead; });
    frags = frags.filter(function (x) { return !x.dead; });
    rocks = rocks.filter(function (x) { return !x.dead; });
  }

  function explode(p, owner, o) {
    var tm = now(), big = !!o.big, sz = o.size || 0, blast = BLAST * (big ? 1.3 : 1) * (1 + 0.8 * sz), skip = {};
    for (var k in tanks) {
      var tk = tanks[k];
      if (!tk.alive) continue;
      var d = dist3(p, centre(tk));
      if (d < blast) {
        skip[tk.slot] = 1;              // the blast hurt it: its own shrapnel does not as well
        hurt(tk, Math.round(DMG * (big ? 0.8 : 1) * (1 + 0.6 * sz) * Math.pow(1 - d / blast, 0.6)) + (o.direct === tk ? DIRECT_BONUS : 0), owner);
        if (o.direct === tk && players[owner] && owner !== tk.slot && phase === 'run') players[owner].hits++;
      }
    }
    // the shrapnel: out of the ground (along its normal) or every way in the air
    var n = o.pl ? norm3([p[0] - o.pl.cx, p[1] - o.pl.cy, p[2]]) : null;
    for (var i = 0; i < (big ? FRAGS + 4 : FRAGS) + Math.round(8 * sz); i++) {
      var dv = norm3([rand() * 2 - 1, rand() * 2 - 1, rand() * 2 - 1]);
      if (n) { if (dot3(dv, n) < 0) dv = [-dv[0], -dv[1], -dv[2]]; dv = norm3([dv[0] + n[0] * 0.6, dv[1] + n[1] * 0.6, dv[2] + n[2] * 0.6]); }
      var sp = 0.15 + rand() * 0.23, off = n || [0, 0, 0];
      frags.push({ p: [p[0] + off[0] * 0.01, p[1] + off[1] * 0.01, p[2] + off[2] * 0.01], v: [dv[0] * sp, dv[1] * sp, dv[2] * sp],
                   owner: owner, dmg: FRAG_DMG, age: 0, trail: [], skip: skip });
    }
    // what it looks like
    var behind = p[2] < 0;
    parts.push({ kind: 'flash', x: p[0], y: p[1], z: p[2], t0: tm, life: 0.4 + 0.3 * sz, r: (big ? 0.09 : 0.065) * (1 + 0.8 * sz), behind: behind });
    parts.push({ kind: 'ring', x: p[0], y: p[1], z: p[2], pl: o.pl, t0: tm, life: 0.6 + 0.3 * sz, r: (big ? 0.13 : 0.1) * (1 + 0.8 * sz), behind: behind });
    for (var s = 0; s < 7; s++) {
      parts.push({ kind: 'smoke', x: p[0] + (rand() - 0.5) * 0.02, y: p[1] + (rand() - 0.5) * 0.02, z: p[2],
                   vx: (rand() - 0.5) * 0.06, vy: (rand() - 0.5) * 0.06, vz: 0.04 + rand() * 0.04, t0: tm, life: 1.4 + rand(), r: 0.018 + rand() * 0.012, behind: behind });
    }
    spark(p, 10);
    if (o.pl && p[2] > 0.002) addCrater(o.pl, p, big, sz);
    if (sz) sfxCrash(); else sfxBoom(big);
  }
  function spark(p, n) {
    for (var i = 0; i < n; i++) {
      parts.push({ kind: 'spark', x: p[0], y: p[1], z: p[2], vx: (rand() - 0.5) * 0.5, vy: (rand() - 0.5) * 0.5, vz: rand() * 0.3,
                   t0: now(), life: 0.35 + rand() * 0.4, behind: p[2] < 0 });
    }
  }
  function hurt(tk, dmg, owner) {
    if (!tk.alive || dmg <= 0) return;
    tk.hp = Math.max(0, tk.hp - dmg); tk.hitAt = now();
    if (phase === 'run' && players[owner] && owner !== tk.slot) players[owner].dmg += dmg;
    var c = centre(tk);
    parts.push({ kind: 'text', x: c[0], y: c[1] - 0.04, z: c[2], t0: now(), life: 1.1, text: '−' + dmg, color: '#ff6b6b' });
    sfxHurt();
    dirty = true;
    if (tk.hp <= 0) {
      tk.alive = false; tk.deadAt = now(); tk.aiming = false; tk.charge = null;
      parts.push({ kind: 'flash', x: c[0], y: c[1], z: c[2], t0: now(), life: 0.6, r: 0.11 });
      spark(c, 18);
      sfxDie();
      if (phase === 'run' && !tk.dummy) note(players[tk.slot] || newPlayer(0), _('подбит'), 3);
    }
  }
  function knock(rk, b) {            // a shell hit an asteroid: a small one breaks; a bigger one is pushed the shell's way
    if (rk.r < SMALL_R) { breakRock(rk, b.owner); return; }
    var l = Math.hypot(b.v[0], b.v[1]) || 1, dv = Math.min(0.25, PUSH / Math.pow(rk.r / ROCK_R, 3));
    rk.v[0] += b.v[0] / l * dv; rk.v[1] += b.v[1] / l * dv;
    rk.knocked = true; rk.by = b.owner; rk.knockAt = now();
    spark(rk.p, 6);
    sfxKnock();
  }
  function sinking(rk, p) {          // a knocked asteroid at p over a dome, moving toward its middle fast enough: that planet
    if (!rk.knocked) return null;
    for (var i = 0; i < planets.length; i++) {
      var pl = planets[i], dx = pl.cx - p[0], dy = pl.cy - p[1], d = Math.hypot(dx, dy) || 1e-6;
      if (d < R * 0.95 && (rk.v[0] * dx + rk.v[1] * dy) / d >= FALL_V) return pl;
    }
    return null;
  }
  function grazes(rk) {              // an asteroid touching a planet
    for (var i = 0; i < planets.length; i++) {
      var pl = planets[i];
      if (Math.hypot(rk.p[0] - pl.cx, rk.p[1] - pl.cy, rk.p[2]) < R + rk.r * 0.5) return pl;
    }
    return null;
  }
  function crash(rk, p, o) {         // an asteroid hits the ground: the bigger, the worse — for whoever knocked it down
    o.big = true; o.size = rk.r / ROCK_R;
    explode(p, rk.by != null ? rk.by : rk.owner, o);
    rk.dead = true;
  }
  function course(rk) {              // a knocked asteroid's way ahead: where it ends (in COURSE_S) and the planet it falls on
    var p = rk.p.slice(), h = 0.05;
    for (var t = 0; t < COURSE_S; t += h) {
      p[0] += rk.v[0] * h; p[1] += rk.v[1] * h;
      var pl = sinking(rk, p);
      if (pl) return { p: p, pl: pl };
      if (lost(p)) break;
    }
    return { p: p, pl: null };
  }
  function lineGap(x0, y0, x1, y1, px0, py0) {   // how near the endless line through (x0, y0) → (x1, y1) passes a point
    var dx = x1 - x0, dy = y1 - y0, l = Math.hypot(dx, dy) || 1e-6;
    return Math.abs((px0 - x0) * dy - (py0 - y0) * dx) / l;
  }
  function spawnPasser() {           // an asteroid flying by: from past an edge, across the field, at its own speed and height
    var r = 0.018 + rand() * 0.024, M = 0.55, x, y, tx, ty, tries = 0;
    do {                             // from past an edge toward the middle — on a line that keeps clear of the planets
      var side = Math.floor(rand() * 4);
      if (side === 0) { x = -M; y = rand(); } else if (side === 1) { x = A + M; y = rand(); }
      else if (side === 2) { x = rand() * A; y = -M; } else { x = rand() * A; y = 1 + M; }
      tx = A * (0.2 + rand() * 0.6); ty = 0.15 + rand() * 0.7;
    } while (planets.some(function (pl) { return lineGap(x, y, tx, ty, pl.cx, pl.cy) < R + r + 0.03; }) && ++tries < 30);
    if (tries >= 30) return;         // no clear line this time: the next one comes a little later
    var d = Math.hypot(tx - x, ty - y), sp = 0.08 + rand() * 0.24;
    var rk = { p: [x, y, 0.25 + rand() * 0.4], v: [(tx - x) / d * sp, (ty - y) / d * sp, (rand() - 0.5) * 0.02], owner: -1,
               age: 0, trail: [], state: 'pass', r: r, k: ROCK_K * Math.pow(r / ROCK_R, 3),
               spin: rand() * 7, spinV: (rand() - 0.5) * 1.2, parkAt: 0, shape: [] };
    for (var i = 0; i < 10; i++) rk.shape.push(0.75 + rand() * 0.35);
    rk.rock = rk;
    rocks.push(rk);
  }
  function breakRock(rk, owner) {   // an asteroid falls apart: its chunks rain down on whoever is below
    rk.dead = true;
    for (var i = 0; i < CHUNKS; i++) {
      var a = rand() * 7;
      frags.push({ p: rk.p.slice(), v: [Math.cos(a) * 0.12 * rand(), Math.sin(a) * 0.12 * rand(), (rand() - 0.3) * 0.12],
                   owner: owner, dmg: CHUNK_DMG, age: 0, trail: [], big: true });
    }
    for (var s = 0; s < 6; s++) {
      parts.push({ kind: 'smoke', x: rk.p[0], y: rk.p[1], z: rk.p[2], vx: (rand() - 0.5) * 0.08, vy: (rand() - 0.5) * 0.08, vz: (rand() - 0.5) * 0.05,
                   t0: now(), life: 1.2 + rand(), r: 0.02, dust: true });
    }
    sfxCrumble();
  }

  // ---------- the game ----------
  function banner(text, secs) { var b = $('plBanner'); b.textContent = text; b.hidden = false; bannerUntil = now() + secs; }
  function clearField() {
    shells = []; frags = []; rocks = []; parts = []; nextPass = 0;
    planets.forEach(function (pl) { pl.scorch = null; pl.craters = []; });
  }
  function toLobby() {
    phase = 'lobby'; fighters = []; round = 0;
    clearField();
    rebuild(lobbySlots(), false);
    $('plLobby').hidden = false; $('plResults').hidden = true; $('plCount').hidden = true;
    sendState(true);
  }
  function start() {
    var slots = lobbySlots();
    if (!slots.length) { banner(_('Нет ни одной пушки: подключите телефон (приложение 3.0)'), 2.5); return; }
    audio();
    fighters = slots;
    fighters.forEach(function (s) { var p = players[s]; p.wins = 0; p.dmg = 0; p.hits = 0; p.shots = 0; });
    round = 0;
    nextRound();
  }
  function nextRound() {
    round++;
    clearField();
    rebuild(fighters, true);
    phase = 'count'; goT = now() + 3; lastCount = null; endAt = 0;
    $('plLobby').hidden = true; $('plResults').hidden = true; $('plCount').hidden = false;
    banner(_('Раунд {n}', { n: round }), 1.4);
    sendState(true);
  }
  function stop() { if (phase !== 'lobby') toLobby(); }
  function restart() { if (phase !== 'lobby') toLobby(); start(); }
  function endRound(winner) {
    phase = 'break'; breakUntil = now() + 3.5;
    if (winner != null && players[winner]) {
      players[winner].wins++;
      banner(_('Раунд за {name}!', { name: players[winner].name }), 3);
      sfxFanfare();
    } else banner(_('Ничья'), 3);
    sendState(true);
  }
  function finish() {
    phase = 'done';
    var rows = standings().map(function (p, k) {
      return '<tr><td>' + (['🥇', '🥈', '🥉'][k] || (k + 1)) + '</td>' +
             '<td><span class="dot" style="background:' + esc(p.color) + '"></span>' + esc(p.name) + '</td>' +
             '<td class="t"><b>★ ' + p.wins + '</b></td>' +
             '<td class="t">' + esc(_('урон {n}', { n: p.dmg })) + '</td>' +
             '<td class="t">' + esc(_('прямых попаданий: {n}', { n: p.hits })) + '</td></tr>';
    }).join('');
    put($('plResults'), '<div class="pl-card pl-res"><h2>🏆 ' + esc(_('Бой окончен')) + '</h2><table>' + rows + '</table>' +
        '<button class="btn primary" data-act="again" type="button">▶ ' + esc(_('Ещё раз')) + '</button></div>');
    $('plResults').hidden = false;
    sfxFanfare();
    sendState(true);
  }
  function judge() {                // who won the round, now that it is over (null: nobody)
    var alive = fighters.filter(function (s) { return tanks[s] && tanks[s].alive; });
    if (fighters.length === 1) return alive.length && tanks[0] && !tanks[0].alive ? alive[0] : null;
    if (alive.length === 1) return alive[0];
    if (alive.length > 1) {        // the time is up: the soundest cannon
      alive.sort(function (a, b) { return tanks[b].hp - tanks[a].hp; });
      return tanks[alive[0]].hp > tanks[alive[1]].hp ? alive[0] : null;
    }
    return null;
  }
  function tick(t, dt) {
    var k;
    if (phase === 'count') {
      var left = goT - t, n = Math.ceil(left);
      if (left <= 0) { phase = 'run'; roundT0 = t; $('plCount').hidden = true; lastCount = null; sendState(true); }
      else if (n !== lastCount) { lastCount = n; put($('plCount'), String(n)); sfxTick(); }
    }
    for (k in tanks) drive(tanks[k], dt, t);
    if (phase === 'lobby') {         // practice: the wrecked come back
      for (k in tanks) {
        var tk = tanks[k];
        if (!tk.alive && t - tk.deadAt > RESPAWN) { var fresh = newTank(tk.slot, tk.pi); tanks[k] = fresh; }
      }
    }
    if (phase === 'run') {
      var alive = fighters.filter(function (s) { return tanks[s] && tanks[s].alive; }).length;
      var over = fighters.length === 1 ? !alive || (tanks[0] && !tanks[0].alive) : alive <= 1;
      if (over) {
        if (!endAt) endAt = t + 2.5;              // the shells still in the air may yet change it
        if (t >= endAt || (!shells.length && !frags.length)) endRound(judge());
      } else if (t - roundT0 > ROUND_S) endRound(judge());
    }
    if (phase === 'break' && t >= breakUntil) { if (round >= +cfg.rounds) finish(); else nextRound(); }
    physics(dt);
    shells.concat(frags, rocks.filter(function (rk) { return rk.state === 'fall'; })).forEach(function (b) {
      b.trail.push([b.p[0], b.p[1], b.p[2]]); if (b.trail.length > 22) b.trail.shift();
    });
    rocks.forEach(function (rk) {
      rk.spin += rk.spinV * dt;
      if (rk.state === 'park' && t - rk.parkAt > ROCK_LIFE) breakRock(rk, rk.owner);
    });
    if (!nextPass) nextPass = t + 2 + rand() * 3;
    if (t >= nextPass) {
      if (rocks.filter(function (rk) { return rk.state === 'pass'; }).length < PASS_MAX) spawnPasser();
      nextPass = t + PASS_GAP[0] + rand() * (PASS_GAP[1] - PASS_GAP[0]);
    }
    rocks = rocks.filter(function (x) { return !x.dead; });
    if (phase === 'lobby') {         // practice: at most two asteroids each hang about
      var mine = {};
      for (var i = rocks.length - 1; i >= 0; i--) {
        if (rocks[i].state === 'pass' || rocks[i].state === 'fall') continue;
        var o = rocks[i].owner; mine[o] = (mine[o] || 0) + 1; if (mine[o] > ROCKS) breakRock(rocks[i], o);
      }
      rocks = rocks.filter(function (x) { return !x.dead; });
    }
  }

  // ---------- the phones ----------
  function onTank(m) {
    var p = players[m.slot];
    if (!p) return;
    p.ctrl = { j: m.j, tilt: m.tilt, charge: m.charge, rock: m.rock === true, at: now() };
  }
  function onFire(m) {
    var p = players[m.slot], t = tanks[m.slot], tm = now();
    if (!p || !t || !t.alive || (phase !== 'lobby' && phase !== 'run')) return;
    if (tm < t.reloadAt - 0.15) { note(p, _('перезарядка'), 1); return; }
    var what = m.what === 'rock' ? 'rock' : 'shell';
    if (what === 'rock' && phase === 'run' && t.rocks <= 0) { note(p, _('астероиды кончились'), 1.5); return; }
    t.dir = aimDir(t, m.tilt);
    var sol = solve(t, aimPoint(t, t.dir, m.power), what === 'rock');   // an asteroid stops over the mark
    if (!sol) return;
    t.az = sol.az; t.el = sol.el; t.sol = null;
    launch(t, what, sol);
    t.reloadAt = tm + RELOAD;
    if (what === 'rock' && phase === 'run') t.rocks--;
    if (phase === 'run') p.shots++;
    sendState(true);
  }

  // ---------- the server ----------
  var ws = null, retry = null, lastSent = 0, dirty = false;
  function connect() {
    try { ws = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/ws/stage'); }
    catch (e) { retry = setTimeout(connect, 2000); return; }
    var me = ws;
    ws.onopen = function () { sendState(true); };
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
    else if (m.type === 'tank') onTank(m);
    else if (m.type === 'fire') onFire(m);
    else if (m.type === 'planets_cmd' && m.cmd === 'start' && (phase === 'lobby' || phase === 'done')) start();
  }
  function onPhones(list) {
    var seen = {}, before = lobbySlots().join(',');
    list.forEach(function (x) {
      var p = players[x.slot] || (players[x.slot] = newPlayer(x.slot));
      p.name = x.name; p.color = x.color; p.connected = !!x.connected; p.app = x.planets === true;
      seen[x.slot] = 1;
    });
    Object.keys(players).forEach(function (k) { if (!seen[k]) players[k].connected = false; });
    if (phase === 'lobby' && lobbySlots().join(',') !== before) rebuild(lobbySlots(), false);
    sendState(true);
  }
  function aimInfo(t) {             // the path only while the knob is held (turned up from nothing)
    return { az: Math.round(t.az / DEG * 10) / 10, el: Math.round(t.el / DEG * 10) / 10, power: Math.round((t.charge || 0) * 100) / 100,
             path: t.charge ? predict(t, HINTS[cfg.hint]) : [] };
  }
  function sendState(force) {
    var t = now(), aiming = false;
    for (var k in tanks) if (tanks[k].aiming) aiming = true;
    if (!force && !dirty && t - lastSent < (aiming ? 0.1 : 0.25)) return;
    lastSent = t; dirty = false;
    var ps = {}, st = standings();
    shownSlots().forEach(function (s) {
      var p = players[s], tk = tanks[s];
      if (!p || !tk) return;
      ps[s] = { hp: Math.round(tk.hp), max: HP, wins: p.wins, rocks: phase === 'lobby' ? ROCKS : tk.rocks,
                reload: Math.round(Math.max(0, tk.reloadAt - t) * 10) / 10, place: phase === 'lobby' ? 0 : st.indexOf(p) + 1,
                dmg: p.dmg, alive: tk.alive, aim: tk.aiming ? aimInfo(tk) : null };
    });
    var map = { a: r3(A), planets: planets.map(function (pl) { return [r3(pl.cx), r3(pl.cy), r3(R), pl.slot, pl.look]; }),
                tanks: Object.keys(tanks).map(function (k) { var tk = tanks[k]; return [tk.slot, r3(tk.x), r3(tk.y), Math.round(tk.hp)]; }),
                rocks: rocks.map(function (rk) { return [r3(rk.p[0]), r3(rk.p[1]), r3(rk.r)]; }) };
    send({ type: 'planets', id: SID, phase: phase, round: round, rounds: +cfg.rounds,
           left: phase === 'run' ? Math.max(0, Math.ceil(ROUND_S - (t - roundT0))) : null, map: map, players: ps });
  }

  // ---------- drawing ----------
  function px(x) { return x * H; }
  function drawPlanet(pl) {
    var c = pl.slot ? colorOf(pl.slot) : '#6f86c8', x = px(pl.cx), y = px(pl.cy), rr = R * H;
    var glow = g.createRadialGradient(x, y, rr * 0.97, x, y, rr * 1.16);
    glow.addColorStop(0, hexA(c, 0.55)); glow.addColorStop(1, hexA(c, 0));
    g.fillStyle = glow; g.beginPath(); g.arc(x, y, rr * 1.16, 0, 7); g.fill();
    g.setTransform(pl.sx, 0, 0, pl.sy, x * K, y * K);
    g.drawImage(pl.sprite, 0, 0);
    if (pl.craters.length) { if (!pl.scorch) pl.scorch = paintCraters(pl); g.drawImage(pl.scorch, 0, 0); }
    g.setTransform(K, 0, 0, K, 0, 0);
  }
  function hexA(hex, a) {
    var m = /^#?([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(hex) || [0, 'ff', 'ff', 'ff'];
    return 'rgba(' + parseInt(m[1], 16) + ',' + parseInt(m[2], 16) + ',' + parseInt(m[3], 16) + ',' + a + ')';
  }
  function rrect(x, y, w, h, r) {
    g.beginPath(); g.moveTo(x + r, y); g.arcTo(x + w, y, x + w, y + h, r); g.arcTo(x + w, y + h, x, y + h, r);
    g.arcTo(x, y + h, x, y, r); g.arcTo(x, y, x + w, y, r); g.closePath();
  }
  function shadowOf(p) {            // where a thing in the air casts its shadow on the planet below (or null)
    var u = under(p[0], p[1]);
    if (!u || p[2] <= u.z) return null;
    var h = p[2] - u.z, sx = p[0] - LIGHT[0] / LIGHT[2] * h, sy = p[1] - LIGHT[1] / LIGHT[2] * h, u2 = under(sx, sy);
    return u2 ? { x: sx, y: sy, h: h } : null;
  }
  function drawShadow(p, size) {
    var s = shadowOf(p);
    if (!s) return;
    var r = size * (1 + Math.max(0, s.h) * 1.5), a = clamp(0.55 - s.h * 0.5, 0.12, 0.55);
    var gr = g.createRadialGradient(px(s.x), px(s.y), 0, px(s.x), px(s.y), r);
    gr.addColorStop(0, 'rgba(0,0,0,' + a + ')'); gr.addColorStop(1, 'rgba(0,0,0,0)');
    g.fillStyle = gr; g.beginPath(); g.arc(px(s.x), px(s.y), r, 0, 7); g.fill();
  }
  function drawTank(t, tm) {
    var pl = planets[t.pi], s = persp(t.z), L = TANK_L * H * s, x = px(t.x), y = px(t.y);
    var ra = Math.atan2(t.y - pl.cy, t.x - pl.cx), sq = clamp(t.nz, 0.45, 1), col = colorOf(t.slot);
    var flash = tm - t.hitAt < 0.15;
    g.save(); g.translate(x, y);
    // its shadow, then the hull flattened by the slope it stands on
    g.save(); g.translate(-LIGHT[0] / LIGHT[2] * 0.008 * H, -LIGHT[1] / LIGHT[2] * 0.008 * H);
    g.rotate(ra); g.scale(sq, 1); g.rotate(t.heading - ra);
    g.fillStyle = 'rgba(0,0,0,.45)'; rrect(-L * 0.55, -L * 0.44, L * 1.1, L * 0.88, L * 0.15); g.fill();
    g.restore();
    g.rotate(ra); g.scale(sq, 1); g.rotate(t.heading - ra);
    if (!t.alive) {
      g.fillStyle = '#2a2a2e'; rrect(-L * 0.5, -L * 0.42, L, L * 0.84, L * 0.12); g.fill();
      g.fillStyle = '#121214'; g.beginPath(); g.arc(L * 0.05, 0, L * 0.28, 0, 7); g.fill();
      g.restore();
      if (rand() < 0.08) parts.push({ kind: 'smoke', x: t.x, y: t.y, z: t.z + 0.01, vx: 0.01, vy: -0.01, vz: 0.03, t0: tm, life: 1.6, r: 0.012 });
      return;
    }
    g.fillStyle = '#1d2028';         // the tracks, with treads that move as it drives
    rrect(-L * 0.52, -L * 0.44, L * 1.04, L * 0.24, L * 0.08); g.fill();
    rrect(-L * 0.52, L * 0.2, L * 1.04, L * 0.24, L * 0.08); g.fill();
    g.strokeStyle = '#4a4f5c'; g.lineWidth = Math.max(1, L * 0.04);
    var tr = (t.tread * H * 0.9) % (L * 0.16);
    for (var q = -L * 0.5 + tr; q < L * 0.5; q += L * 0.16) {
      g.beginPath(); g.moveTo(q, -L * 0.43); g.lineTo(q, -L * 0.21); g.moveTo(q, L * 0.21); g.lineTo(q, L * 0.43); g.stroke();
    }
    g.fillStyle = flash ? '#ffffff' : col;
    rrect(-L * 0.42, -L * 0.27, L * 0.84, L * 0.54, L * 0.1); g.fill();
    g.strokeStyle = 'rgba(0,0,0,.55)'; g.lineWidth = Math.max(1, L * 0.05); g.stroke();
    g.fillStyle = 'rgba(255,255,255,.22)'; rrect(-L * 0.38, -L * 0.24, L * 0.76, L * 0.12, L * 0.05); g.fill();
    if (t.dummy) {                   // the practice target: rings on its back
      g.strokeStyle = '#d43a5a'; g.lineWidth = L * 0.06;
      g.beginPath(); g.arc(0, 0, L * 0.2, 0, 7); g.stroke(); g.beginPath(); g.arc(0, 0, L * 0.08, 0, 7); g.stroke();
    }
    g.restore();
    // the turret and the barrel, in the screen's frame: a barrel pointing up at the viewer looks short
    if (!t.dummy) {
      var bl = L * 0.62 * Math.cos(t.el), ex = x + Math.cos(t.az) * bl, ey = y + Math.sin(t.az) * bl;
      g.lineCap = 'round';
      g.strokeStyle = '#14161c'; g.lineWidth = L * 0.17; g.beginPath(); g.moveTo(x, y); g.lineTo(ex, ey); g.stroke();
      g.strokeStyle = flash ? '#ffffff' : col; g.lineWidth = L * 0.09; g.beginPath(); g.moveTo(x, y); g.lineTo(ex, ey); g.stroke();
      g.fillStyle = '#14161c'; g.beginPath(); g.arc(x, y, L * 0.2, 0, 7); g.fill();
      g.fillStyle = flash ? '#ffffff' : col; g.beginPath(); g.arc(x, y, L * 0.15, 0, 7); g.fill();
      g.fillStyle = '#0b0c10'; g.beginPath(); g.arc(ex, ey, L * 0.055 * (0.6 + 0.4 * Math.sin(t.el)), 0, 7); g.fill();   // the muzzle
    }
    if (t.charge) {                  // the power the phone's knob is turned up to (from nothing each shot)
      g.strokeStyle = 'rgba(0,0,0,.5)'; g.lineWidth = L * 0.12; g.beginPath(); g.arc(x, y, L * 0.85, 0, 7); g.stroke();
      g.strokeStyle = col; g.lineWidth = L * 0.08;
      g.beginPath(); g.arc(x, y, L * 0.85, -Math.PI / 2, -Math.PI / 2 + t.charge * Math.PI * 2); g.stroke();
    }
    // health and name above
    var bw = L * 1.2, bh = Math.max(3, L * 0.1), by = y - L * 0.95;
    g.fillStyle = 'rgba(0,0,0,.6)'; g.fillRect(x - bw / 2 - 1, by - 1, bw + 2, bh + 2);
    g.fillStyle = t.hp > 60 ? '#3ccf7a' : t.hp > 30 ? '#f5b942' : '#ff5c5c'; g.fillRect(x - bw / 2, by, bw * t.hp / HP, bh);
    g.font = '800 ' + Math.round(Math.max(11, L * 0.34)) + 'px system-ui, sans-serif'; g.textAlign = 'center'; g.textBaseline = 'bottom';
    g.lineWidth = 3; g.strokeStyle = 'rgba(0,0,0,.7)'; g.strokeText(nameOf(t.slot), x, by - 3);
    g.fillStyle = col; g.fillText(nameOf(t.slot), x, by - 3);
  }
  function drawShell(b, behind) {
    var s = persp(b.p[2]), r = 0.0075 * H * s, col = colorOf(b.owner), fade = behind ? clamp(1 + b.p[2] / 0.9, 0, 1) * 0.7 : 1;
    if (b.trail.length > 1) {        // the trail
      g.lineCap = 'round';
      for (var i = 1; i < b.trail.length; i++) {
        var a = b.trail[i - 1], c = b.trail[i], k = i / b.trail.length;
        g.strokeStyle = hexA(col, 0.45 * k * fade); g.lineWidth = r * 1.1 * k * persp(c[2]) / s;
        g.beginPath(); g.moveTo(px(a[0]), px(a[1])); g.lineTo(px(c[0]), px(c[1])); g.stroke();
      }
    }
    var x = px(b.p[0]), y = px(b.p[1]), gl = g.createRadialGradient(x, y, 0, x, y, r * 3);
    gl.addColorStop(0, 'rgba(255,250,220,' + fade + ')'); gl.addColorStop(0.35, hexA(col, 0.8 * fade)); gl.addColorStop(1, hexA(col, 0));
    g.fillStyle = gl; g.beginPath(); g.arc(x, y, r * 3, 0, 7); g.fill();
    g.fillStyle = 'rgba(255,255,240,' + fade + ')'; g.beginPath(); g.arc(x, y, r, 0, 7); g.fill();
  }
  function drawFrag(b) {
    var s = persp(b.p[2]), r = (b.big ? 0.006 : 0.0035) * H * s, x = px(b.p[0]), y = px(b.p[1]);
    if (b.trail.length > 2) {
      var a = b.trail[b.trail.length - 3];
      g.strokeStyle = b.big ? 'rgba(170,150,130,.5)' : 'rgba(255,190,90,.55)'; g.lineWidth = r; g.lineCap = 'round';
      g.beginPath(); g.moveTo(px(a[0]), px(a[1])); g.lineTo(x, y); g.stroke();
    }
    g.fillStyle = b.big ? '#9a8a7a' : '#ffd27a'; g.beginPath(); g.arc(x, y, r, 0, 7); g.fill();
  }
  function drawRock(rk, tm) {
    var s = persp(rk.p[2]), r = rk.r * H * s, x = px(rk.p[0]), y = px(rk.p[1]);
    if (rk.knocked && (rk.state === 'pass' || rk.state === 'park') && Math.hypot(rk.v[0], rk.v[1]) > 0.005) {
      var cu = course(rk), hit = cu.pl, cc = hit ? (hit.slot ? colorOf(hit.slot) : '#ff6b6b') : '#ffffff';   // where it drifts:
      g.strokeStyle = hexA(cc, hit ? 0.75 : 0.3); g.lineWidth = Math.max(1.5, H * 0.003); g.lineCap = 'round';   // a dotted line,
      g.setLineDash([H * 0.004, H * 0.012]);                                    // in the planet's colour if it falls on one
      g.beginPath(); g.moveTo(x, y); g.lineTo(px(cu.p[0]), px(cu.p[1])); g.stroke();
      g.setLineDash([]);
      if (hit) {
        var mx = px(cu.p[0]), my = px(cu.p[1]), m = H * 0.014;
        g.lineWidth = Math.max(2, H * 0.004);
        g.beginPath(); g.moveTo(mx - m, my - m); g.lineTo(mx + m, my + m); g.moveTo(mx - m, my + m); g.lineTo(mx + m, my - m); g.stroke();
      }
    }
    if (rk.state === 'fall') {       // knocked down: it burns its way in
      for (var f = 1; f < rk.trail.length; f++) {
        var ta = rk.trail[f - 1], tb = rk.trail[f], fk = f / rk.trail.length;
        g.strokeStyle = 'rgba(255,' + Math.round(120 + 100 * fk) + ',60,' + (0.55 * fk).toFixed(2) + ')';
        g.lineWidth = r * 1.6 * fk; g.lineCap = 'round';
        g.beginPath(); g.moveTo(px(ta[0]), px(ta[1])); g.lineTo(px(tb[0]), px(tb[1])); g.stroke();
      }
      var fire = g.createRadialGradient(x, y, r * 0.8, x, y, r * 2.6);
      fire.addColorStop(0, 'rgba(255,235,150,.95)'); fire.addColorStop(0.35, 'rgba(255,140,50,.6)'); fire.addColorStop(1, 'rgba(255,60,20,0)');
      g.fillStyle = fire; g.beginPath(); g.arc(x, y, r * 2.6, 0, 7); g.fill();
    } else if (rk.state !== 'fly') {  // its pull: a faint halo
      var gl = g.createRadialGradient(x, y, r, x, y, r * 3.5);
      gl.addColorStop(0, 'rgba(140,170,255,.16)'); gl.addColorStop(1, 'rgba(140,170,255,0)');
      g.fillStyle = gl; g.beginPath(); g.arc(x, y, r * 3.5, 0, 7); g.fill();
    }
    if (rk.state === 'park') {       // a launched one hanging: its life, a thin ring running out
      var left = 1 - (tm - rk.parkAt) / ROCK_LIFE;
      g.strokeStyle = hexA(colorOf(rk.owner), 0.7); g.lineWidth = Math.max(2, r * 0.08);
      g.beginPath(); g.arc(x, y, r * 1.35, -Math.PI / 2, -Math.PI / 2 + Math.max(0, left) * Math.PI * 2); g.stroke();
    }
    g.save(); g.translate(x, y); g.rotate(rk.spin);
    var cs = Math.cos(-rk.spin), sn = Math.sin(-rk.spin), hx = (LIGHT[0] * cs - LIGHT[1] * sn) * r * 0.45, hy = (LIGHT[0] * sn + LIGHT[1] * cs) * r * 0.45;
    var body = g.createRadialGradient(hx, hy, r * 0.1, 0, 0, r * 1.1);
    body.addColorStop(0, '#b3a490'); body.addColorStop(0.6, '#6e6152'); body.addColorStop(1, '#2e2720');
    g.fillStyle = body; g.beginPath();
    for (var i = 0; i < rk.shape.length; i++) {
      var a = i / rk.shape.length * Math.PI * 2, rr = r * rk.shape[i];
      if (i) g.lineTo(Math.cos(a) * rr, Math.sin(a) * rr); else g.moveTo(Math.cos(a) * rr, Math.sin(a) * rr);
    }
    g.closePath(); g.fill();
    g.fillStyle = 'rgba(0,0,0,.25)';
    [[0.3, -0.2, 0.18], [-0.35, 0.25, 0.14], [0.1, 0.45, 0.1]].forEach(function (c) { g.beginPath(); g.arc(c[0] * r, c[1] * r, c[2] * r, 0, 7); g.fill(); });
    g.restore();
    var hitK = 1 - (tm - (rk.knockAt || -9)) / 0.25;     // just hit: it flashes
    if (hitK > 0) {
      var fl = g.createRadialGradient(x, y, 0, x, y, r * 1.5);
      fl.addColorStop(0, 'rgba(255,245,210,' + (0.8 * hitK).toFixed(2) + ')'); fl.addColorStop(1, 'rgba(255,200,120,0)');
      g.fillStyle = fl; g.beginPath(); g.arc(x, y, r * 1.5, 0, 7); g.fill();
    }
  }
  function drawPart(q, tm) {
    var a = Math.max(0, tm - q.t0), k = a / q.life, s = persp(q.z || 0), x, y, r;   // made later in this same frame: a 0
    if (k >= 1) return;
    if (q.kind === 'flash') {
      x = px(q.x); y = px(q.y); r = q.r * H * s * (0.4 + k);
      var gr = g.createRadialGradient(x, y, 0, x, y, r);
      gr.addColorStop(0, 'rgba(255,255,230,' + (1 - k) + ')'); gr.addColorStop(0.4, 'rgba(255,170,60,' + (0.8 * (1 - k)) + ')'); gr.addColorStop(1, 'rgba(255,90,20,0)');
      g.fillStyle = gr; g.beginPath(); g.arc(x, y, r, 0, 7); g.fill();
    } else if (q.kind === 'ring') {  // the shock wave, flattened like the ground it runs over
      x = px(q.x); y = px(q.y); r = q.r * H * s * k;
      g.save(); g.translate(x, y);
      if (q.pl) { g.rotate(Math.atan2(q.y - q.pl.cy, q.x - q.pl.cx)); g.scale(clamp(q.z / R, 0.25, 1), 1); }
      g.strokeStyle = 'rgba(255,220,170,' + (0.7 * (1 - k)) + ')'; g.lineWidth = Math.max(1, H * 0.006 * (1 - k));
      g.beginPath(); g.arc(0, 0, r, 0, 7); g.stroke();
      g.restore();
    } else if (q.kind === 'smoke') {
      x = px(q.x + q.vx * a); y = px(q.y + q.vy * a); r = q.r * H * persp((q.z || 0) + q.vz * a) * (0.6 + k * 1.6);
      g.fillStyle = q.dust ? 'rgba(150,130,110,' + (0.4 * (1 - k)) + ')' : 'rgba(90,90,100,' + (0.45 * (1 - k)) + ')';
      g.beginPath(); g.arc(x, y, r, 0, 7); g.fill();
    } else if (q.kind === 'spark') {
      x = px(q.x + q.vx * a); y = px(q.y + q.vy * a);
      g.fillStyle = 'rgba(255,' + Math.round(200 - 120 * k) + ',80,' + (1 - k) + ')';
      g.beginPath(); g.arc(x, y, Math.max(1, H * 0.0035 * s * (1 - k)), 0, 7); g.fill();
    } else if (q.kind === 'text') {
      x = px(q.x); y = px(q.y) - a * H * 0.05;
      g.font = '900 ' + Math.round(H * 0.03) + 'px system-ui, sans-serif'; g.textAlign = 'center'; g.textBaseline = 'middle';
      g.globalAlpha = 1 - k; g.lineWidth = 4; g.strokeStyle = 'rgba(0,0,0,.7)'; g.strokeText(q.text, x, y);
      g.fillStyle = q.color; g.fillText(q.text, x, y); g.globalAlpha = 1;
    }
  }
  function drawOffscreen(b) {        // a shell off the screen: an arrow at the edge
    var x = b.p[0], y = b.p[1];
    if (x >= 0 && x <= A && y >= 0 && y <= 1) return;
    var cx = clamp(x, 0.015, A - 0.015), cy = clamp(y, 0.015, 0.985), a = Math.atan2(y - cy, x - cx), s = H * 0.014;
    g.save(); g.translate(px(cx), px(cy)); g.rotate(a);
    g.fillStyle = b.state === 'pass' ? '#8a8f9c' : colorOf(b.owner); g.beginPath(); g.moveTo(s, 0); g.lineTo(-s, -s * 0.7); g.lineTo(-s, s * 0.7); g.closePath(); g.fill();
    g.restore();
  }
  function draw(tm) {
    if (!sky) return;
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.drawImage(sky, 0, 0);
    g.setTransform(K, 0, 0, K, 0, 0);
    twinkles.forEach(function (s) {
      var a = 0.35 + 0.65 * Math.abs(Math.sin(tm * s.f + s.ph));
      g.fillStyle = 'rgba(230,236,255,' + a.toFixed(2) + ')'; g.beginPath(); g.arc(s.x, s.y, s.s, 0, 7); g.fill();
    });
    parts = parts.filter(function (q) { return tm - q.t0 < q.life; });
    // below the screen's plane: behind the planets
    parts.forEach(function (q) { if (q.behind) drawPart(q, tm); });
    shells.forEach(function (b) { if (b.p[2] < 0) drawShell(b, true); });
    planets.forEach(drawPlanet);
    // shadows on the planets, then the cannons, then everything in the air from low to high
    shells.forEach(function (b) { if (b.p[2] >= 0) drawShadow(b.p, 0.012 * H); });
    rocks.forEach(function (rk) { drawShadow(rk.p, rk.r * H); });
    for (var k in tanks) drawTank(tanks[k], tm);
    var air = [];
    parts.forEach(function (q) { if (!q.behind) air.push({ z: q.z || 0, f: function () { drawPart(q, tm); } }); });
    shells.forEach(function (b) { if (b.p[2] >= 0) air.push({ z: b.p[2], f: function () { drawShell(b, false); } }); });
    frags.forEach(function (b) { air.push({ z: b.p[2], f: function () { drawFrag(b); } }); });
    rocks.forEach(function (rk) { air.push({ z: rk.p[2], f: function () { drawRock(rk, tm); } }); });
    air.sort(function (a, b) { return a.z - b.z; }).forEach(function (o) { o.f(); });
    shells.concat(rocks).forEach(drawOffscreen);
  }

  function trouble(p) {
    if (!p.connected) return _('нет связи');
    if (!p.app) return _('обновите приложение');
    return '';
  }
  function drawPanel(tm) {
    var html = shownSlots().map(function (s) {
      var p = players[s], t = tanks[s];
      if (!p || !t) return '';
      var hp = Math.round(100 * t.hp / HP), cls = hp > 60 ? '' : hp > 30 ? 'mid' : 'low';
      var st = tm < p.noteUntil ? p.note : !t.alive ? _('подбит') : trouble(p) ||
               (tm < t.reloadAt ? _('перезарядка') : t.charge ? _('целится') : '');
      return '<div class="pl-p' + (p.connected ? '' : ' gone') + (t.alive ? '' : ' dead') + '" style="border-top-color:' + esc(p.color) + '">' +
             '<div class="nm">' + esc(p.name) + '</div><div class="hp"><i class="' + cls + '" style="width:' + hp + '%"></i></div>' +
             '<div class="ln"><span>★ ' + p.wins + '</span><span>☄ ' + (phase === 'lobby' ? ROCKS : t.rocks) + '</span></div>' +
             '<div class="st">' + esc(st) + '</div></div>';
    }).join('');
    put($('plPlayers'), html);
    if (phase === 'lobby') {
      var who = connectedList().map(function (p) {
        var w = trouble(p);
        return '<span class="pl-chip"><span class="dot" style="background:' + esc(p.color) + '"></span>' + esc(p.name) +
               (w ? '<span class="warn">' + esc(w) + '</span>' : '<span class="ok">' + esc(_('готов')) + '</span>') + '</span>';
      }).join('');
      put($('plWho'), who || '<span class="pl-hint">' + esc(_('Ждём телефоны…')) + '</span>');
    }
    var inGame = phase !== 'lobby' && phase !== 'done';
    put($('plRound'), esc(inGame ? _('Раунд {n} из {all}', { n: Math.max(1, round), all: cfg.rounds }) : ''));
    var clock = '';
    if (phase === 'run') {
      var left = Math.max(0, Math.ceil(ROUND_S - (tm - roundT0)));
      clock = _('Раунд {n} из {all}', { n: round, all: cfg.rounds }) + ' · ' + Math.floor(left / 60) + ':' + ('0' + left % 60).slice(-2);
    }
    put($('plClock'), esc(clock));
  }

  // ---------- sound ----------
  var ac = null, master = null, noise = null;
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
  function live() { var a = cfg.sound && audio(); return a && a.state === 'running' ? a : null; }
  function noiseBuf(a) {
    if (!noise) {
      noise = a.createBuffer(1, Math.round(a.sampleRate * 1.5), a.sampleRate);
      var d = noise.getChannelData(0);
      for (var i = 0; i < d.length; i++) d[i] = Math.random() * 2 - 1;
    }
    return noise;
  }
  function burst(a, t0, dur, vol, type, freq, q) {
    var src = a.createBufferSource(), f = a.createBiquadFilter(), gn = a.createGain();
    src.buffer = noiseBuf(a); f.type = type; f.frequency.value = freq; f.Q.value = q || 0.7;
    gn.gain.setValueAtTime(vol, t0); gn.gain.exponentialRampToValueAtTime(0.001, t0 + dur);
    src.connect(f); f.connect(gn); gn.connect(master); src.start(t0); src.stop(t0 + dur + 0.02);
  }
  function osc(a, t0, dur, vol, type, f0, f1) {
    var o = a.createOscillator(), gn = a.createGain();
    o.type = type; o.frequency.setValueAtTime(f0, t0); o.frequency.exponentialRampToValueAtTime(f1, t0 + dur);
    gn.gain.setValueAtTime(0, t0); gn.gain.linearRampToValueAtTime(vol, t0 + 0.01); gn.gain.exponentialRampToValueAtTime(0.001, t0 + dur);
    o.connect(gn); gn.connect(master); o.start(t0); o.stop(t0 + dur + 0.02);
  }
  function sfxFire() { var a = live(); if (!a) return; var t = a.currentTime + 0.01; burst(a, t, 0.4, 0.8, 'lowpass', 900); osc(a, t, 0.25, 0.7, 'sine', 150, 45); }
  function sfxRock() { var a = live(); if (!a) return; var t = a.currentTime + 0.01; burst(a, t, 0.7, 0.6, 'lowpass', 350); osc(a, t, 0.6, 0.5, 'sine', 80, 38); }
  function sfxBoom(big) {
    var a = live(); if (!a) return; var t = a.currentTime + 0.01;
    burst(a, t, big ? 1.5 : 1.0, 1.0, 'lowpass', big ? 450 : 650); osc(a, t, big ? 0.9 : 0.6, 0.8, 'sine', 95, 28);
    burst(a, t, 0.12, 0.5, 'highpass', 2500);
  }
  function sfxTink() { var a = live(); if (a) burst(a, a.currentTime + 0.01, 0.06, 0.35, 'bandpass', 3800, 4); }
  function sfxHurt() { var a = live(); if (!a) return; var t = a.currentTime + 0.01; osc(a, t, 0.16, 0.25, 'square', 240, 110); }
  function sfxDie() { var a = live(); if (!a) return; var t = a.currentTime + 0.05; burst(a, t, 1.8, 1.0, 'lowpass', 380); osc(a, t, 1.2, 0.8, 'sine', 70, 25); }
  function sfxKnock() { var a = live(); if (!a) return; var t = a.currentTime + 0.01; burst(a, t, 0.18, 0.6, 'lowpass', 600); osc(a, t, 0.2, 0.5, 'sine', 110, 60); }
  function sfxFall() { var a = live(); if (a) osc(a, a.currentTime + 0.01, 1.1, 0.16, 'sawtooth', 900, 160); }
  function sfxCrash() { var a = live(); if (!a) return; var t = a.currentTime + 0.01; burst(a, t, 2.2, 1.0, 'lowpass', 300); osc(a, t, 1.6, 0.9, 'sine', 60, 20); }
  function sfxPark() { var a = live(); if (a) osc(a, a.currentTime + 0.01, 0.5, 0.18, 'sine', 180, 320); }
  function sfxCrumble() { var a = live(); if (!a) return; var t = a.currentTime + 0.01; for (var i = 0; i < 5; i++) burst(a, t + i * 0.07, 0.25, 0.5, 'bandpass', 500 + rand() * 600, 1.5); }
  function sfxTick() { var a = live(); if (a) burst(a, a.currentTime + 0.01, 0.08, 0.6, 'bandpass', 2400, 0.8); }
  function sfxFanfare() { var a = live(); if (!a) return; var t = a.currentTime + 0.01; [392, 523, 659, 784, 1047].forEach(function (f, i) { osc(a, t + i * 0.1, i === 4 ? 0.5 : 0.18, 0.22, 'triangle', f, f); }); }

  // ---------- the loop ----------
  var lastT = now();
  function frame() {
    requestAnimationFrame(frame);     // first: a slip in one frame must not stop the game
    var t = now(), dt = Math.min(0.05, t - lastT);
    lastT = t;
    layout(false);
    tick(t, dt);
    if (bannerUntil && t > bannerUntil) { $('plBanner').hidden = true; bannerUntil = 0; }
    draw(t);
    drawPanel(t);
    bar();
    sendState(false);
  }
  var barPhase = null;
  function bar() {
    if (barPhase === phase) return;
    barPhase = phase;
    var on = phase === 'count' || phase === 'run' || phase === 'break', b = $('plStart');
    b.textContent = on ? '■ ' + _('Стоп') : '▶ ' + (phase === 'done' ? _('Ещё раз') : _('Старт'));
    b.title = on ? _('Остановить бой (клавиша Esc)') : _('Клавиша Enter');
    b.classList.toggle('primary', !on);
    b.classList.toggle('pl-stop', on);
    $('plRestart').hidden = phase === 'lobby';
  }

  // ---------- controls ----------
  $('plRounds').value = String(cfg.rounds);
  $('plGrav').value = cfg.grav;
  $('plHint').value = cfg.hint;
  $('plRounds').onchange = function () { cfg.rounds = +this.value; save(); this.blur(); };
  $('plGrav').onchange = function () { cfg.grav = this.value; save(); this.blur(); };
  $('plHint').onchange = function () { cfg.hint = this.value; save(); this.blur(); };
  function soundBtn() { $('plSound').textContent = cfg.sound ? '🔊' : '🔇'; }
  soundBtn();
  $('plSound').onclick = function () { cfg.sound = !cfg.sound; save(); soundBtn(); if (cfg.sound) audio(); this.blur(); };
  $('plStart').onclick = function () { this.blur(); if (phase === 'count' || phase === 'run' || phase === 'break') stop(); else start(); };
  $('plRestart').onclick = function () { this.blur(); restart(); };
  $('plFull').onclick = function () {
    this.blur();
    if (document.fullscreenElement) document.exitFullscreen(); else document.documentElement.requestFullscreen().catch(function () { /* ignore */ });
  };
  $('plResults').onclick = function (e) { if (e.target.closest('[data-act="again"]')) start(); };
  document.addEventListener('pointerdown', function () { audio(); }, { once: true });
  document.addEventListener('keydown', function (e) {
    if (e.target.tagName === 'SELECT' || e.target.tagName === 'INPUT') return;
    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); if (phase === 'lobby' || phase === 'done') start(); }
    else if (e.code === 'KeyR') { if (phase !== 'lobby') restart(); }
    else if (e.key === 'Escape') stop();
  });
  window.addEventListener('resize', function () { layout(true); });

  fetch('/api/live/join').then(function (r) { return r.json(); }).then(function (j) {
    $('plQr').src = j.qr; $('plUrl').textContent = j.url;
  }).catch(function () { /* the QR is a convenience */ });

  // for tests: what is going on (read-only)
  window.__planets = function () {
    return { phase: phase, round: round, A: A, R: R, W: W, H: H,
             planets: planets.map(function (pl) {
               return { cx: pl.cx, cy: pl.cy, slot: pl.slot, craters: pl.craters.map(function (c) { return [c.x, c.y, c.r, c.n]; }) };
             }),
             slowAt: function (pi, x, y) { return slowness({ pi: pi, x: x, y: y }); },
             hit: function (pi, x, y) { var pl = planets[pi]; addCrater(pl, [x, y, Math.max(0, dome(pl, x, y))], false); },
             tanks: Object.keys(tanks).map(function (k) {
               var t = tanks[k];
               return { slot: t.slot, x: t.x, y: t.y, z: t.z, hp: t.hp, alive: t.alive, az: t.az / DEG, el: t.el / DEG,
                        aiming: t.aiming, charge: t.charge, rocks: t.rocks, dir: t.dir / DEG,
                        mark: t.sol ? t.sol.T.slice() : null, miss: t.sol ? t.sol.miss : null, v: t.sol ? t.sol.v : null };
             }),
             shells: shells.map(function (b) { return b.p.slice(); }), frags: frags.length,
             rocks: rocks.map(function (rk) { return { p: rk.p.slice(), v: rk.v.slice(), r: rk.r, state: rk.state, knocked: !!rk.knocked }; }),
             rock: function (x, y, z, vx, vy, r, knocked) {   // a test: an asteroid flying by just so (already knocked)
               var rk = { p: [x, y, z], v: [vx, vy, 0], owner: -1, age: 0, trail: [], state: 'pass', r: r, k: ROCK_K * Math.pow(r / ROCK_R, 3),
                          knocked: !!knocked,
                          spin: 0, spinV: 0.3, parkAt: 0, shape: [1, 0.9, 1, 0.95, 1, 0.9, 1, 0.95, 1, 0.9] };
               rk.rock = rk; rocks.push(rk);
             },
             players: fighters.map(function (s) { var p = players[s]; return { slot: s, name: p.name, wins: p.wins, dmg: p.dmg, hits: p.hits, shots: p.shots }; }) };
  };

  layout(true);
  toLobby();
  connect();
  requestAnimationFrame(frame);
})();
