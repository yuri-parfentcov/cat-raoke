// Crowd sounds for the karaoke screen, made with Web Audio on the player's own context (the song's speakers):
//  - an ovation: people clapping in a room — each pair of hands its own pace, timbre, loudness and place, a room's
//    answer behind them; more people sound bigger, not louder in proportion;
//  - the spectators' maracas: beads hitting a gourd (after Perry Cook's PhISEM shakers), one shake per hit.
// Loaded before play.js, which drives them.
window.KaraokeCrowd = (function () {
  'use strict';

  // levels against the song (which plays at full scale): one 👏 (6 people) about 12 dB under a typical song, the
  // whole room shaking its phones about 7 dB under; a maracas shake about 10 dB under, bright enough to cut through
  var APPLAUSE = 2.4, MARACAS = 0.4;

  function rng(seed) {             // a small seeded random: each clapper keeps the same hands
    var s = (seed >>> 0) || 1;
    return function () { s ^= s << 13; s ^= s >>> 17; s ^= s << 5; return (s >>> 0) / 4294967296; };
  }

  function noise(ac, sec) {
    var n = Math.round(ac.sampleRate * sec), b = ac.createBuffer(1, n, ac.sampleRate), d = b.getChannelData(0);
    for (var i = 0; i < n; i++) d[i] = Math.random() * 2 - 1;
    return b;
  }

  // a room's answer: stereo noise dying away (tau), darker as it does, after a short gap
  function room(ac, sec, tau) {
    var sr = ac.sampleRate, n = Math.round(sr * sec), pre = Math.round(sr * 0.012), b = ac.createBuffer(2, n, sr);
    for (var ch = 0; ch < 2; ch++) {
      var d = b.getChannelData(ch), lp = 0;
      for (var i = pre; i < n; i++) {
        var t = (i - pre) / sr, k = Math.min(0.9, 0.2 + t * 1.5);
        lp = lp * k + (Math.random() * 2 - 1) * (1 - k);
        d[i] = lp * Math.sqrt((1 + k) / (1 - k)) * Math.exp(-t / tau);
      }
    }
    return b;
  }

  function panner(ac, pan) {
    if (!ac.createStereoPanner) return null;
    var p = ac.createStereoPanner();
    p.pan.value = pan;
    return p;
  }

  /** An ovation on ac → dest: step(now, until, n) schedules the claps of n people (fractional: the last one fading
   *  in or out) from now until `until`; call it every few tens of ms with a little ahead. */
  function Applause(ac, dest) {
    var bus = ac.createGain(), hp = ac.createBiquadFilter(), dry = ac.createGain(), wet = ac.createGain();
    var verb = ac.createConvolver(), master = ac.createGain(), comp = ac.createDynamicsCompressor();
    hp.type = 'highpass'; hp.frequency.value = 320; hp.Q.value = 0.6;     // no thump: hands, not firecrackers
    verb.buffer = room(ac, 1.6, 0.28);
    dry.gain.value = 0.7; wet.gain.value = 0.9;
    master.gain.value = APPLAUSE;
    comp.threshold.value = -30; comp.knee.value = 6; comp.ratio.value = 5; comp.attack.value = 0.0015; comp.release.value = 0.2;
    bus.connect(hp); hp.connect(dry); hp.connect(verb); verb.connect(wet);
    dry.connect(master); wet.connect(master); master.connect(comp); comp.connect(dest);
    var buf = noise(ac, 1), people = [], rnd = rng(20261218);

    function person(i) {           // the same hands every time: cupped (lower) or flat (brighter), near or far
      var r = rng(1000 + i * 7919);
      return { f: 750 + r() * 1450, q: 1.0 + r() * 1.2, pan: (r() * 2 - 1) * 0.85, amp: 0.5 + 0.5 * r(),
               period: 1 / (3.3 + r() * 1.9), tau: 0.008 + r() * 0.008, next: -1 };
    }
    function clap(p, t, a) {
      var s = ac.createBufferSource(), f = ac.createBiquadFilter(), g = ac.createGain(), pn = panner(ac, p.pan);
      s.buffer = buf;
      f.type = 'bandpass'; f.frequency.value = p.f * (0.93 + rnd() * 0.14); f.Q.value = p.q;
      g.gain.setValueAtTime(0, t);
      g.gain.linearRampToValueAtTime(a, t + 0.0008);
      g.gain.setTargetAtTime(0, t + 0.0008, p.tau);
      s.connect(f); f.connect(g);
      if (pn) { g.connect(pn); pn.connect(bus); } else g.connect(bus);
      s.start(t, rnd() * 0.9, 0.09);
    }
    function step(now, until, n) {
      var many = Math.pow(Math.max(n, 1), -0.35);       // more hands: each a little softer, all a little louder
      var k = Math.ceil(n);
      for (var i = 0; i < k; i++) {
        var p = people[i] || (people[i] = person(i)), on = Math.min(1, n - i);
        if (p.next < now - 0.2) p.next = now + rnd() * p.period;         // joins in on its own beat
        while (p.next < until) {
          clap(p, p.next, p.amp * on * many * (0.75 + rnd() * 0.5));
          p.next += p.period * (0.9 + rnd() * 0.2);
        }
      }
      for (var j = k; j < people.length; j++) people[j].next = -1;       // stopped: will rejoin off the beat
    }
    return { step: step };
  }

  // one maracas shake: bead collisions while the shake lasts, each a burst of noise, through the gourd's resonance
  function shake(ac, seed) {
    var sr = ac.sampleRate, n = Math.round(sr * 0.16), b = ac.createBuffer(1, n, sr), d = b.getChannelData(0), r = rng(seed);
    var fc = 2900 + r() * 900, bw = 1100, rad = Math.exp(-Math.PI * bw / sr);
    var a1 = -2 * rad * Math.cos(2 * Math.PI * fc / sr), a2 = rad * rad;
    var sound = 0, fall = Math.exp(-1 / (sr * 0.0015)), x1 = 0, x2 = 0, y1 = 0, y2 = 0, peak = 1e-9;
    for (var i = 0; i < n; i++) {
      var t = i / sr, energy = t < 0.01 ? t / 0.01 : Math.exp(-(t - 0.01) / 0.032);
      if (r() < 2600 * energy / sr) sound += 0.35 + 0.65 * r();        // a bead hits the gourd
      sound *= fall;
      var x = sound * (r() * 2 - 1), y = x - x2 - a1 * y1 - a2 * y2;
      x2 = x1; x1 = x; y2 = y1; y1 = y;
      d[i] = y;
      peak = Math.max(peak, Math.abs(y));
    }
    for (var k = 0; k < n; k++) d[k] /= peak;
    return b;
  }

  /** The spectators' maracas on ac → dest: hit(s 0..1 how hard, pan −1..1 where the player sits). */
  function Maracas(ac, dest) {
    var master = ac.createGain(), comp = ac.createDynamicsCompressor(), bufs = [];
    master.gain.value = MARACAS;
    comp.threshold.value = -20; comp.knee.value = 8; comp.ratio.value = 4; comp.attack.value = 0.002; comp.release.value = 0.12;
    master.connect(comp); comp.connect(dest);
    function hit(s, pan, at) {
      if (!bufs.length) for (var k = 0; k < 4; k++) bufs.push(shake(ac, 77 + k * 31));
      var src = ac.createBufferSource(), g = ac.createGain(), pn = panner(ac, pan || 0);
      src.buffer = bufs[Math.floor(Math.random() * bufs.length)];
      src.playbackRate.value = 0.92 + Math.random() * 0.16;
      g.gain.value = 0.45 + 0.55 * Math.max(0, Math.min(1, s));
      src.connect(g);
      if (pn) { g.connect(pn); pn.connect(master); } else g.connect(master);
      src.start(at === undefined ? ac.currentTime + 0.005 : at);
    }
    return { hit: hit };
  }

  return { Applause: Applause, Maracas: Maracas, shake: shake };
})();
