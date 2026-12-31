/* Охота: a game for the TV. The phones (the Cat RaOke app, 2.0+) are guns: the top edge is the barrel, a tap or a
   volume key fires. The server turns each phone's orientation into a point of this page's field ("aim", "shot":
   0…1 of its width and height; karaoke/live/hunt.py). A gun holds MAG shots; a reload is turning the phone's back
   camera to the TV: it sees the stickers on the four ammo crates in the corners, which calibrates the aim anew
   ("gun_cal"). So the stickers are drawn above everything, never move and are never covered.
   Flying fish leap out of the pond in waves; whoever hits one first scores. Rounds get faster. The most points
   wins. The cat (the logo's) waits through the countdown and after each wave pops up out of the grass: with the
   skeleton of the fish it ate, or with an empty dashed fish (pictures: branding/make_hunt_assets.py).
   This page sends its state ("hunt": phase, where the stickers are, each gun's ammo and score) to the phones. */
(function () {
  'use strict';

  function $(id) { return document.getElementById(id); }
  function clamp(x, a, b) { return Math.max(a, Math.min(b, x)); }
  function now() { return performance.now() / 1000; }
  function esc(s) {
    return String(s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; });
  }
  function put(el, html) { if (el._h !== html) { el._h = html; el.innerHTML = html; } }
  var rand = Math.random;

  // ---------- settings (this screen) ----------
  var LS_KEY = 'karaoke.hunt';
  var LEVELS = { easy: [0.75, 9], normal: [1, 7], hard: [1.3, 5.5] };   // the fish's speed, seconds before one gets away
  // the stickers' size, a share of the field's height: the camera needs ~6 of its pixels a cell, so a small TV or a far
  // sofa needs the large ones (measured with the tests' virtual camera: large — a 43" TV from 3 m, a 55" from 3.5 m;
  // medium — a 55" from 2.6 m, a 65" from 4 m; small — a 55" from 2.6 m in good light)
  var CRATES = { big: 0.17, mid: 0.13, small: 0.11 };
  var cfg = { level: 'normal', rounds: 3, sound: true, crates: 'big' };
  try {
    var saved = JSON.parse(localStorage.getItem(LS_KEY) || 'null');
    if (saved) for (var key in saved) if (key in cfg) cfg[key] = saved[key];
  } catch (e) { /* ignore */ }
  if (!LEVELS[cfg.level]) cfg.level = 'normal';
  if ([3, 5, 7].indexOf(+cfg.rounds) < 0) cfg.rounds = 3;
  if (!CRATES[cfg.crates]) cfg.crates = 'big';
  function save() { try { localStorage.setItem(LS_KEY, JSON.stringify(cfg)); } catch (e) { /* ignore */ } }

  var MAG = 3;                 // shots in a magazine
  var WAVES = 5;               // waves of fish in a round
  var HIT = 1.6;               // a hit: within this many fish radii (the aim is never exact: the hand moves)
  var NEAR = 4;                // a near miss within this many: the aim corrects itself a little toward the fish …
  var GAIN = 0.2;              // … by this share of the miss
  var STICKERS = JSON.parse(document.body.dataset.stickers || '[]');
  var SID = Math.random().toString(36).slice(2, 10);

  // the pictures: the fish's frames (fins up, level, down; hit), the cat three ways, three clumps of reeds
  var ART = {}, artLeft = 0;
  ['fish_0', 'fish_1', 'fish_2', 'fish_3', 'cat_wait', 'cat_hit', 'cat_miss', 'reeds_0', 'reeds_1', 'reeds_2'].forEach(function (n) {
    var im = new Image();
    artLeft++;
    im.onload = im.onerror = function () { if (--artLeft === 0 && W) drawScene(); };   // the reeds are scenery
    im.src = '/static/hunt/' + n + '.png?v=2';   // a new picture: a new number
    ART[n] = im;
  });
  function ready(im) { return !!im && im.complete && im.naturalWidth > 0; }
  var tints = {};
  function tinted(name, hue) {   // a frame in another colour (made once): the fish are not all alike
    var im = ART[name];
    if (!hue || !ready(im)) return im;
    var k = name + hue;
    if (!tints[k]) {
      var c = document.createElement('canvas');
      c.width = im.naturalWidth; c.height = im.naturalHeight;
      var x = c.getContext('2d');
      x.filter = 'hue-rotate(' + hue + 'deg)';
      x.drawImage(im, 0, 0);
      tints[k] = c;
    }
    return tints[k];
  }
  function size(im) { return { w: im.naturalWidth || im.width, h: im.naturalHeight || im.height }; }

  // ---------- state ----------
  var phase = 'lobby';                                  // lobby → count → run → done
  var players = {};                                     // by slot: every phone seen
  var hunters = [];                                     // slots in the hunt
  var round = 0, wave = 0, waveSize = 2, nextWaveAt = Infinity, nextRoundAt = Infinity, waveOut = false;
  var waveHits = 0, waveAway = 0, spawnAt = [];   // spawnAt: when the wave's fish still to come leap out
  var goT = 0, bannerUntil = 0, lastCount = null;
  var birds = [], parts = [], flashes = [], cat = null;

  function OneEuro(minCut, beta) { this.minCut = minCut; this.beta = beta; this.x = null; this.dx = 0; this.t = 0; }
  OneEuro.prototype.f = function (x, t) {  // the pointer filter: steady when still, quick when moved
    if (this.x == null || t - this.t > 0.5) { this.x = x; this.dx = 0; this.t = t; return x; }
    var dt = Math.max(1e-3, t - this.t);
    this.t = t;
    function a(cut) { var r = 2 * Math.PI * cut * dt; return r / (r + 1); }
    this.dx += a(1.0) * ((x - this.x) / dt - this.dx);
    this.x += a(this.minCut + this.beta * Math.abs(this.dx)) * (x - this.x);
    return this.x;
  };
  function newPlayer(slot) {
    return { slot: slot, name: '', color: '#ffffff', connected: false, gun: false, cal: false,
             ammo: MAG, score: 0, hits: 0, shots: 0, ax: null, ay: null, aimAt: -1e9,
             fx: new OneEuro(1.0, 6), fy: new OneEuro(1.0, 6), off: { x: 0, y: 0 }, note: '', noteUntil: 0 };
  }
  function connectedList() {
    return Object.keys(players).map(function (k) { return players[k]; })
      .filter(function (p) { return p.connected; }).sort(function (a, b) { return a.slot - b.slot; });
  }
  function hunterList() { return hunters.map(function (s) { return players[s]; }).filter(Boolean); }
  function shown() { return phase === 'lobby' ? connectedList().filter(function (p) { return p.gun; }) : hunterList(); }
  function note(p, text, secs) { p.note = text; p.noteUntil = now() + secs; }
  function standings() {
    return hunterList().slice().sort(function (a, b) { return b.score - a.score || b.hits - a.hits || a.shots - b.shots; });
  }

  // ---------- the field, the crates and their stickers ----------
  var field = $('huField'), cv = $('huCanvas'), g = cv.getContext('2d'), top = $('huTop'), gt = top.getContext('2d');
  var W = 0, H = 0, K = 1;
  var marks = {}, crates = [], scene = null, front = null, lip = null, crateLayer = null, skyTop = 0, grassY = 0, edgeL = 0;
  var POND = { x: 0, y: 0, rx: 0, ry: 0 };
  function layout(force) {
    var r = field.getBoundingClientRect();
    if (!r.width || !r.height) return;
    var k = window.devicePixelRatio || 1;
    if (!force && r.width === W && r.height === H && k === K) return;
    W = r.width; H = r.height; K = k;
    cv.width = top.width = Math.round(W * K);
    cv.height = top.height = Math.round(H * K);
    // the stickers: whole device pixels a cell (sharp edges for the camera), on white paper a cell wide
    var cell = Math.max(4, Math.floor(CRATES[cfg.crates] * top.height / 5)), side = cell * 5, paper = cell * 7;
    var pad = Math.round(0.03 * top.height);
    marks = {}; crates = [];
    [[0, 0], [1, 0], [1, 1], [0, 1]].forEach(function (c, i) {
      var px = c[0] ? top.width - pad - paper : pad, py = c[1] ? top.height - pad - paper : pad;
      var x0 = px + cell, y0 = py + cell;
      marks[i] = [[x0, y0], [x0 + side, y0], [x0 + side, y0 + side], [x0, y0 + side]].map(function (p) {
        return [Math.round(p[0] / top.width * 1e5) / 1e5, Math.round(p[1] / top.height * 1e5) / 1e5];
      });
      crates.push({ i: i, px: px, py: py, cell: cell, paper: paper, up: !c[1], right: !!c[0] });
    });
    edgeL = (pad + paper) / K;                                  // the crates' width (CSS px)
    skyTop = (pad + paper) / K;
    grassY = H * 0.7;
    POND = { x: W * 0.5, y: H * 0.75, rx: W * 0.33, ry: H * 0.055 };
    drawScene();
    drawCrates();
    var panel = $('huPlayers');
    panel.style.left = (edgeL + W * 0.01) + 'px';
    panel.style.right = (edgeL + W * 0.01) + 'px';
    sendState(true);
  }

  function seeded(s) { return function () { s = (s * 16807) % 2147483647; return (s - 1) / 2147483646; }; }
  function drawScene() {   // the sky, the hills, the field: once a layout
    scene = document.createElement('canvas'); scene.width = cv.width; scene.height = cv.height;
    var c = scene.getContext('2d'), w = scene.width, h = scene.height, r = seeded(7), i;
    var sky = c.createLinearGradient(0, 0, 0, h * 0.66);
    sky.addColorStop(0, '#5bb8f0'); sky.addColorStop(1, '#cdeeff');
    c.fillStyle = sky; c.fillRect(0, 0, w, h);
    var sun = c.createRadialGradient(w * 0.62, h * 0.16, 0, w * 0.62, h * 0.16, h * 0.16);
    sun.addColorStop(0, 'rgba(255,250,210,1)'); sun.addColorStop(0.35, 'rgba(255,240,170,.9)'); sun.addColorStop(1, 'rgba(255,240,170,0)');
    c.fillStyle = sun; c.fillRect(0, 0, w, h * 0.4);
    c.fillStyle = 'rgba(255,255,255,.85)';
    for (i = 0; i < 6; i++) {   // clouds
      var cx = w * (0.15 + r() * 0.7), cy = h * (0.12 + r() * 0.3), s = h * (0.03 + r() * 0.03);
      for (var j = 0; j < 5; j++) { c.beginPath(); c.ellipse(cx + (j - 2) * s * 1.1, cy + (j % 2) * s * 0.3, s * 1.3, s * 0.8, 0, 0, 7); c.fill(); }
    }
    function hills(y, amp, col, seed) {
      var rr = seeded(seed); c.fillStyle = col; c.beginPath(); c.moveTo(0, h);
      for (var x = 0; x <= w + 40; x += w / 12) c.lineTo(x, y - amp * (0.4 + rr() * 0.6));
      c.lineTo(w, h); c.closePath(); c.fill();
    }
    hills(h * 0.62, h * 0.08, '#8fbf9f', 3);
    hills(h * 0.66, h * 0.05, '#4f9a55', 5);
    var grass = c.createLinearGradient(0, h * 0.66, 0, h);
    grass.addColorStop(0, '#5fae45'); grass.addColorStop(1, '#3a7f2b');
    c.fillStyle = grass; c.fillRect(0, h * 0.68, w, h);
    // the pond the fish leap out of
    var px = POND.x * K, py = POND.y * K, rx = POND.rx * K, ry = POND.ry * K;
    c.fillStyle = '#3d7a2a'; c.beginPath(); c.ellipse(px, py + ry * 0.12, rx * 1.03, ry * 1.25, 0, 0, 7); c.fill();   // the bank
    var water = c.createLinearGradient(0, py - ry, 0, py + ry);
    water.addColorStop(0, '#8fd0f2'); water.addColorStop(1, '#2f7fbf');
    c.fillStyle = water; c.beginPath(); c.ellipse(px, py, rx, ry, 0, 0, 7); c.fill();
    c.strokeStyle = 'rgba(255,255,255,.6)'; c.lineWidth = Math.max(2, h * 0.003); c.lineCap = 'round';
    for (i = 0; i < 8; i++) {   // ripples
      var lx = px + (r() - 0.5) * rx * 1.4, ly = py + (r() - 0.5) * ry, lw = rx * (0.04 + r() * 0.08);
      c.beginPath(); c.moveTo(lx - lw, ly); c.lineTo(lx + lw, ly); c.stroke();
    }
    function reeds(n, x, base, k) {   // a clump standing at x on base (its size: k of the field's height per 422 px)
      var im = ART['reeds_' + n];
      if (!ready(im)) return;
      var hh = im.naturalHeight / 422 * k * h, ww = hh * im.naturalWidth / im.naturalHeight;
      c.drawImage(im, x - ww / 2, base - hh, ww, hh);
    }
    reeds(2, px - rx * 0.55, py - ry * 0.55, 0.15);      // the far bank: small
    reeds(1, px + rx * 0.3, py - ry * 0.6, 0.15);
    reeds(0, px - rx * 0.98, py + ry * 0.7, 0.27);       // the ends: big
    reeds(2, px - rx * 0.78, py + ry * 0.9, 0.24);
    reeds(1, px + rx * 0.97, py + ry * 0.7, 0.26);
    reeds(0, px + rx * 0.82, py + ry * 1.0, 0.2);
    // the front grass: the fish fall behind it, the cat rises from behind it
    front = document.createElement('canvas'); front.width = w; front.height = h;
    var f = front.getContext('2d');
    for (i = 0; i < 520; i++) {
      var x = r() * w, base = h * (0.84 + r() * 0.16), tall = h * (0.08 + r() * 0.12), lean = (r() - 0.5) * tall * 0.5;
      f.strokeStyle = ['#2f6f22', '#3f8a2e', '#4e9c36', '#2a5f1d'][i % 4];
      f.lineWidth = Math.max(2, h * (0.004 + r() * 0.004));
      f.beginPath(); f.moveTo(x, base); f.quadraticCurveTo(x + lean * 0.3, base - tall * 0.6, x + lean, base - tall); f.stroke();
    }
    f.fillStyle = '#2f6f22'; f.fillRect(0, h * 0.95, w, h);
    // the lip: short grass at the very bottom, in front of the cat (it hides where the picture is cut off)
    lip = document.createElement('canvas'); lip.width = w; lip.height = h;
    var l = lip.getContext('2d');
    l.fillStyle = '#2f6f22'; l.fillRect(0, h * 0.93, w, h);
    for (i = 0; i < 360; i++) {
      var lx = r() * w, lb = h * (0.95 + r() * 0.05), lt = h * (0.03 + r() * 0.05), ll = (r() - 0.5) * lt * 0.6;
      l.strokeStyle = ['#2f6f22', '#3f8a2e', '#4e9c36', '#2a5f1d'][i % 4];
      l.lineWidth = Math.max(2, h * (0.004 + r() * 0.003));
      l.beginPath(); l.moveTo(lx, lb); l.quadraticCurveTo(lx + ll * 0.3, lb - lt * 0.6, lx + ll, lb - lt); l.stroke();
    }
  }
  function drawCrates() {   // the ammo crates and their stickers: on top of everything
    crateLayer = document.createElement('canvas'); crateLayer.width = top.width; crateLayer.height = top.height;
    var c = crateLayer.getContext('2d');
    crates.forEach(function (k) {
      var m = k.cell * 0.6, x = k.px - m, y = k.py - m, s = k.paper + 2 * m;   // the wood: only for looks
      if (k.up) {   // dropped by parachute: lines up out of the picture
        c.strokeStyle = 'rgba(80,60,40,.8)'; c.lineWidth = Math.max(2, k.cell * 0.15);
        c.beginPath(); c.moveTo(x + s * 0.1, y); c.lineTo(x + s * 0.35, 0); c.moveTo(x + s * 0.9, y); c.lineTo(x + s * 0.65, 0); c.stroke();
      }
      c.fillStyle = '#9b6a3a'; c.fillRect(x, y, s, s);                       // the crate
      c.strokeStyle = '#6e4622'; c.lineWidth = Math.max(2, k.cell * 0.25); c.strokeRect(x + c.lineWidth / 2, y + c.lineWidth / 2, s - c.lineWidth, s - c.lineWidth);
      c.fillStyle = '#ffffff'; c.fillRect(k.px, k.py, k.paper, k.paper);    // the sticker: white paper …
      var grid = STICKERS[k.i] || [];
      c.fillStyle = '#000000';
      grid.forEach(function (row, rr) {                                      // … and its cells
        row.forEach(function (v, cc) { if (v) c.fillRect(k.px + (cc + 1) * k.cell, k.py + (rr + 1) * k.cell, k.cell, k.cell); });
      });
    });
  }

  // ---------- the fish ----------
  function speedK() { return LEVELS[cfg.level][0] * (1 + 0.12 * Math.max(0, round - 1)); }
  function flyTime() { return Math.max(3.5, LEVELS[cfg.level][1] * (1 - 0.06 * Math.max(0, round - 1))); }
  function spawn(practice) {
    var dir = rand() < 0.5 ? -1 : 1, ang = (45 + rand() * 40) * Math.PI / 180;
    var sp = H * 0.3 * (practice ? 0.6 : speedK()) * (0.85 + rand() * 0.3);
    var x = POND.x + (rand() - 0.5) * POND.rx * 1.3, y = POND.y;      // out of the pond
    birds.push({ x: x, y: y, vx: Math.cos(ang) * sp * dir, vy: -Math.sin(ang) * sp, sp: sp,
                 r: H * 0.042, t0: now(), turnAt: now() + 0.8 + rand(), state: 'fly', flap: rand() * 4,
                 hue: [0, 0, 40, -50][Math.floor(rand() * 4)], by: 0, hitAt: 0, rot: 0, practice: !!practice });
    splash(x, y);
  }
  function moveBirds(dt, t) {
    birds.forEach(function (b) {
      if (b.state === 'fly') {
        if (t >= b.turnAt) {   // a new heading now and then
          var a = Math.atan2(b.vy, b.vx) + (rand() - 0.5) * 1.6;
          b.vx = Math.cos(a) * b.sp; b.vy = Math.sin(a) * b.sp; b.turnAt = t + 0.6 + rand() * 1.2;
        }
        b.x += b.vx * dt; b.y += b.vy * dt;
        var inCrates = b.y < skyTop + b.r || b.y > H - skyTop - b.r;
        var lo = (inCrates ? edgeL : 0) + b.r, hi = W - (inCrates ? edgeL : 0) - b.r;
        if (b.x < lo) { b.x = lo; b.vx = Math.abs(b.vx); }
        if (b.x > hi) { b.x = hi; b.vx = -Math.abs(b.vx); }
        if (b.y < b.r + H * 0.03) { b.y = b.r + H * 0.03; b.vy = Math.abs(b.vy); }
        if (t - b.t0 > 1.2 && b.y > grassY - b.r) { b.vy = -Math.abs(b.vy); }
        if (!b.practice && t - b.t0 > flyTime()) { b.state = 'away'; b.vx *= 0.25; b.vy = -b.sp * 1.3; }
        if (b.practice && t - b.t0 > 12) { b.state = 'away'; b.vy = -b.sp * 1.3; }
      } else if (b.state === 'away') {
        b.x += b.vx * dt; b.y += b.vy * dt;
        if (b.y < -3 * b.r) { b.gone = true; if (!b.practice) waveAway++; }
      } else if (b.state === 'hit') {
        if (t - b.hitAt > 0.35) { b.state = 'fall'; b.vy = 0; sfxFall(); }
      } else if (b.state === 'fall') {
        b.vy += H * 2.2 * dt; b.y += b.vy * dt; b.rot += 9 * dt;
        var inPond = Math.abs(b.x - POND.x) < POND.rx * 0.9 && b.y > POND.y;
        if (inPond || b.y > H * 0.9) { b.gone = true; if (inPond) splash(b.x, POND.y); }
      }
      b.flap += dt * (b.state === 'fly' || b.state === 'away' ? 12 : 0);
    });
    birds = birds.filter(function (b) { return !b.gone; });
  }
  function splash(x, y) {   // drops out of the pond
    for (var i = 0; i < 9; i++) {
      parts.push({ x: x + (rand() - 0.5) * H * 0.04, y: y, vx: (rand() - 0.5) * H * 0.35, vy: -H * (0.25 + rand() * 0.35),
                   t: now(), life: 0.7, kind: 'd' });
    }
    sfxSplash();
  }
  var FLAP = [0, 1, 2, 1];
  function drawBird(b) {   // a flying fish: the fins flap through three frames; hit — the fourth, ×_×
    var hurt = b.state === 'hit' || b.state === 'fall';
    var name = 'fish_' + (hurt ? 3 : FLAP[Math.floor(b.flap) % 4]);
    if (!ready(ART[name])) return;
    var im = tinted(name, b.hue), sz = size(im), w = b.r * 3.6, h = w * sz.h / sz.w, face = b.vx < 0 ? -1 : 1;
    g.save(); g.translate(b.x, b.y);
    if (b.state === 'fall') g.rotate(b.rot);
    else g.rotate(clamp(Math.atan2(b.vy, Math.abs(b.vx)), -0.7, 0.7) * 0.6 * face);   // the nose along the flight
    g.scale(face, 1);
    g.drawImage(im, -w / 2, -h / 2, w, h);
    g.restore();
  }

  // ---------- the cat (the logo's) ----------
  function drawWaiting() {   // the countdown: sits on the grass and waits
    var im = ART.cat_wait;
    if (phase !== 'count' || !ready(im)) return;
    var h = H * 0.36, w = h * im.naturalWidth / im.naturalHeight;
    g.drawImage(im, W * 0.27 - w / 2, H * 0.985 - h, w, h);
  }
  function drawCat(t) {   // after a wave: pops up from behind the grass, holding what is left of the fish
    if (!cat) return;
    var a = t - cat.t, d = 1.8;
    if (a > d) { cat = null; return; }
    var im = cat.laugh ? ART.cat_miss : ART.cat_hit;
    if (!ready(im)) return;
    var up = Math.sin(Math.min(1, a / 0.3) * Math.PI / 2) * (a > d - 0.3 ? (d - a) / 0.3 : 1);
    var h = H * 0.46, w = h * im.naturalWidth / im.naturalHeight, x = W * cat.side, y = H - up * H * 0.52;   // the fish clear of the grass
    var left = cat.side < 0.5;                     // the fish's side faces out: the bubble goes toward the middle
    g.save(); g.translate(x, y);
    if (left) g.scale(-1, 1);
    g.drawImage(im, -w / 2, 0, w, h);
    g.restore();
    var s = H * 0.08, bx = x + (left ? 1 : -1) * w * 0.55, by = y + h * 0.1;
    g.font = '900 ' + Math.round(s * 0.55) + 'px system-ui, sans-serif'; g.textAlign = 'center'; g.textBaseline = 'middle';
    var tw = g.measureText(cat.text).width + s * 0.6;
    g.fillStyle = 'rgba(255,255,255,.95)'; g.strokeStyle = '#12141a'; g.lineWidth = Math.max(2, s * 0.06);
    g.beginPath(); g.ellipse(bx, by, tw / 2 + s * 0.2, s * 0.55, 0, 0, 7); g.fill(); g.stroke();
    g.fillStyle = cat.laugh ? '#d43a5a' : '#2a8a3a'; g.fillText(cat.text, bx, by);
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
      noise = a.createBuffer(1, Math.round(a.sampleRate * 0.6), a.sampleRate);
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
  function sfxShot() { var a = live(); if (!a) return; var t = a.currentTime + 0.01; burst(a, t, 0.35, 0.9, 'lowpass', 1800); osc(a, t, 0.18, 0.7, 'sine', 120, 40); }
  function sfxEmpty() { var a = live(); if (!a) return; burst(a, a.currentTime + 0.01, 0.04, 0.4, 'highpass', 3000); }
  function sfxReload() { var a = live(); if (!a) return; var t = a.currentTime + 0.01; burst(a, t, 0.06, 0.7, 'bandpass', 2600, 3); burst(a, t + 0.14, 0.07, 0.8, 'bandpass', 1900, 3); }
  function sfxSplash() {   // a fish out of (or back into) the water: a plop and a bloop
    var a = live(); if (!a) return; var t = a.currentTime + 0.01, p = 0.85 + rand() * 0.3;
    burst(a, t, 0.18, 0.35, 'bandpass', 1100 * p, 1.2); osc(a, t + 0.02, 0.09, 0.25, 'sine', 280 * p, 900 * p);
  }
  function sfxHit() { var a = live(); if (!a) return; var t = a.currentTime + 0.01; osc(a, t, 0.14, 0.35, 'triangle', 950, 260); burst(a, t, 0.12, 0.5, 'lowpass', 600); }
  function meow(a, t, happy) {   // a sawtooth through a moving formant: "mi-a-u"
    var o = a.createOscillator(), f = a.createBiquadFilter(), gn = a.createGain(), d = 0.6;
    o.type = 'sawtooth';
    o.frequency.setValueAtTime(happy ? 560 : 660, t);
    o.frequency.linearRampToValueAtTime(happy ? 780 : 610, t + d * 0.35);
    o.frequency.linearRampToValueAtTime(happy ? 650 : 400, t + d);
    f.type = 'bandpass'; f.Q.value = 3;
    f.frequency.setValueAtTime(900, t); f.frequency.linearRampToValueAtTime(1900, t + d * 0.4); f.frequency.linearRampToValueAtTime(1000, t + d);
    gn.gain.setValueAtTime(0, t); gn.gain.linearRampToValueAtTime(0.4, t + 0.05); gn.gain.setValueAtTime(0.4, t + d * 0.6);
    gn.gain.exponentialRampToValueAtTime(0.001, t + d);
    o.connect(f); f.connect(gn); gn.connect(master); o.start(t); o.stop(t + d + 0.02);
  }
  function sfxFall() { var a = live(); if (a) osc(a, a.currentTime + 0.01, 0.8, 0.12, 'sine', 1300, 280); }
  function sfxLaugh() { var a = live(); if (a) meow(a, a.currentTime + 0.01, false); }    // the cat: "missed…"
  function sfxCheer() {                                                                   // the cat: "got it!"
    var a = live(); if (!a) return; var t = a.currentTime + 0.01;
    meow(a, t, true); [523, 659, 784].forEach(function (f, i) { osc(a, t + 0.5 + i * 0.09, 0.22, 0.15, 'triangle', f, f); });
  }
  function sfxFanfare() { var a = live(); if (!a) return; var t = a.currentTime + 0.01; [392, 523, 659, 784, 1047].forEach(function (f, i) { osc(a, t + i * 0.1, i === 4 ? 0.5 : 0.18, 0.22, 'triangle', f, f); }); }
  function sfxTick() { var a = live(); if (a) burst(a, a.currentTime + 0.01, 0.08, 0.6, 'bandpass', 2400, 0.8); }

  // ---------- the game ----------
  function banner(text, secs) { var b = $('huBanner'); b.textContent = text; b.hidden = false; bannerUntil = now() + secs; }
  function toLobby() {
    phase = 'lobby'; birds = []; spawnAt = []; cat = null; round = 0; nextWaveAt = nextRoundAt = Infinity;
    $('huLobby').hidden = false; $('huResults').hidden = true; $('huCount').hidden = true;
    sendState(true);
  }
  function start() {
    var ps = connectedList().filter(function (p) { return p.gun; });
    if (!ps.length) { banner(_('Нет ни одного ружья: подключите телефон (приложение 2.0)'), 2.5); return; }
    audio();
    hunters = ps.map(function (p) { return p.slot; });
    waveSize = clamp(ps.length, 2, 4);
    ps.forEach(function (p) { p.score = 0; p.hits = 0; p.shots = 0; p.ammo = MAG; });
    birds = []; spawnAt = []; cat = null; round = 0; nextWaveAt = nextRoundAt = Infinity;
    phase = 'count'; goT = now() + 3; lastCount = null;
    $('huLobby').hidden = true; $('huResults').hidden = true; $('huCount').hidden = false;
    sendState(true);
  }
  function stop() { if (phase !== 'lobby') toLobby(); }
  function restart() { if (phase !== 'lobby') toLobby(); start(); }
  function startRound(t) {
    round++; wave = 0;
    banner(_('Раунд {n}', { n: round }), 1.6);
    sfxFanfare();
    nextWaveAt = t + 2.0;
  }
  function spawnWave(t) {
    waveHits = 0; waveAway = 0; waveOut = true;
    spawnAt = [];
    for (var i = 0; i < waveSize; i++) spawnAt.push(t + i * 0.35);   // one after another; the wave lasts until the last is gone
    nextWaveAt = Infinity;
  }
  function finish() {
    phase = 'done'; birds = []; spawnAt = []; cat = null;
    var rows = standings().map(function (p, k) {
      return '<tr><td>' + (['🥇', '🥈', '🥉'][k] || (k + 1)) + '</td>' +
             '<td><span class="dot" style="background:' + esc(p.color) + '"></span>' + esc(p.name) + '</td>' +
             '<td class="t"><b>' + p.score + '</b></td>' +
             '<td class="t">' + _('рыб: {n}', { n: p.hits }) + '</td>' +
             '<td class="t">' + _('меткость {n}%', { n: p.shots ? Math.round(100 * p.hits / p.shots) : 0 }) + '</td></tr>';
    }).join('');
    put($('huResults'), '<div class="hu-card hu-res"><h2>🏆 ' + esc(_('Охота окончена')) + '</h2><table>' + rows + '</table>' +
        '<button class="btn primary" data-act="again" type="button">▶ ' + esc(_('Ещё раз')) + '</button></div>');
    $('huResults').hidden = false;
    sfxFanfare();
    sendState(true);
  }
  function tick(t, dt) {
    if (phase === 'count') {
      var left = goT - t, n = Math.ceil(left);
      if (left <= 0) {
        phase = 'run'; $('huCount').hidden = true; lastCount = null;
        startRound(t);
        sendState(true);
      } else if (n !== lastCount) { lastCount = n; put($('huCount'), String(n)); sfxTick(); }
    }
    if (phase === 'lobby' && !birds.length) spawn(true);          // a fish to warm up on
    if (phase === 'run') {
      if (t >= nextWaveAt) spawnWave(t);
      while (spawnAt.length && t >= spawnAt[0]) { spawnAt.shift(); spawn(false); }
      if (waveOut && !spawnAt.length && !birds.length && !cat && nextWaveAt === Infinity) {   // the wave is over: the cat has its say
        waveOut = false; wave++;
        cat = { t: t, laugh: waveAway > 0, text: waveAway ? _('Я голодный!') : _('Вкусно!'), side: rand() < 0.5 ? 0.28 : 0.72 };
        if (waveAway > 0) sfxLaugh(); else sfxCheer();
        if (wave >= WAVES) { if (round >= +cfg.rounds) nextRoundAt = t + 1.8; else nextRoundAt = t + 2.2; }
        else nextWaveAt = t + 2.0;
      }
      if (t >= nextRoundAt) {
        nextRoundAt = Infinity;
        if (round >= +cfg.rounds) finish(); else startRound(t);
      }
    }
    moveBirds(dt, t);
  }

  // ---------- the guns ----------
  function aimAt(p, x, y, t) {   // a point from the server → the crosshair (filtered, with the player's correction)
    p.ax = p.fx.f(x, t); p.ay = p.fy.f(y, t); p.aimAt = t;
    return { x: (p.ax + p.off.x) * W, y: (p.ay + p.off.y) * H };
  }
  function onAim(m) {
    var p = players[m.slot];
    if (!p) return;
    if (m.x == null || m.y == null) { p.ax = null; return; }
    aimAt(p, m.x, m.y, now());
  }
  function onShot(m) {
    var p = players[m.slot], t = now();
    if (!p || phase === 'count' || phase === 'done') return;
    if (phase === 'run' && hunters.indexOf(p.slot) < 0) return;
    if (m.x == null || m.y == null) { note(p, _('перезарядка: камерой к телевизору'), 2.5); sfxEmpty(); return; }
    if (p.ammo <= 0) { note(p, _('пусто — перезарядитесь'), 2); sfxEmpty(); sendState(true); return; }
    p.ammo--; p.shots++;
    var pt = aimAt(p, m.x, m.y, t);
    sfxShot();
    flashes.push({ x: pt.x, y: pt.y, t: t, color: p.color });
    var best = null, bd = Infinity;
    birds.forEach(function (b) {
      if (b.state !== 'fly' && b.state !== 'away') return;
      var d = Math.hypot(b.x - pt.x, b.y - pt.y);
      if (d < bd) { bd = d; best = b; }
    });
    if (best && bd < best.r * NEAR) {   // the hand moved since the reload: the aim drifts toward what it nearly hit
      p.off.x = clamp(p.off.x + GAIN * (best.x - pt.x) / W, -0.12, 0.12);
      p.off.y = clamp(p.off.y + GAIN * (best.y - pt.y) / H, -0.12, 0.12);
    }
    if (best && bd < best.r * HIT) {
      best.state = 'hit'; best.hitAt = t; best.by = p.slot;
      sfxHit();
      for (var i = 0; i < 10; i++) parts.push({ x: best.x, y: best.y, vx: (rand() - 0.5) * H * 0.5, vy: (rand() - 0.8) * H * 0.4, t: t, life: 1.2, kind: 'f', rot: rand() * 6 });
      if (!best.practice && phase === 'run') {
        var pts = 100 * round;
        p.hits++; p.score += pts; waveHits++;
        parts.push({ x: best.x, y: best.y - best.r * 1.5, vx: 0, vy: -H * 0.08, t: t, life: 1.0, kind: 't', text: '+' + pts, color: p.color });
      }
    }
    sendState(true);
  }
  function onCal(m) {
    var p = players[m.slot];
    if (!p) return;
    if (m.ok) {
      p.cal = true; p.ammo = MAG; note(p, _('заряжено'), 1.5); sfxReload();
      p.fx = new OneEuro(1.0, 6); p.fy = new OneEuro(1.0, 6);
      sendState(true);
    } else {
      note(p, m.seen ? _('ящиков видно: {n} из 4', { n: m.seen }) : _('не вижу ящиков'), 1.2);
    }
  }

  // ---------- the server ----------
  var ws = null, retry = null, lastSent = 0;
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
    else if (m.type === 'aim') onAim(m);
    else if (m.type === 'shot') onShot(m);
    else if (m.type === 'gun_cal') onCal(m);
    else if (m.type === 'hunt_cmd' && m.cmd === 'start') {    // a phone's start button
      if (phase === 'lobby' || phase === 'done') start();
    }
  }
  function onPhones(list) {
    var seen = {};
    list.forEach(function (x) {
      var p = players[x.slot] || (players[x.slot] = newPlayer(x.slot));
      p.name = x.name; p.color = x.color; p.connected = !!x.connected;
      p.gun = x.gun === true; p.cal = x.cal === true;
      seen[x.slot] = 1;
    });
    Object.keys(players).forEach(function (k) { if (!seen[k]) players[k].connected = false; });
    sendState(true);
  }
  function sendState(force) {
    var t = now();
    if (!force && t - lastSent < 0.25) return;
    lastSent = t;
    var ps = {}, st = standings();
    shown().forEach(function (p) {
      ps[p.slot] = { ammo: p.ammo, max: MAG, score: p.score, hits: p.hits, place: phase === 'lobby' ? 0 : st.indexOf(p) + 1 };
    });
    send({ type: 'hunt', id: SID, phase: phase, marks: marks, players: ps });
  }

  // ---------- drawing ----------
  function trouble(p) {
    if (!p.connected) return _('нет связи');
    if (!p.gun) return _('обновите приложение');
    if (!p.cal) return _('перезарядка: камерой к телевизору');
    return '';
  }
  function drawPanel(t) {
    var html = shown().map(function (p) {
      var am = '';
      for (var i = 0; i < MAG; i++) am += '<i class="' + (i < p.ammo ? '' : 'x') + '"></i>';
      var st = t < p.noteUntil ? p.note : trouble(p);
      return '<div class="hu-p' + (p.connected ? '' : ' gone') + '" style="border-top-color:' + esc(p.color) + '">' +
             '<div class="nm">' + esc(p.name) + '</div><div class="sc">' + p.score + '</div>' +
             '<div class="am">' + am + '</div><div class="st">' + esc(st) + '</div></div>';
    }).join('');
    put($('huPlayers'), html);
    if (phase === 'lobby') {
      var who = connectedList().map(function (p) {
        var w = trouble(p);
        return '<span class="hu-chip"><span class="dot" style="background:' + esc(p.color) + '"></span>' + esc(p.name) +
               (w ? '<span class="warn">' + esc(w) + '</span>' : '<span class="ok">' + esc(_('готов')) + '</span>') + '</span>';
      }).join('');
      put($('huWho'), who || '<span class="hu-hint">' + esc(_('Ждём телефоны…')) + '</span>');
    }
    var r = phase === 'run' || phase === 'count' ? _('Раунд {n} из {all}', { n: Math.max(1, round), all: cfg.rounds }) +
            (phase === 'run' && round ? ' · ' + _('волна {n} из {all}', { n: Math.min(WAVES, wave + 1), all: WAVES }) : '') : '';
    put($('huRound'), esc(r));
  }
  function drawCross(p, t) {
    if (p.ax == null || !p.connected || t - p.aimAt > 0.6) return;
    var x = (p.ax + p.off.x) * W, y = (p.ay + p.off.y) * H, r = H * 0.035;
    gt.lineCap = 'round';
    [['rgba(0,0,0,.55)', Math.max(4, H * 0.008)], [p.color, Math.max(2, H * 0.004)]].forEach(function (s) {
      gt.strokeStyle = s[0]; gt.lineWidth = s[1];
      gt.beginPath(); gt.arc(x, y, r, 0, 7); gt.stroke();
      gt.beginPath();
      [[1, 0], [-1, 0], [0, 1], [0, -1]].forEach(function (d) { gt.moveTo(x + d[0] * r * 0.45, y + d[1] * r * 0.45); gt.lineTo(x + d[0] * r * 1.4, y + d[1] * r * 1.4); });
      gt.stroke();
    });
    gt.fillStyle = p.color; gt.beginPath(); gt.arc(x, y, Math.max(2, H * 0.004), 0, 7); gt.fill();
    gt.font = '800 ' + Math.round(H * 0.022) + 'px system-ui, sans-serif'; gt.textAlign = 'left'; gt.textBaseline = 'top';
    gt.lineWidth = 3; gt.strokeStyle = 'rgba(0,0,0,.6)'; gt.strokeText(p.name, x + r * 0.8, y + r * 0.8);
    gt.fillText(p.name, x + r * 0.8, y + r * 0.8);
  }
  function draw(t) {
    if (!scene) return;
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.drawImage(scene, 0, 0);
    g.setTransform(K, 0, 0, K, 0, 0);
    birds.forEach(drawBird);
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.drawImage(front, 0, 0);
    g.setTransform(K, 0, 0, K, 0, 0);
    drawWaiting();
    drawCat(t);
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.drawImage(lip, 0, 0);
    g.setTransform(K, 0, 0, K, 0, 0);
    parts = parts.filter(function (q) { return t - q.t < q.life; });
    parts.forEach(function (q) {
      var a = t - q.t, x = q.x + q.vx * a, y = q.y + q.vy * a + (q.kind === 'f' ? H * 0.15 * a * a : q.kind === 'd' ? H * 1.1 * a * a : 0);
      g.globalAlpha = 1 - a / q.life;
      if (q.kind === 'f') { g.fillStyle = '#ff9cc2'; g.save(); g.translate(x, y); g.rotate(q.rot + a * 4); g.beginPath(); g.ellipse(0, 0, H * 0.009, H * 0.006, 0, 0, 7); g.fill(); g.restore(); }   // scales
      else if (q.kind === 'd') { g.fillStyle = '#e4f6ff'; g.beginPath(); g.arc(x, y, H * 0.006, 0, 7); g.fill(); }        // drops
      else { g.font = '900 ' + Math.round(H * 0.045) + 'px system-ui, sans-serif'; g.textAlign = 'center'; g.fillStyle = q.color; g.strokeStyle = 'rgba(0,0,0,.6)'; g.lineWidth = 4; g.strokeText(q.text, x, y); g.fillText(q.text, x, y); }
      g.globalAlpha = 1;
    });
    // above everything: the shots, the crosshairs, then the crates (nothing covers a sticker)
    gt.setTransform(1, 0, 0, 1, 0, 0);
    gt.clearRect(0, 0, top.width, top.height);
    gt.setTransform(K, 0, 0, K, 0, 0);
    flashes = flashes.filter(function (f) { return t - f.t < 0.3; });
    flashes.forEach(function (f) {
      var a = (t - f.t) / 0.3, r = H * (0.02 + 0.06 * a);
      gt.globalAlpha = 1 - a; gt.fillStyle = '#fff6c8'; gt.beginPath(); gt.arc(f.x, f.y, r * 0.6, 0, 7); gt.fill();
      gt.strokeStyle = f.color; gt.lineWidth = Math.max(2, H * 0.005); gt.beginPath(); gt.arc(f.x, f.y, r, 0, 7); gt.stroke();
      gt.globalAlpha = 1;
    });
    connectedList().forEach(function (p) { drawCross(p, t); });
    gt.setTransform(1, 0, 0, 1, 0, 0);
    gt.drawImage(crateLayer, 0, 0);
  }

  // ---------- the loop ----------
  var lastT = now();
  function frame() {
    var t = now(), dt = Math.min(0.05, t - lastT);
    lastT = t;
    layout(false);
    tick(t, dt);
    if (bannerUntil && t > bannerUntil) { $('huBanner').hidden = true; bannerUntil = 0; }
    draw(t);
    drawPanel(t);
    bar();
    sendState(false);
    requestAnimationFrame(frame);
  }
  var barPhase = null;
  function bar() {
    if (barPhase === phase) return;
    barPhase = phase;
    var on = phase === 'count' || phase === 'run', b = $('huStart');
    b.textContent = on ? '■ ' + _('Стоп') : '▶ ' + (phase === 'done' ? _('Ещё раз') : _('Старт'));
    b.title = on ? _('Остановить охоту (клавиша Esc)') : _('Клавиша Enter');
    b.classList.toggle('primary', !on);
    b.classList.toggle('hu-stop', on);
    $('huRestart').hidden = phase === 'lobby';
  }

  // ---------- controls ----------
  $('huLevel').value = cfg.level;
  $('huRounds').value = String(cfg.rounds);
  $('huLevel').onchange = function () { cfg.level = this.value; save(); this.blur(); };
  $('huRounds').onchange = function () { cfg.rounds = +this.value; save(); this.blur(); };
  $('huCrates').value = cfg.crates;
  $('huCrates').onchange = function () {   // the stickers move: every gun has to reload (the server forgets their aim)
    cfg.crates = this.value; save(); this.blur();
    layout(true);
    banner(_('Ящики переставлены — всем перезарядиться'), 2.5);
  };
  function soundBtn() { $('huSound').textContent = cfg.sound ? '🔊' : '🔇'; }
  soundBtn();
  $('huSound').onclick = function () { cfg.sound = !cfg.sound; save(); soundBtn(); if (cfg.sound) audio(); this.blur(); };
  $('huStart').onclick = function () { this.blur(); if (phase === 'count' || phase === 'run') stop(); else start(); };
  $('huRestart').onclick = function () { this.blur(); restart(); };
  $('huFull').onclick = function () {
    this.blur();
    if (document.fullscreenElement) document.exitFullscreen(); else document.documentElement.requestFullscreen().catch(function () { /* ignore */ });
  };
  $('huResults').onclick = function (e) { if (e.target.closest('[data-act="again"]')) start(); };
  document.addEventListener('pointerdown', function () { audio(); }, { once: true });
  document.addEventListener('keydown', function (e) {
    if (e.target.tagName === 'SELECT' || e.target.tagName === 'INPUT') return;
    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); if (phase === 'lobby' || phase === 'done') start(); }
    else if (e.code === 'KeyR') { if (phase !== 'lobby') restart(); }
    else if (e.key === 'Escape') stop();
  });
  window.addEventListener('resize', function () { layout(true); });

  fetch('/api/live/join').then(function (r) { return r.json(); }).then(function (j) {
    $('huQr').src = j.qr; $('huUrl').textContent = j.url;
  }).catch(function () { /* the QR is a convenience */ });

  // a test hook: what is going on (read-only)
  window.__hunt = function (o) {   // for tests: the state; {cat: 'hit'|'miss'} shows the cat now
    if (o && o.cat) cat = { t: now(), laugh: o.cat === 'miss', text: o.cat === 'miss' ? _('Я голодный!') : _('Вкусно!'), side: o.side || 0.28 };
    return { phase: phase, round: round, wave: wave, marks: marks, W: W, H: H, cat: cat && cat.text,
             birds: birds.map(function (b) { return { x: b.x / W, y: b.y / H, r: b.r / H, state: b.state, practice: b.practice }; }),
             players: hunterList().concat(connectedList().filter(function (p) { return hunters.indexOf(p.slot) < 0; })).map(function (p) {
               return { slot: p.slot, name: p.name, ammo: p.ammo, score: p.score, hits: p.hits, shots: p.shots, cal: p.cal,
                        aim: p.ax == null ? null : [p.ax + p.off.x, p.ay + p.off.y], off: [p.off.x, p.off.y] };
             }) };
  };

  layout(true);
  toLobby();
  connect();
  requestAnimationFrame(frame);
})();
