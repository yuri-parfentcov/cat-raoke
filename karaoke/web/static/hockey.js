/* Аэрохоккей: a game for the TV. A rectangle seen from above, a goal in the middle of each player's side (up to four:
   left, right, bottom, top; a side nobody plays is a wall). Each player's paddle — a trapezoid, its long base toward
   the goal — slides along its side: the phone held sideways like a steering wheel, its tilt says where (the paddles on
   the top and bottom go right for the right edge down, those on the left and right go down). The puck flies with
   hardly any friction and bounces off the walls and the paddles: the slanted edges send it sideways, the paddle's own
   movement adds speed and spin, and a spinning puck curves.
   The phone's round button is the puck: pressed as the puck touches the paddle, or nearly does, it catches the puck,
   which stays on the paddle while the finger does (HOLD_MAX at most); pressed too early or too late, a miss and the
   button rests for a moment. Where the finger is on the button is the point of the puck the shot goes into, as with a
   billiard cue: off to one side it curves that way, above the middle it goes harder, below softer. Let go: the shot.
   A raspberry blown into the phone's microphone (the server sends each frame's timbre: karaoke/live/pitch.py) speeds up
   the puck its player sent last — the louder and the longer, the harder.
   A goal costs a life (the puck then goes to the one who let it in); out of lives, a player is out and its goal is
   boarded up. The last one left wins. A phone alone gets the computer for a rival (the bot: its own side, its own
   lives; how good it is — the "Бот" setting, which can also turn it off: practice).
   The phones (the Cat RaOke app, 3.8+): "paddle" (the tilt) and "grip" (the button, the point on the puck); this page
   sends them its state ("hockey": each player's side, lives, the puck held or its own, the boost; karaoke/live). */
(function () {
  'use strict';

  function $(id) { return document.getElementById(id); }
  function clamp(x, a, b) { return Math.max(a, Math.min(b, x)); }
  function now() { return performance.now() / 1000; }
  function esc(s) {
    return String(s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; });
  }
  function put(el, html) { if (el._h !== html) { el._h = html; el.innerHTML = html; } }
  function r2(x) { return Math.round(x * 100) / 100; }
  var rand = Math.random;

  // ---------- settings (this screen) ----------
  var LS_KEY = 'karaoke.hockey';
  // the puck's pace: its usual top speed (field heights a second; above it the air slows it down), a shot, a serve, and
  // the most a boost takes it to. (Tuned after the first games: faster twice over.)
  var SPEEDS = { slow: { vmax: 1.75, shot: 1.6, serve: 0.65, top: 3.4 }, normal: { vmax: 2.2, shot: 2.05, serve: 0.8, top: 3.9 },
                 fast: { vmax: 2.75, shot: 2.5, serve: 1.0, top: 4.6 } };
  // a goal's width (field heights; a side is 0.88 long, a paddle 0.16 wide)
  var GOALS = { narrow: 0.22, normal: 0.30, wide: 0.38, huge: 0.46 };
  var CFG_V = 2;                 // the settings' version: 2 — the speeds renamed
  var cfg = { v: CFG_V, lives: 5, speed: 'normal', goal: 'normal', tilt: 30, boost: 'puff', bot: 'normal', sound: true, rules: true };
  try {
    var saved = JSON.parse(localStorage.getItem(LS_KEY) || 'null');
    if (saved) for (var key in saved) if (key in cfg) cfg[key] = saved[key];
    if (saved && !(saved.v >= 2)) {              // kept from before: the same pace under its new name
      cfg.speed = { slow: 'slow', normal: 'slow', fast: 'normal' }[saved.speed] || 'normal';
      cfg.v = CFG_V;
    }
  } catch (e) { /* ignore */ }
  if ([3, 5, 7].indexOf(+cfg.lives) < 0) cfg.lives = 5;
  if (!(cfg.speed in SPEEDS)) cfg.speed = 'normal';
  if (!(cfg.goal in GOALS)) cfg.goal = 'normal';
  if ([20, 30, 45].indexOf(+cfg.tilt) < 0) cfg.tilt = 30;
  if (['puff', 'any', 'off'].indexOf(cfg.boost) < 0) cfg.boost = 'puff';
  if (['off', 'weak', 'normal', 'strong'].indexOf(cfg.bot) < 0) cfg.bot = 'normal';
  function save() { try { localStorage.setItem(LS_KEY, JSON.stringify(cfg)); } catch (e) { /* ignore */ } }

  // ---------- the world ----------
  // Units: the field's height is 1; x to the right (0..A), y down (0..1). The arena: the field less a margin M, where
  // the goals' nets are.
  var M = 0.06;
  var R = 0.028;                 // the puck's radius
  function goalW() { return GOALS[cfg.goal] || GOALS.normal; }   // a goal's width (the setting)
  var PW = 0.16, PT = 0.08, PD = 0.034, V0 = 0.012;   // a paddle: its base (toward the goal), top, depth; off the wall line
  var CORNER = 0.07;             // a paddle keeps this far from the arena's corners (the neighbours' paddles)
  var PAD_V = 2.4;               // a paddle's top speed
  var E_WALL = 0.9, E_PAD = 0.96;   // how much of the speed into a wall / a paddle comes back
  var DRAG = 0.06, OVER_DRAG = 1.1, VMIN = 0.22;   // the air: always a little; much over the usual top speed; never
                                                // slower than VMIN; never faster than the pace's top (SPEEDS)
  // spin: 1 = the most a shot gives. A spinning puck curves (KM · spin · its speed, sideways); the spin dies away. A
  // paddle moving across the puck as they meet spins it (SPIN_HIT a unit of speed); a wall bends its bounce and halves it.
  var KM = 1.1, SPIN_DECAY = 0.6, SPIN_HIT = 0.9, SPIN_WALL = 0.25;
  var HIT_MIN = 0.5;             // a paddle's hit always sends the puck at least this fast
  // the catch: the button pressed when the puck is at most CATCH_GAP from the paddle (or gets that near within CATCH_WIN
  // of the press); otherwise a miss, and the button does nothing for MISS_COOL. The puck stays caught HOLD_MAX at most.
  var CATCH_GAP = 0.035, CATCH_WIN = 0.12, MISS_COOL = 0.45, HOLD_MAX = 2.5;
  var SHOT_UP = 0.35;            // the finger above (below) the button's middle: the shot this much harder (softer)
  // the boost: the voice speeds up the player's own puck BOOST_A × how loud (0..1), more the longer it lasts (up to
  // ×(1 + 2·BOOST_LONG) after 2 s)
  var BOOST_A = 1.7, BOOST_LONG = 0.75;
  // a puff also pushes the puck a little sideways — across its way at the puff's start, either side, the same push
  // all the puff long (field heights/s² at full strength): no two alike. A puff at a stuck puck (see STALL_COS) pushes
  // it out: most of the boost (PUFF_OUT) across, toward a rival's goal, the rest (PUFF_FWD) along.
  var PUFF_SIDE = [0.3, 0.6], PUFF_OUT = 0.9, PUFF_FWD = 0.4;
  // stuck: going along every live player's side (|v·n| < STALL_COS·|v|, e.g. up and down between the long walls of
  // a game of two), nobody's goal ahead. Its owner's puff turns it out; left STALL_AUTO s, it turns by itself.
  var STALL_COS = 0.3, STALL_AUTO = 5, STALL_TURN = [0.4, 0.65];
  var STEP = 1 / 240;
  var CTRL_TTL = 0.6, GOAL_PAUSE = 1.6, SERVE_WAIT = 0.9;
  // The voice. A frame is the player's raspberry when it is loud (OVER_DB over the quietest moments of the last
  // 6 s, and over GATE_DB), mostly low (LOW_MIN of its energy under 400 Hz) and not a clear note (no pitch, or its
  // loudness flapping: ROUGH_MIN), and no other phone hears that moment BLEED_DB louder (someone else's). Gaps of
  // GAP_FRAMES are bridged. It boosts once it has lasted START_S: speech holds such frames 0.2 s at most (see
  // pitch.timbre_of). "Any sound": loud is enough. A frame waits until every other phone's frames of that moment are
  // here (each phone's lag: how late its frames come), PROC_MIN at least, PROC_MAX at most.
  var OVER_DB = 12, GATE_DB = -52, LOW_MIN = 0.35, ROUGH_MIN = 1.2, GAP_FRAMES = 4, BLEED_DB = 6, BLEED_WIN = 0.05;
  var START_S = { puff: 0.25, any: 0.06 }, PROC_MIN = 0.12, PROC_MAX = 1.0;
  var ORDER = ['left', 'right', 'bottom', 'top'];   // the sides by the players' order
  // The bot: a slot no phone has. It looks at the puck every `react` s (a person is no quicker), guesses where it will
  // cross its paddle's line (the walls folding it back) give or take `err` (more the farther off), drives at `speed` of
  // a paddle's top speed; it tries to catch a puck coming at it `cat` of the times, holds it a moment and strikes it
  // with some spin; now and then (`puff`) it blows its own puck along.
  var BOT = 9;
  // (Weakened after the first games: the strong one now about the old middle one.)
  var BOTS = { weak: { react: 0.42, err: 0.13, speed: 0.38, cat: 0.06, puff: 0 },
               normal: { react: 0.28, err: 0.08, speed: 0.52, cat: 0.18, puff: 0.15 },
               strong: { react: 0.18, err: 0.045, speed: 0.72, cat: 0.35, puff: 0.3 } };
  var SID = Math.random().toString(36).slice(2, 10);

  // ---------- state ----------
  var phase = 'lobby';                 // lobby → count → run ⇄ goal → done
  var players = {};                    // by slot: every phone seen
  var gamers = [];                     // slots in the game (in the lobby: those warming up)
  var sides = {};                      // side name → its geometry and its player's slot (0: a wall)
  var goT = 0, goalUntil = 0, serveAt = 0, serveTo = 0, lastCount = null, bannerUntil = 0, outSeq = 0;
  var puck = newPuck();
  var parts = [], flashes = [], trail = [];

  function newPlayer(slot) {
    return { slot: slot, name: '', color: '#ffffff', connected: false, app: false, side: null,
             lives: cfg.lives, goals: 0, lost: 0, hits: 0, saves: 0, alive: true, outAt: 0, place: 0,
             pad: { u: 0, vu: 0, target: null, at: 0 }, tilt: null, tiltAt: 0,
             grip: { on: false, at: [0, 0], pressT: null, cool: 0, dead: false },
             // the voice
             fr: [], vq: [], lastFt: -1e9, lags: [], lag: 0.3, dbs: [], nf: 0, floor: null, run: 0, start: 0, miss: 0, str: 0,
             puffOn: false, puff: 0, puffLen: 0, heardAt: 0 };
  }
  function newPuck() {
    return { x: 0, y: 0, vx: 0, vy: 0, s: 0, rot: 0, owner: 0, held: 0, holdT: 0, frozen: true, inGoal: null,
             boost: 0, lastClack: 0, stall: 0, puffing: false, sideX: 0, sideY: 0, sideA: 0, puffStuck: false, turns: 0 };
  }
  function connectedList() {
    return Object.keys(players).map(function (k) { return players[k]; })
      .filter(function (p) { return p.connected && !p.bot; }).sort(function (a, b) { return a.slot - b.slot; });
  }
  function lobbySlots() {
    return connectedList().filter(function (p) { return p.app; }).map(function (p) { return p.slot; }).slice(0, 4);
  }
  // who plays: the phones with the app; a phone alone gets the bot (unless it is turned off)
  function gameSlots() {
    var slots = lobbySlots();
    if (slots.length === 1 && cfg.bot !== 'off') { botPlayer(); slots.push(BOT); }
    return slots;
  }
  function botPlayer() {
    var p = players[BOT];
    if (!p) {
      p = players[BOT] = newPlayer(BOT);
      p.bot = true; p.app = true; p.connected = true;
      p.brain = { next: 0, goal: null, tried: false, pressAt: 0, aimed: false, holdUntil: 0, at: [0, 0],
                  puffed: false, puffFrom: 0, puffUntil: 0, puffStr: 0 };
    }
    p.name = '🤖 ' + _('Бот'); p.color = '#c3cbdc';
    return p;
  }
  function inGame() { return gamers.map(function (s) { return players[s]; }).filter(Boolean); }
  function alive() { return inGame().filter(function (p) { return p.alive; }); }
  function scoring() { return phase !== 'lobby' && gamers.length >= 2; }   // one player: practice, nothing counted
  function cv_(slot) { return players[slot] ? players[slot].color : '#ffffff'; }

  // ---------- the field ----------
  var field = $('hkField'), cv = $('hkCanvas'), g = cv.getContext('2d');
  var W = 0, H = 0, K = 1, A = 16 / 9, ar = { x0: M, y0: M, x1: 16 / 9 - M, y1: 1 - M }, bg = null;
  function layout(force) {
    var r = field.getBoundingClientRect();
    if (!r.width || !r.height) return;
    var k = window.devicePixelRatio || 1;
    if (!force && r.width === W && r.height === H && k === K) return;
    var oldA = A;
    W = r.width; H = r.height; K = k;
    cv.width = Math.round(W * K); cv.height = Math.round(H * K);
    A = W / H;
    ar = { x0: M, y0: M, x1: A - M, y1: 1 - M };
    buildSides();
    if (Math.abs(oldA - A) > 1e-6) {               // the arena changed: the puck back inside
      puck.x = clamp(puck.x, ar.x0 + R, ar.x1 - R); puck.y = clamp(puck.y, ar.y0 + R, ar.y1 - R);
      inGame().forEach(function (p) { p.pad.u = clamp(p.pad.u, padLo(p), padHi(p)); });
    }
    bg = null;
    sendState(true);
  }

  // a side: its line from (ax, ay) along (ux, uy) for len, (nx, ny) into the arena; u along it, v inward
  function buildSides() {
    var mk = function (name, ax, ay, ux, uy, nx, ny, len) {
      var old = sides[name];
      return { name: name, ax: ax, ay: ay, ux: ux, uy: uy, nx: nx, ny: ny, len: len, slot: old ? old.slot : 0 };
    };
    var h = ar.y1 - ar.y0, w = ar.x1 - ar.x0;
    sides = { left: mk('left', ar.x0, ar.y0, 0, 1, 1, 0, h), right: mk('right', ar.x1, ar.y0, 0, 1, -1, 0, h),
              top: mk('top', ar.x0, ar.y0, 1, 0, 0, 1, w), bottom: mk('bottom', ar.x0, ar.y1, 1, 0, 0, -1, w) };
  }
  function at(sd, u, v) { return [sd.ax + u * sd.ux + v * sd.nx, sd.ay + u * sd.uy + v * sd.ny]; }
  function uOf(sd, x, y) { return (x - sd.ax) * sd.ux + (y - sd.ay) * sd.uy; }
  function vOf(sd, x, y) { return (x - sd.ax) * sd.nx + (y - sd.ay) * sd.ny; }
  function goalOpen(sd) { var p = sd.slot && players[sd.slot]; return !!(p && p.alive); }
  function padLo() { return CORNER + PW / 2; }
  function padHi(p) { return sides[p.side].len - CORNER - PW / 2; }

  // the players' sides: in the order they came (ORDER); the paddles to the middle when new
  function assign(slots, fresh) {
    Object.keys(sides).forEach(function (n) { sides[n].slot = 0; });
    gamers = slots.slice(0, 4);
    gamers.forEach(function (s, i) {
      var p = players[s], name = ORDER[i];
      sides[name].slot = s;
      if (fresh || p.side !== name) { p.side = name; p.pad.u = sides[name].len / 2; p.pad.vu = 0; p.pad.target = null; }
    });
    if (puck.held && gamers.indexOf(puck.held) < 0) puck.held = 0;
    var bot = players[BOT];
    if (bot && gamers.indexOf(BOT) < 0) {           // the bot left (a second phone came): its puck nobody's
      bot.puff = 0; bot.grip.on = false; bot.grip.pressT = null;
      if (puck.owner === BOT) puck.owner = 0;
    }
  }
  function padPoly(p) {
    var sd = sides[p.side], u = p.pad.u;
    return [[-PW / 2, V0], [PW / 2, V0], [PT / 2, V0 + PD], [-PT / 2, V0 + PD]].map(function (q) { return at(sd, u + q[0], q[1]); });
  }

  // a circle against a convex polygon: how far the centre is outside it (negative: inside) and the way out
  function contact(poly, x, y) {
    var n = poly.length, best = 1e9, bq = null, bi = 0, inside = true, sgn = 0, cx = 0, cy = 0;
    for (var i = 0; i < n; i++) {
      var a = poly[i], b = poly[(i + 1) % n], dx = b[0] - a[0], dy = b[1] - a[1], l2 = dx * dx + dy * dy;
      var t = l2 ? clamp(((x - a[0]) * dx + (y - a[1]) * dy) / l2, 0, 1) : 0;
      var qx = a[0] + t * dx, qy = a[1] + t * dy, d = Math.hypot(x - qx, y - qy);
      if (d < best) { best = d; bq = [qx, qy]; bi = i; }
      var cr = dx * (y - a[1]) - dy * (x - a[0]);
      if (cr) { var s = cr > 0 ? 1 : -1; if (!sgn) sgn = s; else if (s !== sgn) inside = false; }
      cx += a[0] / n; cy += a[1] / n;
    }
    if (!inside) return { d: best, nx: (x - bq[0]) / (best || 1), ny: (y - bq[1]) / (best || 1) };
    var a2 = poly[bi], b2 = poly[(bi + 1) % n], ex = b2[0] - a2[0], ey = b2[1] - a2[1], el = Math.hypot(ex, ey) || 1;
    var nx = ey / el, ny = -ex / el;
    if (nx * ((a2[0] + b2[0]) / 2 - cx) + ny * ((a2[1] + b2[1]) / 2 - cy) < 0) { nx = -nx; ny = -ny; }
    return { d: -best, nx: nx, ny: ny };
  }

  // ---------- the physics ----------
  function physics(t, dt) {
    var steps = Math.max(1, Math.ceil(dt / STEP)), h = dt / steps;
    for (var i = 0; i < steps; i++) {
      movePaddles(t, h);
      movePuck(t, h);
    }
  }

  function movePaddles(t, h) {
    inGame().forEach(function (p) {
      var pad = p.pad, lo = padLo(p), hi = padHi(p), vmax = PAD_V;
      if (p.bot) {
        botThink(p, t);
        vmax = PAD_V * (BOTS[cfg.bot] || BOTS.normal).speed;
      } else if (p.tilt != null && t - p.tiltAt < CTRL_TTL && p.alive) {
        pad.target = (lo + hi) / 2 + clamp(p.tilt / cfg.tilt, -1, 1) * (hi - lo) / 2;
      }
      var goal = pad.target == null ? pad.u : clamp(pad.target, lo, hi);
      var du = clamp(goal - pad.u, -vmax * h, vmax * h);
      pad.vu = du / h;
      pad.u += du;
    });
  }

  function botThink(p, t) {
    var lv = BOTS[cfg.bot] || BOTS.normal, b = p.brain, sd = sides[p.side], pk = puck;
    if (!sd || !p.alive) { if (p.grip.on) onGrip(p, false, [0, 0]); p.puff = 0; return; }
    var vn = pk.vx * sd.nx + pk.vy * sd.ny;                    // < 0: coming this way
    // its boost: once a strike of its own goes off, now and then, a short puff
    if (pk.owner !== p.slot || pk.held) b.puffed = false;
    else if (!b.puffed && vn > 0.2) {
      b.puffed = true;
      if (rand() < lv.puff) { b.puffFrom = t + 0.1 + rand() * 0.3; b.puffUntil = b.puffFrom + 0.4 + rand() * 0.7; b.puffStr = 0.5 + 0.5 * rand(); }
    }
    if (pk.owner === p.slot && !pk.held && pk.stall > 1 && t >= b.puffUntil) {   // stuck: blows it out, as a person would
      b.puffFrom = t; b.puffUntil = t + 0.7 + rand() * 0.6; b.puffStr = 0.6 + 0.3 * rand();
    }
    var puffing = cfg.boost !== 'off' && pk.owner === p.slot && t >= b.puffFrom && t < b.puffUntil;
    p.puff = puffing ? b.puffStr : 0;
    p.puffLen = puffing ? t - b.puffFrom : 0;
    if (pk.held === p.slot) {                                  // caught: slides somewhere, then strikes with a spin
      if (!b.aimed) {
        b.aimed = true;
        b.goal = padLo() + rand() * (padHi(p) - padLo());
        b.holdUntil = t + 0.3 + rand() * 0.9;
        b.at = [(rand() < 0.5 ? -1 : 1) * (0.2 + 0.8 * rand()), rand() * 0.9];
      }
      p.pad.target = b.goal;
      if (t >= b.holdUntil) onGrip(p, false, b.at);
      return;
    }
    b.aimed = false;
    if (p.grip.on && t - b.pressAt > CATCH_WIN + 0.05) onGrip(p, false, [0, 0]);   // missed: lets go
    if (t >= b.next) {
      b.next = t + lv.react * (0.7 + 0.6 * rand());
      var v = vOf(sd, pk.x, pk.y), u = uOf(sd, pk.x, pk.y), vu = pk.vx * sd.ux + pk.vy * sd.uy, L = sd.len;
      if (vn < -0.05 && !pk.frozen) {                          // coming: where it crosses the paddle's line
        var tt = Math.max(0, (v - (V0 + PD + R)) / -vn), uu = u + vu * tt;
        uu = ((uu % (2 * L)) + 2 * L) % (2 * L);
        if (uu > L) uu = 2 * L - uu;
        b.goal = uu + (rand() * 2 - 1) * lv.err * (1 + 2 * tt);
      } else {                                                 // going away: back between the puck and the middle
        b.goal = L / 2 + (u - L / 2) * 0.35 + (rand() * 2 - 1) * lv.err;
      }
    }
    p.pad.target = b.goal;
    var near = contact(padPoly(p), pk.x, pk.y).d - R;
    if (!p.grip.on && !b.tried && !pk.frozen && vn < 0 && near < CATCH_GAP * 0.7 && t >= p.grip.cool) {
      b.tried = true;                                          // one try a pass
      if (rand() < lv.cat) { b.pressAt = t; onGrip(p, true, [0, 0]); }
    }
    if (near > CATCH_GAP * 4) b.tried = false;
  }

  function movePuck(t, h) {
    var pk = puck;
    pk.boost = 0;
    if (pk.held) {                         // on the paddle's front, going with it
      var hp = players[pk.held];
      if (!hp || !hp.side) { pk.held = 0; return; }
      var sd = sides[hp.side], q = at(sd, hp.pad.u, V0 + PD + R + 0.003);
      pk.x += (q[0] - pk.x) * Math.min(1, h * 30); pk.y += (q[1] - pk.y) * Math.min(1, h * 30);
      pk.vx = hp.pad.vu * sd.ux; pk.vy = hp.pad.vu * sd.uy;
      if (t - pk.holdT > HOLD_MAX) { hp.grip.dead = true; shoot(hp, t); }
      return;
    }
    if (pk.frozen) return;
    var sp = Math.hypot(pk.vx, pk.vy), ax = KM * pk.s * -pk.vy, ay = KM * pk.s * pk.vx;   // the curve
    var o = pk.owner && players[pk.owner];
    if (o && o.puff > 0 && cfg.boost !== 'off' && sp > 0.01 && phase !== 'goal') {
      var a = BOOST_A * o.puff * (1 + BOOST_LONG * Math.min(o.puffLen, 2));
      if (!pk.puffing) { pk.puffing = true; puffSide(pk, o); }
      var fwd = pk.puffStuck ? PUFF_FWD * a : a, side = pk.puffStuck ? PUFF_OUT * a : pk.sideA * o.puff;
      ax += fwd * pk.vx / sp + side * pk.sideX; ay += fwd * pk.vy / sp + side * pk.sideY;
      pk.boost = o.puff;
    } else pk.puffing = false;
    pk.vx += ax * h; pk.vy += ay * h;
    sp = Math.hypot(pk.vx, pk.vy);
    var k = Math.exp(-DRAG * h), vmax = SPEEDS[cfg.speed].vmax, top = SPEEDS[cfg.speed].top;
    if (sp > vmax && !pk.boost) k *= Math.exp(-OVER_DRAG * h);
    if (sp * k > top) k = top / sp;
    if (sp < VMIN) {
      if (sp < 1e-4) { var an = rand() * Math.PI * 2; pk.vx = Math.cos(an) * 1e-3; pk.vy = Math.sin(an) * 1e-3; sp = 1e-3; }
      k = 1 + (VMIN / sp - 1) * Math.min(1, 2 * h);
    }
    pk.vx *= k; pk.vy *= k;
    pk.s *= Math.exp(-SPIN_DECAY * h);
    pk.rot += pk.s * 14 * h + sp * 2 * h;
    pk.x += pk.vx * h; pk.y += pk.vy * h;
    walls(t);
    if (pk.inGoal) return;
    paddles(t);
    catches(t);
  }

  // a new puff: which way across it pushes the puck, and how hard
  function puffSide(pk, o) {
    var sp = Math.hypot(pk.vx, pk.vy) || 1, px = -pk.vy / sp, py = pk.vx / sp, sign = rand() < 0.5 ? -1 : 1;
    pk.puffStuck = pk.stall > 0.5;
    if (pk.puffStuck) {                    // toward the rival whose goal lies most across (alone: one's own goal)
      var al = alive(), rivals = al.filter(function (p) { return p.slot !== o.slot; }), best = 0;
      (rivals.length ? rivals : al).forEach(function (p) {
        var sd = sides[p.side], d = sd ? -(px * sd.nx + py * sd.ny) : 0;
        if (Math.abs(d) > Math.abs(best)) best = d;
      });
      if (best) sign = best > 0 ? 1 : -1;
    }
    pk.sideX = px * sign; pk.sideY = py * sign;
    pk.sideA = PUFF_SIDE[0] + rand() * (PUFF_SIDE[1] - PUFF_SIDE[0]);
  }
  function turn(pk, an) {
    var c = Math.cos(an), s = Math.sin(an), vx = pk.vx;
    pk.vx = vx * c - pk.vy * s; pk.vy = vx * s + pk.vy * c;
  }
  // how long the puck has been stuck (see STALL_COS); too long — a turn by itself
  function stallCheck(t, dt) {
    var pk = puck, al = alive(), sp = Math.hypot(pk.vx, pk.vy);
    if (pk.frozen || pk.held || pk.inGoal || !al.length || sp < 0.01 || (phase !== 'run' && phase !== 'lobby')) { pk.stall = 0; return; }
    var along = al.every(function (p) {
      var sd = sides[p.side];
      return !sd || Math.abs(pk.vx * sd.nx + pk.vy * sd.ny) < STALL_COS * sp;
    });
    pk.stall = along ? pk.stall + dt : 0;
    if (pk.stall > STALL_AUTO) {
      turn(pk, (rand() < 0.5 ? -1 : 1) * (STALL_TURN[0] + rand() * (STALL_TURN[1] - STALL_TURN[0])));
      pk.turns++;
      pk.stall = STALL_AUTO - 2;           // still stuck (it can't be, but): again in 2 s
    }
  }

  function walls(t) {
    var pk = puck;
    for (var name in sides) {
      var sd = sides[name], v = vOf(sd, pk.x, pk.y), u = uOf(sd, pk.x, pk.y);
      var g0 = sd.len / 2 - goalW() / 2, g1 = sd.len / 2 + goalW() / 2;
      if (goalOpen(sd) && u > g0 && u < g1) {           // in the goal's mouth: only the posts
        [g0, g1].forEach(function (gu) {
          var q = at(sd, gu, 0), dx = pk.x - q[0], dy = pk.y - q[1], d = Math.hypot(dx, dy);
          if (d < R && d > 1e-6) bounce(dx / d, dy / d, R - d, E_WALL, t, 0, 0);
        });
        if (vOf(sd, pk.x, pk.y) < -R * 0.5) { scored(sd, t); return; }
      } else if (v < R) {
        bounce(sd.nx, sd.ny, R - v, E_WALL, t, sd.ux, sd.uy);
      }
    }
  }
  // off a wall or a post (the normal into the arena; tx, ty along the wall: the spin bends the bounce)
  function bounce(nx, ny, depth, e, t, tx, ty) {
    var pk = puck;
    pk.x += nx * depth; pk.y += ny * depth;
    var vn = pk.vx * nx + pk.vy * ny;
    if (vn >= 0) return;
    pk.vx -= (1 + e) * vn * nx; pk.vy -= (1 + e) * vn * ny;
    if (tx || ty) {
      var turn = -SPIN_WALL * pk.s * Math.abs(vn) * (tx * -ny + ty * nx >= 0 ? 1 : -1);
      pk.vx += turn * tx; pk.vy += turn * ty;
      pk.s *= 0.55;
    }
    if (t - pk.lastClack > 0.06) { pk.lastClack = t; sound('clack', Math.min(1, -vn / 1.5)); }
  }

  function paddles(t) {
    var pk = puck;
    alive().forEach(function (p) {
      var c = contact(padPoly(p), pk.x, pk.y);
      if (c.d >= R) return;
      pk.x += c.nx * (R - c.d); pk.y += c.ny * (R - c.d);
      var sd = sides[p.side], pvx = p.pad.vu * sd.ux, pvy = p.pad.vu * sd.uy;
      var rx = pk.vx - pvx, ry = pk.vy - pvy, vn = rx * c.nx + ry * c.ny;
      if (vn >= 0) return;
      var tx = -c.ny, ty = c.nx, vt = rx * tx + ry * ty;
      rx -= (1 + E_PAD) * vn * c.nx; ry -= (1 + E_PAD) * vn * c.ny;
      rx -= 0.12 * vt * tx; ry -= 0.12 * vt * ty;
      pk.vx = rx + pvx; pk.vy = ry + pvy;
      pk.s = clamp(pk.s + SPIN_HIT * vt, -1.3, 1.3);
      var sp = Math.hypot(pk.vx, pk.vy);
      if (sp < HIT_MIN) { pk.vx *= HIT_MIN / (sp || 1); pk.vy *= HIT_MIN / (sp || 1); }
      if (pk.owner !== p.slot || t - (p.lastHit || 0) > 0.15) {
        p.hits++; p.lastHit = t;
        if (vOf(sd, pk.x, pk.y) < 0.2) p.saves++;
        sound('tock', Math.min(1, -vn / 1.4));
        sendState(true);
      }
      pk.owner = p.slot;
    });
  }

  // a press waiting for the puck to come near; when its time is up, a miss
  function catches(t) {
    var pk = puck;
    inGame().forEach(function (p) {
      var gr = p.grip;
      if (gr.pressT == null) return;
      if (!p.alive || pk.held || pk.frozen) { gr.pressT = null; return; }
      var c = contact(padPoly(p), pk.x, pk.y);
      if (c.d - R <= CATCH_GAP && vOf(sides[p.side], pk.x, pk.y) > 0) catchIt(p, t);
      else if (t - gr.pressT > CATCH_WIN) {
        gr.pressT = null; gr.cool = t + MISS_COOL;
        flash(p, false, t);
      }
    });
  }
  function catchIt(p, t) {
    var pk = puck;
    pk.held = p.slot; pk.holdT = t; pk.owner = p.slot; pk.s = 0;
    p.grip.pressT = null;
    flash(p, true, t);
    sound('catch', 0.8);
    sendState(true);
  }
  function shoot(p, t) {
    var pk = puck, sd = sides[p.side], sp = SPEEDS[cfg.speed].shot * (1 + SHOT_UP * clamp(p.grip.at[1], -1, 1));
    var pvx = p.pad.vu * sd.ux, pvy = p.pad.vu * sd.uy;
    var dx = sd.nx * sp + pvx * 0.5, dy = sd.ny * sp + pvy * 0.5, n = Math.hypot(dx, dy) || 1;
    pk.vx = dx / n * sp; pk.vy = dy / n * sp;
    // the finger right of the middle: the puck curves the way the paddle goes for the phone's right edge down
    var side = (-pk.vy * sd.ux + pk.vx * sd.uy) >= 0 ? 1 : -1;
    pk.s = clamp(p.grip.at[0], -1, 1) * side;
    pk.held = 0; pk.owner = p.slot;
    var q = at(sd, p.pad.u, V0 + PD + R + 0.006);
    pk.x = q[0]; pk.y = q[1];
    sound('shot', 0.6 + 0.4 * sp / SPEEDS[cfg.speed].shot);
    sendState(true);
  }
  function flash(p, ok, t) { flashes.push({ slot: p.slot, ok: ok, t: t }); }

  // where a shot let go now would fly (the curve, the air; walls aside) — shown while the puck is held
  function preview(p) {
    var sd = sides[p.side], sp = SPEEDS[cfg.speed].shot * (1 + SHOT_UP * clamp(p.grip.at[1], -1, 1));
    var pvx = p.pad.vu * sd.ux, pvy = p.pad.vu * sd.uy;
    var dx = sd.nx * sp + pvx * 0.5, dy = sd.ny * sp + pvy * 0.5, n = Math.hypot(dx, dy) || 1;
    var vx = dx / n * sp, vy = dy / n * sp, side = (-vy * sd.ux + vx * sd.uy) >= 0 ? 1 : -1;
    var s = clamp(p.grip.at[0], -1, 1) * side, q = at(sd, p.pad.u, V0 + PD + R + 0.006), x = q[0], y = q[1], out = [];
    for (var i = 0; i < 90; i++) {
      var h = 1 / 90;
      vx += KM * s * -vy * h; vy += KM * s * vx * h;
      s *= Math.exp(-SPIN_DECAY * h);
      x += vx * h; y += vy * h;
      if (x < ar.x0 + R || x > ar.x1 - R || y < ar.y0 + R || y > ar.y1 - R) break;
      if (i % 3 === 0) out.push([x, y]);
    }
    return out;
  }

  // ---------- goals, serves, the game ----------
  function scored(sd, t) {
    var pk = puck, L = players[sd.slot];
    pk.inGoal = sd.name; pk.frozen = true; pk.vx = pk.vy = 0; pk.held = 0;
    var by = pk.owner && pk.owner !== sd.slot ? players[pk.owner] : null;
    serveTo = sd.slot;
    sound('goal', 1);
    burst(pk.x, pk.y, L ? L.color : '#ffffff', 40);
    if (!scoring()) {
      L.lost++;
      banner(phase === 'lobby' ? _('Гол!') : _('Пропущено: {n}', { n: L.lost }), 1.4);
    } else {
      L.lives = Math.max(0, L.lives - 1); L.lost++;
      if (by) by.goals++;
      if (L.lives === 0) { L.alive = false; L.outAt = ++outSeq; }
      banner(by ? _('Гол! {a} → {b}', { a: by.name, b: L.name }) : _('Автогол: {b}', { b: L.name }), 1.6);
      phase = 'goal';
    }
    goalUntil = t + GOAL_PAUSE;
    pk.owner = 0;
    sendState(true);
  }
  function serve(t, to) {
    var pk = puck;
    pk.x = A / 2; pk.y = 0.5; pk.vx = pk.vy = 0; pk.s = 0; pk.inGoal = null; pk.held = 0; pk.owner = 0; pk.frozen = true;
    var p = players[to];
    if (!p || !p.alive || !p.side) {
      var al = alive();
      p = al.length ? al[Math.floor(rand() * al.length)] : null;
    }
    serveTo = p ? p.slot : 0;
    serveAt = t + SERVE_WAIT;
    trail = [];
  }
  function launch() {
    var pk = puck, p = players[serveTo], sp = SPEEDS[cfg.speed].serve, an;
    if (p && p.side) {
      var sd = sides[p.side], q = at(sd, sd.len / 2, 0);
      an = Math.atan2(q[1] - pk.y, q[0] - pk.x) + (rand() - 0.5) * 0.4;
    } else an = rand() * Math.PI * 2;
    pk.vx = Math.cos(an) * sp; pk.vy = Math.sin(an) * sp; pk.frozen = false;
  }

  function toLobby() {
    phase = 'lobby';
    inGame().forEach(function (p) { p.lives = cfg.lives; p.alive = true; p.goals = p.lost = p.hits = p.saves = 0; p.place = 0; });
    assign(gameSlots(), false);
    serve(now(), 0);
    $('hkResults').hidden = true;
    $('hkLobby').hidden = !cfg.rules;
    $('hkCount').hidden = true;
    bar();
    sendState(true);
  }
  function start() {
    var slots = gameSlots();
    if (!slots.length) { banner(_('Нет телефонов с приложением 3.8+'), 2); return; }
    connectedList().concat(players[BOT] ? [players[BOT]] : []).forEach(function (p) {
      p.lives = cfg.lives; p.goals = p.lost = p.hits = p.saves = 0; p.alive = true; p.outAt = 0; p.place = 0;
    });
    outSeq = 0;
    assign(slots, true);
    serve(now(), 0);
    phase = 'count'; goT = now() + 3; lastCount = null;
    $('hkLobby').hidden = true; $('hkResults').hidden = true;
    bar();
    sendState(true);
  }
  function restart() { if (taken) return; if (phase === 'lobby') start(); else { toLobby(); start(); } }
  function stop() { if (phase === 'count' || phase === 'run' || phase === 'goal') toLobby(); }
  function finish() {
    phase = 'done';
    var list = inGame().slice().sort(function (a, b) {
      return (b.alive - a.alive) || (b.outAt - a.outAt) || (b.goals - a.goals) || (a.lost - b.lost);
    });
    list.forEach(function (p, i) { p.place = i + 1; });
    puck.frozen = true;
    var rows = list.map(function (p) {
      return '<tr><td>' + p.place + '</td><td><span class="dot" style="background:' + esc(p.color) + '"></span>' + esc(p.name) +
        '</td><td class="t">' + esc(_('забил {n}', { n: p.goals })) + '</td><td class="t">' + esc(_('пропустил {n}', { n: p.lost })) +
        '</td><td class="t">' + esc(_('отбил {n}', { n: p.saves })) + '</td></tr>';
    }).join('');
    put($('hkResults'), '<div class="hk-card hk-res"><h2>🏆 ' + esc(_('Победил: {n}', { n: list[0] ? list[0].name : '—' })) +
      '</h2><table>' + rows + '</table><button class="btn primary" data-act="again" type="button">↻ ' + esc(_('Ещё раз')) +
      '</button><button class="btn" data-act="lobby" type="button">' + esc(_('К разминке')) + '</button></div>');
    $('hkResults').hidden = false;
    sound('goal', 1);
    bar();
    sendState(true);
  }

  function tick(t, dt) {
    if (phase === 'count') {
      var left = Math.ceil(goT - t);
      if (left !== lastCount) {
        lastCount = left;
        if (left > 0) { put($('hkCount'), String(left)); $('hkCount').hidden = false; sound('beep', 0.6); }
      }
      if (t >= goT) { $('hkCount').hidden = true; phase = 'run'; serveAt = t + 0.3; sound('beep', 1); sendState(true); }
    }
    if (phase === 'goal' || (phase === 'lobby' || phase === 'run') && puck.inGoal) {
      if (t >= goalUntil) {
        if (scoring() && alive().length <= 1) finish();
        else {
          if (phase === 'goal') phase = 'run';
          serve(t, serveTo);
        }
        sendState(true);
      }
    }
    if ((phase === 'lobby' || phase === 'run') && puck.frozen && !puck.inGoal && t >= serveAt && (gamers.length || phase === 'run')) launch();
    voiceTick(t);
    if (phase !== 'done') { physics(t, dt); stallCheck(t, dt); }
    else puck.boost = 0;
    // the trail and the boost's puffs of air
    if (!puck.frozen || puck.held) {
      trail.push([puck.x, puck.y, t]);
      while (trail.length && t - trail[0][2] > 0.18) trail.shift();
    }
    if (puck.boost > 0 && rand() < 0.9) {
      var sp = Math.hypot(puck.vx, puck.vy) || 1;
      parts.push({ x: puck.x - puck.vx / sp * R, y: puck.y - puck.vy / sp * R, vx: -puck.vx / sp * 0.25 + (rand() - 0.5) * 0.25,
                   vy: -puck.vy / sp * 0.25 + (rand() - 0.5) * 0.25, t: t, life: 0.45 + rand() * 0.3,
                   r: 0.012 + 0.02 * puck.boost * rand(), c: cv_(puck.owner), puff: true });
    }
    parts = parts.filter(function (q) { q.x += q.vx * dt; q.y += q.vy * dt; q.vx *= 0.96; q.vy *= 0.96; return t - q.t < q.life; });
    flashes = flashes.filter(function (f) { return t - f.t < 0.5; });
    whoosh(puck.boost);
  }

  function burst(x, y, color, n) {
    var t = now();
    for (var i = 0; i < n; i++) {
      var a = rand() * Math.PI * 2, s = 0.2 + rand() * 0.8;
      parts.push({ x: x, y: y, vx: Math.cos(a) * s, vy: Math.sin(a) * s, t: t, life: 0.5 + rand() * 0.6, r: 0.004 + rand() * 0.006, c: color });
    }
  }

  // ---------- the voice: a raspberry speeds the puck up ----------
  // the server's clock to this page's: the smallest gap between "now" in a message and its arrival over the last
  // messages (a page busy for a moment gets them late, which says nothing about the clocks)
  var clk = { off: null, recent: [] };
  function serverOffset(d) {
    clk.recent.push(d);
    if (clk.recent.length > 30) clk.recent.shift();
    if (clk.off == null || d < clk.off) clk.off = d;
    else if (clk.recent.length >= 30 && Math.min.apply(null, clk.recent) - clk.off > 1) clk.off = Math.min.apply(null, clk.recent);
    return clk.off;
  }
  function onVoice(m) {
    var p = players[m.slot];
    if (!p || !m.f || !m.f.length) return;
    var at = now(), off = serverOffset(at - m.now);
    p.lags.push(at - (m.f[0][0] + off));
    if (p.lags.length > 20) p.lags.shift();
    p.lag = clamp(Math.max.apply(null, p.lags) + 0.03, 0.05, 1.5);
    for (var i = 0; i < m.f.length; i++) {
      var r = m.f[i];
      var f = { t: Math.max(r[0] + off, p.lastFt + 0.001), m: r[1], db: r[2], lo: r.length > 3 ? r[3] : null, ro: r.length > 4 ? r[4] : null };
      p.lastFt = f.t;
      p.fr.push(f); p.vq.push(f);
    }
    if (p.fr.length > 500) p.fr.splice(0, p.fr.length - 300);
    if (p.vq.length > 300) p.vq.splice(0, p.vq.length - 100);
    p.heardAt = now();
  }
  function loudestNear(p, t) {
    var a = p.fr, lo = 0, hi = a.length, best = null;
    while (lo < hi) { var mid = (lo + hi) >> 1; if (a[mid].t < t - BLEED_WIN) lo = mid + 1; else hi = mid; }
    for (var i = lo; i < a.length && a[i].t <= t + BLEED_WIN; i++) if (best == null || a[i].db > best.db) best = a[i];
    return best;
  }
  function heardElsewhere(f, p) {
    var others = connectedList();
    for (var i = 0; i < others.length; i++) {
      if (others[i] === p) continue;
      var b = loudestNear(others[i], f.t);
      if (b && b.db >= f.db + BLEED_DB) return true;
    }
    return false;
  }
  function pct(a, q) {
    var s = a.slice().sort(function (x, y) { return x - y; });
    return s[Math.min(s.length - 1, Math.floor(q / 100 * s.length))];
  }
  function voiceFrame(p, f) {
    p.dbs.push(f.db);
    if (p.dbs.length > 600) p.dbs.shift();
    if (p.floor == null || ++p.nf % 20 === 0) p.floor = pct(p.dbs, 15);
    var over = Math.max(GATE_DB, p.floor + OVER_DB);
    var timbre = cfg.boost === 'any' || f.lo == null ||
      (f.lo >= LOW_MIN && (f.m == null || (f.ro != null && f.ro >= ROUGH_MIN)));
    if (f.db > over && timbre && !heardElsewhere(f, p)) {
      if (!p.run) p.start = f.t;
      p.run = f.t - p.start + 0.01; p.miss = 0;
      p.str += (clamp((f.db - over) / 15 + 0.25, 0.25, 1) - p.str) * 0.3;
    } else if (p.run && ++p.miss > GAP_FRAMES) {
      p.run = 0; p.miss = 0;
    }
    var need = START_S[cfg.boost === 'any' ? 'any' : 'puff'];
    p.puffOn = p.run >= need;
    p.puffLen = p.puffOn ? p.run - need : 0;
  }
  function voiceTick(t) {
    var list = connectedList(), delay = PROC_MIN;
    list.forEach(function (o) { delay = Math.max(delay, o.lag + BLEED_WIN); });
    delay = Math.min(delay, PROC_MAX);
    list.forEach(function (p) {
      while (p.vq.length && p.vq[0].t <= t - delay) voiceFrame(p, p.vq.shift());
      if (t - p.heardAt > 0.4 + delay) { p.run = 0; p.puffOn = false; }
      var want = p.puffOn && cfg.boost !== 'off' ? p.str : 0;
      p.puff += (want - p.puff) * (want > p.puff ? 0.5 : 0.25);
      if (p.puff < 0.01) p.puff = 0;
    });
  }

  // ---------- drawing ----------
  function S(v) { return v * H * K; }
  function drawBg() {
    var c = document.createElement('canvas'); c.width = cv.width; c.height = cv.height;
    var b = c.getContext('2d');
    var gr = b.createRadialGradient(cv.width / 2, cv.height / 2, 0, cv.width / 2, cv.height / 2, cv.width * 0.7);
    gr.addColorStop(0, '#0d2340'); gr.addColorStop(1, '#050b18');
    b.fillStyle = gr; b.fillRect(0, 0, c.width, c.height);
    // the table: a little lighter, rounded, with its air holes
    b.save();
    rr(b, S(ar.x0), S(ar.y0), S(ar.x1 - ar.x0), S(ar.y1 - ar.y0), S(0.03));
    var tg = b.createLinearGradient(0, S(ar.y0), 0, S(ar.y1));
    tg.addColorStop(0, '#12355f'); tg.addColorStop(1, '#0c2747');
    b.fillStyle = tg; b.fill();
    b.clip();
    b.fillStyle = 'rgba(255,255,255,0.07)';
    var step = 0.045;
    for (var x = ar.x0 + step / 2; x < ar.x1; x += step) {
      for (var y = ar.y0 + step / 2; y < ar.y1; y += step) { b.beginPath(); b.arc(S(x), S(y), S(0.0035), 0, Math.PI * 2); b.fill(); }
    }
    // the middle: a circle and the cross lines
    b.strokeStyle = 'rgba(160,200,255,0.18)'; b.lineWidth = S(0.004);
    b.beginPath(); b.arc(S(A / 2), S(0.5), S(0.14), 0, Math.PI * 2); b.stroke();
    b.beginPath(); b.moveTo(S(A / 2), S(ar.y0)); b.lineTo(S(A / 2), S(ar.y1)); b.stroke();
    b.restore();
    bg = c;
  }
  function rr(c, x, y, w, h, r) {
    c.beginPath(); c.moveTo(x + r, y); c.arcTo(x + w, y, x + w, y + h, r); c.arcTo(x + w, y + h, x, y + h, r);
    c.arcTo(x, y + h, x, y, r); c.arcTo(x, y, x + w, y, r); c.closePath();
  }
  function line(a, b) { g.beginPath(); g.moveTo(S(a[0]), S(a[1])); g.lineTo(S(b[0]), S(b[1])); g.stroke(); }

  function draw(t) {
    if (!W) return;
    if (!bg) drawBg();
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.drawImage(bg, 0, 0);
    drawGoals(t);
    drawWalls();
    inGame().forEach(function (p) { drawInfo(p, t); });
    drawParts(t);
    inGame().forEach(function (p) { drawPaddle(p, t); });
    if (puck.held && players[puck.held]) drawPreview(players[puck.held]);
    drawPuck(t);
  }
  function drawWalls() {
    g.lineCap = 'round';
    for (var name in sides) {
      var sd = sides[name], open = goalOpen(sd), g0 = sd.len / 2 - goalW() / 2, g1 = sd.len / 2 + goalW() / 2;
      g.strokeStyle = '#cfe3ff'; g.lineWidth = S(0.008);
      g.shadowColor = 'rgba(120,180,255,0.6)'; g.shadowBlur = S(0.015);
      if (open) { line(at(sd, 0, 0), at(sd, g0, 0)); line(at(sd, g1, 0), at(sd, sd.len, 0)); }
      else line(at(sd, 0, 0), at(sd, sd.len, 0));
      g.shadowBlur = 0;
      if (sd.slot && !open) {                // a player out: its goal boarded up in grey
        g.strokeStyle = 'rgba(140,140,150,0.8)'; g.lineWidth = S(0.012);
        line(at(sd, g0, -0.004), at(sd, g1, -0.004));
      }
    }
  }
  function drawGoals(t) {
    for (var name in sides) {
      var sd = sides[name];
      if (!goalOpen(sd)) continue;
      var c = cv_(sd.slot), g0 = sd.len / 2 - goalW() / 2, g1 = sd.len / 2 + goalW() / 2, d = -M * 0.8;
      var q = [at(sd, g0, 0), at(sd, g1, 0), at(sd, g1, d), at(sd, g0, d)];
      g.fillStyle = 'rgba(0,0,0,0.35)';
      g.beginPath(); q.forEach(function (p, i) { if (i) g.lineTo(S(p[0]), S(p[1])); else g.moveTo(S(p[0]), S(p[1])); }); g.closePath(); g.fill();
      g.save(); g.clip();
      g.strokeStyle = c; g.globalAlpha = 0.35; g.lineWidth = S(0.002);       // the net
      for (var u = g0; u <= g1 + 1e-6; u += 0.02) line(at(sd, u, 0), at(sd, u, d));
      for (var v = 0; v >= d; v -= 0.015) line(at(sd, g0, v), at(sd, g1, v));
      g.restore();
      g.globalAlpha = 1;
      var hot = puck.inGoal === name && phase !== 'lobby' ? 0.5 + 0.5 * Math.sin(t * 20) : 0;
      g.strokeStyle = c; g.lineWidth = S(0.01 + 0.006 * hot);
      g.shadowColor = c; g.shadowBlur = S(0.02 + 0.03 * hot);
      line(at(sd, g0, 0), at(sd, g1, 0));
      g.shadowBlur = 0;
      [g0, g1].forEach(function (gu) { var p = at(sd, gu, 0); g.fillStyle = '#ffffff'; g.beginPath(); g.arc(S(p[0]), S(p[1]), S(0.008), 0, Math.PI * 2); g.fill(); });
    }
  }
  // the player's name, lives and voice meter, faint, in front of its goal
  function drawInfo(p, t) {
    var sd = sides[p.side];
    if (!sd) return;
    var q = at(sd, sd.len / 2, 0.15);
    g.save();
    g.globalAlpha = p.alive ? 0.7 : 0.3;
    g.textAlign = 'center'; g.textBaseline = 'middle';
    g.font = '800 ' + S(0.032) + 'px system-ui, sans-serif';
    g.fillStyle = p.color;
    g.fillText(p.name + (p.connected ? '' : ' ⚠'), S(q[0]), S(q[1] - 0.022));
    g.font = '700 ' + S(0.028) + 'px system-ui, sans-serif';
    var lifeTxt = !scoring() ? (p.lost ? _('пропущено {n}', { n: p.lost }) : '') : (p.alive ? new Array(p.lives + 1).join('♥') : _('выбыл'));
    g.fillStyle = '#ff6b8a';
    g.fillText(lifeTxt, S(q[0]), S(q[1] + 0.014));
    if (cfg.boost !== 'off') {                      // the boost meter: a bar, lit while the voice speeds the puck
      var w = 0.12, y = q[1] + 0.045;
      g.fillStyle = 'rgba(255,255,255,0.12)'; rr(g, S(q[0] - w / 2), S(y), S(w), S(0.012), S(0.006)); g.fill();
      if (p.puff > 0) {
        g.fillStyle = puck.owner === p.slot ? '#f5b942' : '#7d8597';
        rr(g, S(q[0] - w / 2), S(y), S(w * p.puff), S(0.012), S(0.006)); g.fill();
        g.font = S(0.03) + 'px system-ui, sans-serif';
        g.fillText('💨', S(q[0] + w / 2 + 0.025), S(y + 0.006));
      }
    }
    g.restore();
  }
  function drawPaddle(p, t) {
    if (!p.side) return;
    var poly = padPoly(p);
    g.save();
    g.globalAlpha = p.alive ? 1 : 0.3;
    g.beginPath();
    poly.forEach(function (q, i) { if (i) g.lineTo(S(q[0]), S(q[1])); else g.moveTo(S(q[0]), S(q[1])); });
    g.closePath();
    g.shadowColor = p.color; g.shadowBlur = S(p.grip.on && p.alive ? 0.035 : 0.015);
    g.fillStyle = p.color; g.fill();
    g.shadowBlur = 0;
    g.lineWidth = S(0.004); g.strokeStyle = 'rgba(255,255,255,0.75)'; g.stroke();
    // a lighter stripe along its front
    var sd = sides[p.side], a = at(sd, p.pad.u - PT / 2 + 0.008, V0 + PD - 0.008), b = at(sd, p.pad.u + PT / 2 - 0.008, V0 + PD - 0.008);
    g.strokeStyle = 'rgba(255,255,255,0.45)'; g.lineWidth = S(0.004); line(a, b);
    g.restore();
    // the button: waiting for the puck (a ring), caught (green), missed (grey)
    var c = at(sd, p.pad.u, V0 + PD / 2);
    if (p.grip.pressT != null) {
      g.strokeStyle = 'rgba(255,255,255,0.8)'; g.lineWidth = S(0.004);
      g.beginPath(); g.arc(S(c[0]), S(c[1]), S(PW / 2 + CATCH_GAP), 0, Math.PI * 2); g.stroke();
    }
    flashes.forEach(function (f) {
      if (f.slot !== p.slot) return;
      var k = (t - f.t) / 0.5;
      g.strokeStyle = f.ok ? 'rgba(60,207,122,' + (1 - k) + ')' : 'rgba(170,170,180,' + (1 - k) + ')';
      g.lineWidth = S(0.006);
      g.beginPath(); g.arc(S(c[0]), S(c[1]), S(PW / 2 + 0.005 + k * 0.03), 0, Math.PI * 2); g.stroke();
      if (!f.ok) {
        g.font = '900 ' + S(0.04) + 'px system-ui, sans-serif'; g.textAlign = 'center'; g.textBaseline = 'middle';
        g.fillStyle = 'rgba(200,200,210,' + (1 - k) + ')';
        var m = at(sd, p.pad.u, V0 + PD + 0.06);
        g.fillText('✕', S(m[0]), S(m[1]));
      }
    });
  }
  function drawPreview(p) {
    var pts = preview(p);
    g.fillStyle = p.color;
    pts.forEach(function (q, i) {
      g.globalAlpha = 0.85 * (1 - i / pts.length);
      g.beginPath(); g.arc(S(q[0]), S(q[1]), S(0.006), 0, Math.PI * 2); g.fill();
    });
    g.globalAlpha = 1;
  }
  function drawPuck(t) {
    var pk = puck;
    if (phase === 'done') return;
    if (pk.frozen && !pk.held && !pk.inGoal && Math.sin(t * 16) < 0) return;    // blinking before a serve
    var oc = pk.owner ? cv_(pk.owner) : '#9aa4b8';
    for (var i = 0; i < trail.length; i++) {                 // the trail
      var q = trail[i], k = i / trail.length;
      g.fillStyle = oc; g.globalAlpha = 0.25 * k;
      g.beginPath(); g.arc(S(q[0]), S(q[1]), S(R * (0.4 + 0.6 * k)), 0, Math.PI * 2); g.fill();
    }
    g.globalAlpha = 1;
    g.fillStyle = 'rgba(0,0,0,0.45)';
    g.beginPath(); g.arc(S(pk.x + 0.006), S(pk.y + 0.008), S(R), 0, Math.PI * 2); g.fill();
    var gr = g.createRadialGradient(S(pk.x - R * 0.3), S(pk.y - R * 0.3), S(R * 0.1), S(pk.x), S(pk.y), S(R));
    gr.addColorStop(0, '#3a3f4b'); gr.addColorStop(1, '#101218');
    g.fillStyle = gr;
    g.beginPath(); g.arc(S(pk.x), S(pk.y), S(R), 0, Math.PI * 2); g.fill();
    g.lineWidth = S(0.006); g.strokeStyle = oc;
    g.shadowColor = oc; g.shadowBlur = S(pk.boost ? 0.04 : 0.012);
    g.stroke();
    g.shadowBlur = 0;
    // a stripe that turns with the spin
    g.strokeStyle = 'rgba(255,255,255,0.55)'; g.lineWidth = S(0.004);
    g.beginPath();
    g.moveTo(S(pk.x + Math.cos(pk.rot) * R * 0.65), S(pk.y + Math.sin(pk.rot) * R * 0.65));
    g.lineTo(S(pk.x - Math.cos(pk.rot) * R * 0.65), S(pk.y - Math.sin(pk.rot) * R * 0.65));
    g.stroke();
    if (pk.held) {                                          // how long it may still be held: an arc running out
      var left = clamp(1 - (t - pk.holdT) / HOLD_MAX, 0, 1);
      g.strokeStyle = left > 0.3 ? '#3ccf7a' : '#ff5c5c'; g.lineWidth = S(0.005);
      g.beginPath(); g.arc(S(pk.x), S(pk.y), S(R + 0.01), -Math.PI / 2, -Math.PI / 2 + left * Math.PI * 2); g.stroke();
    }
  }
  function drawParts(t) {
    parts.forEach(function (q) {
      var k = (t - q.t) / q.life;
      g.globalAlpha = q.puff ? 0.45 * (1 - k) : 1 - k;
      g.fillStyle = q.puff ? '#d8e2f0' : q.c;
      g.beginPath(); g.arc(S(q.x), S(q.y), S(q.puff ? q.r * (1 + k * 1.5) : q.r), 0, Math.PI * 2); g.fill();
    });
    g.globalAlpha = 1;
  }

  // ---------- the bar, the lobby ----------
  function bar() {
    var running = phase === 'count' || phase === 'run' || phase === 'goal';
    var b = $('hkStart');
    b.textContent = running ? '■ ' + _('Стоп') : '▶ ' + _('Старт');
    b.className = running ? 'btn hk-stop' : 'btn primary';
    $('hkRestart').hidden = phase === 'lobby';
  }
  function lobbyInfo() {
    if (phase !== 'lobby' || $('hkLobby').hidden) return;
    var list = connectedList();
    if (list.length && gamers.indexOf(BOT) >= 0) list = list.concat([players[BOT]]);
    put($('hkWho'), list.length ? list.map(function (p) {
      var where = { left: _('слева'), right: _('справа'), bottom: _('снизу'), top: _('сверху') }[p.side];
      var tail = !p.app ? '<span class="warn">' + esc(_('обновите приложение до 3.8')) + '</span>'
        : gamers.indexOf(p.slot) >= 0 ? '<span class="ok">' + esc(_('ворота {w}', { w: where })) + '</span>'
        : '<span class="warn">' + esc(_('мест нет')) + '</span>';
      return '<span class="hk-chip"><span class="dot" style="background:' + esc(p.color) + '"></span>' + esc(p.name) + tail + '</span>';
    }).join('') : '<span class="hk-hint">' + esc(_('Пока ни одного телефона')) + '</span>');
  }
  var bannerT = null;
  function banner(text, secs) {
    var b = $('hkBanner');
    b.textContent = text; b.hidden = false;
    clearTimeout(bannerT);
    bannerT = setTimeout(function () { b.hidden = true; }, secs * 1000);
  }

  // ---------- the server ----------
  var ws = null, retry = null, lastSent = 0;
  // another screen opened the game and took it (the server runs a game on one page): this one stands by, quiet —
  // no state, no voice — until "play here"
  var taken = false;
  function connect() {
    try { ws = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/ws/stage'); }
    catch (e) { retry = setTimeout(connect, 2000); return; }
    var me = ws;
    ws.onopen = function () {
      if (taken) return;
      send({ type: 'listen', slot: null, 'for': 'hockey' });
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
    var p = m.slot != null ? players[m.slot] : null;
    if (m.type === 'phones') onPhones(m.list || []);
    else if (m.type === 'voice') onVoice(m);
    else if (m.type === 'paddle' && p) { p.tilt = m.tilt; p.tiltAt = now(); }
    else if (m.type === 'grip' && p) onGrip(p, m.on, m.at || [0, 0]);
    else if (m.type === 'hockey_cmd' && m.cmd === 'start') { if (phase === 'lobby' || phase === 'done') restart(); }
    else if (m.type === 'hockey_taken') standBy();
  }
  function standBy() {
    taken = true;
    send({ type: 'listen', off: true });
    if (phase !== 'lobby') toLobby();
    inGame().forEach(function (p) { p.tilt = null; p.puff = 0; if (p.grip.on) onGrip(p, false, [0, 0]); });
    $('hkTaken').hidden = false;
  }
  function takeBack() {
    taken = false;
    $('hkTaken').hidden = true;
    send({ type: 'listen', slot: null, 'for': 'hockey' });
    sendState(true, true);
  }
  function onGrip(p, on, where) {
    var t = now(), gr = p.grip;
    gr.at = [clamp(+where[0] || 0, -1, 1), clamp(+where[1] || 0, -1, 1)];
    if (on && !gr.on) {                       // pressed: a catch, if the puck is near (or comes near at once)
      gr.on = true;
      if (t < gr.cool || !p.alive || gamers.indexOf(p.slot) < 0) gr.dead = true;
      else { gr.dead = false; gr.pressT = t; }
    } else if (!on && gr.on) {                // let go: the shot
      gr.on = false; gr.pressT = null;
      if (puck.held === p.slot && !gr.dead) shoot(p, t);
      gr.dead = false;
    }
  }
  function onPhones(list) {
    var seen = {};
    list.forEach(function (x) {
      if (!x.connected) return;
      var p = players[x.slot] || (players[x.slot] = newPlayer(x.slot));
      p.name = x.name || _('Игрок {n}', { n: x.slot }); p.color = x.color || '#ffffff';
      p.connected = true; p.app = !!x.hockey;
      seen[x.slot] = true;
    });
    Object.keys(players).forEach(function (k) { if (!seen[k] && !players[k].bot) players[k].connected = false; });
    regroup();
    sendState(true);
  }
  // in the warm-up the players follow who is here (the bot comes for a phone alone and goes when a second one comes)
  function regroup() {
    if (phase !== 'lobby') return;
    var slots = gameSlots();
    if (slots.join() !== gamers.join()) {
      assign(slots, false);
      if (!puck.held && puck.frozen && !puck.inGoal) serve(now(), 0);
    }
  }
  function sendState(force, take) {
    var t = now();
    if (taken || (!force && t - lastSent < 0.25)) return;
    lastSent = t;
    var ps = {};
    inGame().forEach(function (p) {
      if (p.bot) return;
      ps[p.slot] = { side: p.side, lives: p.lives, goals: p.goals, lost: p.lost, place: p.place, alive: p.alive,
                     hold: puck.held === p.slot ? Math.round(Math.max(0, HOLD_MAX - (t - puck.holdT)) * 10) / 10 : null,
                     own: puck.owner === p.slot && !puck.held, puff: r2(p.puff), hits: p.hits };
    });
    send({ type: 'hockey', id: SID, take: !!take, phase: phase, lives: cfg.lives, tilt: cfg.tilt, goal: goalW(), bot: gamers.indexOf(BOT) >= 0, a: Math.round((ar.x1 - ar.x0) / (ar.y1 - ar.y0) * 1000) / 1000,
           players: ps });
  }

  // ---------- sound ----------
  var ac = null, master = null, noise = null, wh = null;
  function audio() {
    if (!cfg.sound) return null;
    if (!ac) {
      try {
        ac = new (window.AudioContext || window.webkitAudioContext)();
        master = ac.createGain(); master.gain.value = 0.6; master.connect(ac.destination);
        var n = ac.createBuffer(1, ac.sampleRate, ac.sampleRate), d = n.getChannelData(0);
        for (var i = 0; i < d.length; i++) d[i] = rand() * 2 - 1;
        noise = n;
      } catch (e) { ac = null; return null; }
    }
    if (ac.state === 'suspended') ac.resume();
    return ac;
  }
  function tone(f, dur, vol, type, t0) {
    var o = ac.createOscillator(), gn = ac.createGain(), t = (t0 || ac.currentTime);
    o.type = type || 'sine'; o.frequency.setValueAtTime(f, t);
    gn.gain.setValueAtTime(vol, t); gn.gain.exponentialRampToValueAtTime(0.0005, t + dur);
    o.connect(gn); gn.connect(master); o.start(t); o.stop(t + dur + 0.02);
    return o;
  }
  function hiss(dur, vol, freq, q) {
    var s = ac.createBufferSource(), f = ac.createBiquadFilter(), gn = ac.createGain(), t = ac.currentTime;
    s.buffer = noise; f.type = 'bandpass'; f.frequency.value = freq; f.Q.value = q || 1;
    gn.gain.setValueAtTime(vol, t); gn.gain.exponentialRampToValueAtTime(0.0005, t + dur);
    s.connect(f); f.connect(gn); gn.connect(master); s.start(t, rand() * 0.5); s.stop(t + dur + 0.02);
  }
  // the TV keeps off the low notes: the phones' microphones would take a low thump for a raspberry
  function sound(kind, v) {
    if (!cfg.sound || !audio()) return;
    v = clamp(v == null ? 1 : v, 0.1, 1);
    if (kind === 'tock') { tone(1300, 0.06, 0.35 * v, 'triangle'); hiss(0.04, 0.25 * v, 3000, 2); }
    else if (kind === 'clack') { tone(900, 0.05, 0.2 * v, 'square'); hiss(0.03, 0.15 * v, 2500, 2); }
    else if (kind === 'shot') { tone(700, 0.09, 0.4 * v, 'triangle'); hiss(0.12, 0.35 * v, 2200, 0.8); }
    else if (kind === 'catch') { tone(880, 0.08, 0.3 * v, 'sine'); tone(1320, 0.1, 0.2 * v, 'sine', ac.currentTime + 0.05); }
    else if (kind === 'beep') tone(v >= 1 ? 1320 : 880, 0.18, 0.3, 'sine');
    else if (kind === 'goal') {
      [988, 1319, 1568, 1976].forEach(function (f, i) { tone(f, 0.35, 0.3, 'triangle', ac.currentTime + i * 0.09); });
    }
  }
  // the boost: rushing air while the voice speeds the puck up
  function whoosh(level) {
    if (!cfg.sound || !ac) return;
    if (!wh && level > 0) {
      var s = ac.createBufferSource(), f = ac.createBiquadFilter(), gn = ac.createGain();
      s.buffer = noise; s.loop = true; f.type = 'bandpass'; f.frequency.value = 2600; f.Q.value = 0.7; gn.gain.value = 0;
      s.connect(f); f.connect(gn); gn.connect(master); s.start();
      wh = { s: s, f: f, g: gn };
    }
    if (wh) {
      wh.g.gain.setTargetAtTime(level * 0.35, ac.currentTime, 0.05);
      wh.f.frequency.setTargetAtTime(2200 + level * 1800, ac.currentTime, 0.1);
    }
  }

  // ---------- the loop ----------
  var last = now();
  function loop() {
    var t = now(), dt = clamp(t - last, 0, 0.05);
    last = t;
    layout(false);
    tick(t, dt);
    draw(t);
    lobbyInfo();
    sendState(false);
    requestAnimationFrame(loop);
  }

  // ---------- controls ----------
  var sel = { lives: $('hkLives'), speed: $('hkSpeed'), goal: $('hkGoal'), tilt: $('hkTilt'), boost: $('hkBoost'), bot: $('hkBot') };
  sel.bot.value = cfg.bot;
  sel.bot.onchange = function () { cfg.bot = this.value; save(); this.blur(); regroup(); sendState(true); };
  sel.lives.value = String(cfg.lives); sel.speed.value = cfg.speed; sel.tilt.value = String(cfg.tilt); sel.boost.value = cfg.boost;
  sel.lives.onchange = function () {
    cfg.lives = +this.value; save(); this.blur();
    if (phase === 'lobby' || phase === 'done') inGame().forEach(function (p) { p.lives = cfg.lives; });
    sendState(true);
  };
  sel.speed.onchange = function () { cfg.speed = this.value; save(); this.blur(); };
  sel.goal.value = cfg.goal;
  sel.goal.onchange = function () { cfg.goal = this.value; save(); this.blur(); sendState(true); };
  sel.tilt.onchange = function () { cfg.tilt = +this.value; save(); this.blur(); sendState(true); };
  sel.boost.onchange = function () { cfg.boost = this.value; save(); this.blur(); };
  function soundBtn() { $('hkSound').textContent = cfg.sound ? '🔊' : '🔇'; }
  soundBtn();
  $('hkSound').onclick = function () {
    cfg.sound = !cfg.sound; save(); soundBtn(); this.blur();
    if (cfg.sound) audio(); else if (wh) { wh.g.gain.value = 0; }
  };
  $('hkStart').onclick = function () { this.blur(); if (phase === 'count' || phase === 'run' || phase === 'goal') stop(); else restart(); };
  $('hkRestart').onclick = function () { this.blur(); restart(); };
  $('hkTake').onclick = function () { this.blur(); takeBack(); };
  $('hkFull').onclick = function () {
    this.blur();
    if (document.fullscreenElement) document.exitFullscreen(); else document.documentElement.requestFullscreen().catch(function () { /* ignore */ });
  };
  // the rules card: a click on the field hides it (to warm up), the "?" key or a click on the title brings it back
  $('hkLobby').onclick = function (e) { if (!e.target.closest('.hk-card')) { cfg.rules = false; save(); this.hidden = true; } };
  document.querySelector('.hk-title').onclick = function () {
    if (phase === 'lobby') { cfg.rules = $('hkLobby').hidden; save(); $('hkLobby').hidden = !cfg.rules; }
  };
  document.querySelector('.hk-title').style.cursor = 'pointer';
  document.querySelector('.hk-title').title = _('Показать или скрыть правила');
  $('hkResults').onclick = function (e) {
    var b = e.target.closest('[data-act]');
    if (!b) return;
    if (b.dataset.act === 'again') restart(); else toLobby();
  };
  document.addEventListener('pointerdown', function () { audio(); }, { once: true });
  document.addEventListener('keydown', function (e) {
    if (e.target.tagName === 'SELECT' || e.target.tagName === 'INPUT') return;
    if (taken) { if (e.key === 'Enter') { e.preventDefault(); takeBack(); } return; }
    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); if (phase === 'lobby' || phase === 'done') restart(); }
    else if (e.code === 'KeyR') { if (phase !== 'lobby') restart(); }
    else if (e.key === 'Escape') { if (phase === 'done') toLobby(); else stop(); }
    else if (e.key === '?' || e.code === 'KeyH') {
      if (phase === 'lobby') { cfg.rules = $('hkLobby').hidden; save(); $('hkLobby').hidden = !cfg.rules; }
    }
  });
  window.addEventListener('resize', function () { layout(true); });

  fetch('/api/live/join').then(function (r) { return r.json(); }).then(function (j) {
    $('hkQr').src = j.qr; $('hkUrl').textContent = j.url;
  }).catch(function () { /* the QR is a convenience */ });

  // a test hook: what is going on (read-only)
  window.__hockey = function () {
    return { phase: phase, a: A, gamers: gamers.slice(), cfg: { speed: cfg.speed, goal: cfg.goal, goalW: goalW(), bot: cfg.bot },
             puck: { x: r2(puck.x), y: r2(puck.y), vx: r2(puck.vx), vy: r2(puck.vy), s: r2(puck.s), owner: puck.owner,
                     held: puck.held, frozen: puck.frozen, inGoal: puck.inGoal, boost: r2(puck.boost), stall: r2(puck.stall),
                     turns: puck.turns },
             players: inGame().map(function (p) {
               return { slot: p.slot, name: p.name, side: p.side, u: r2(p.pad.u), len: p.side ? r2(sides[p.side].len) : 0,
                        tilt: p.tilt, lives: p.lives,
                        alive: p.alive, goals: p.goals, lost: p.lost, hits: p.hits, saves: p.saves, place: p.place,
                        grip: { on: p.grip.on, at: p.grip.at, cool: p.grip.cool > now() },
                        puff: r2(p.puff), run: r2(p.run), floor: p.floor == null ? null : Math.round(p.floor), connected: p.connected };
             }) };
  };

  // a test hook (with ?test only): put the puck somewhere, going some way, someone's
  if (/[?&]test\b/.test(location.search)) window.__hockeyPut = function (o) {
    var pk = puck;
    pk.x = o.x; pk.y = o.y; pk.vx = o.vx; pk.vy = o.vy; pk.s = 0; pk.owner = o.owner || 0;
    pk.held = 0; pk.frozen = false; pk.inGoal = null; pk.stall = 0;
  };

  buildSides();
  toLobby();
  connect();
  requestAnimationFrame(loop);
})();
