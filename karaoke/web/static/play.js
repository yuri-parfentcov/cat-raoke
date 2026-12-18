(function () {
  'use strict';
  var body = document.body;
  var songId = location.pathname.split('/').pop();
  var origUrl = document.getElementById('a_orig').getAttribute('src'), instUrl = document.getElementById('a_inst').getAttribute('src');
  var crawl = document.getElementById('crawl'), lyricsBox = document.getElementById('lyrics');
  var canvas = document.getElementById('notes'), ctx = canvas.getContext('2d');
  var seek = document.getElementById('seek'), timeEl = document.getElementById('time'), playBtn = document.getElementById('playbtn');
  var vocal = document.getElementById('vocal'), vocalv = document.getElementById('vocalv');
  var offsetEl = document.getElementById('offset'), offsetv = document.getElementById('offsetv');
  var bgsel = document.getElementById('bgsel'), showNotes = document.getElementById('shownotes');
  var lines = [], lineEls = [], cur = -1, offset = 0, LEAD = 1500, GRACE = 250, seeking = false;

  // ---------- audio engine ----------
  // Both tracks are decoded and played by Web Audio on ONE clock: sample-accurate, no drift. Two <audio>
  // elements (the previous approach) run separate decoders and slide apart within a minute.
  var orig = (function () {
    var ctx = null, bufO = null, bufI = null, gO = null, gI = null, srcO = null, srcI = null, analyser = null;
    var playing = false, startAt = 0, offsetAt = 0, pausedAt = 0, ready = false, loading = null, mix = 0;
    var listeners = {};
    function emit(ev) { (listeners[ev] || []).forEach(function (f) { try { f(); } catch (e) { logOnce('audio-' + ev, e); } }); }
    function ensureCtx() {
      if (!ctx) {
        ctx = new (window.AudioContext || window.webkitAudioContext)();
        gO = ctx.createGain(); gI = ctx.createGain(); gO.connect(ctx.destination); gI.connect(ctx.destination);
        // the colour-music background listens to exactly what is heard (after the vocal mix)
        analyser = ctx.createAnalyser(); analyser.fftSize = 2048; analyser.smoothingTimeConstant = 0.5;
        gO.connect(analyser); gI.connect(analyser);
        applyMix();
      }
      if (ctx.state === 'suspended') ctx.resume();
    }
    function applyMix() {
      if (!gO) return;
      var t = ctx.currentTime;
      gO.gain.setTargetAtTime(mix, t, 0.02); gI.gain.setTargetAtTime(1 - mix, t, 0.02);
    }
    function load() {
      if (loading) return loading;
      ensureCtx();
      playBtn.textContent = '…'; playBtn.title = _('загрузка дорожек');
      loading = Promise.all([fetch(origUrl), fetch(instUrl)])
        .then(function (rs) { return Promise.all(rs.map(function (r) { if (!r.ok) throw new Error('audio ' + r.status); return r.arrayBuffer(); })); })
        .then(function (bufs) { return Promise.all(bufs.map(function (b) { return ctx.decodeAudioData(b); })); })
        .then(function (d) { bufO = d[0]; bufI = d[1]; ready = true; playBtn.textContent = playing ? '❚❚' : '▶'; playBtn.title = ''; })
        .catch(function (e) { playBtn.textContent = '▶'; playBtn.title = _('ошибка загрузки аудио'); logOnce('audio', e); loading = null; throw e; });
      return loading;
    }
    function stopSources() {
      [srcO, srcI].forEach(function (x) { if (x) { x.onended = null; try { x.stop(); } catch (e) {} } });
      srcO = srcI = null;
    }
    function startSources(offset) {
      stopSources();
      srcO = ctx.createBufferSource(); srcO.buffer = bufO; srcO.connect(gO);
      srcI = ctx.createBufferSource(); srcI.buffer = bufI; srcI.connect(gI);
      var when = ctx.currentTime + 0.03;
      srcO.start(when, offset); srcI.start(when, offset);
      startAt = when; offsetAt = offset; playing = true;
      srcO.onended = function () {
        if (playing && me.currentTime >= me.duration - 0.15) { playing = false; pausedAt = me.duration; emit('pause'); emit('ended'); }
      };
    }
    var me = {
      get ready() { return ready; },
      get paused() { return !playing; },
      get duration() { return bufO ? bufO.duration : 0; },
      get currentTime() { return playing ? Math.min(me.duration, offsetAt + Math.max(0, ctx.currentTime - startAt)) : pausedAt; },
      set currentTime(t) { t = Math.max(0, Math.min(me.duration || t, t)); if (playing) startSources(t); else pausedAt = t; },
      get analyser() { return analyser; },
      audioContext: function () { ensureCtx(); return ctx; },   // for the guests' applause: the same speakers
      get sampleRate() { return ctx ? ctx.sampleRate : 48000; },
      get outputLatency() { return ctx ? (ctx.outputLatency || 0) + (ctx.baseLatency || 0) : 0; },
      get volume() { return mix; },
      set volume(v) { mix = Math.max(0, Math.min(1, v)); applyMix(); },
      play: function () {
        ensureCtx();
        return load().then(function () {
          if (playing) return;
          startSources(pausedAt >= me.duration - 0.05 ? 0 : pausedAt);
          emit('play'); setTimeout(function () { emit('playing'); }, 50);
        });
      },
      pause: function () { if (playing) { pausedAt = me.currentTime; playing = false; stopSources(); emit('pause'); } },
      preload: function () { try { return load(); } catch (e) { return Promise.reject(e); } },
      addEventListener: function (ev, f) { (listeners[ev] = listeners[ev] || []).push(f); },
      set onplay(f) { me.addEventListener('play', f); }, set onpause(f) { me.addEventListener('pause', f); },
      set onended(f) { me.addEventListener('ended', f); }
    };
    return me;
  })();

  // ---------- playlist mode: prev / next, auto-advance when the song ends ----------
  // a "sequence" is either a playlist (?pl=ID) or an explicit list of song ids (?seq=1,2,3 — e.g. "sing all
  // songs of an artist"); the server tells us what is before/after the current song
  var seqParams = (function () { var u = new URLSearchParams(location.search); var o = {}; ['pl', 'seq', 'label', 'back'].forEach(function (k) { if (u.get(k)) o[k] = u.get(k); }); return o; })();
  var plist = { active: !!(seqParams.pl || seqParams.seq), next: null, prev: null };
  function seqUrl(id) { var u = new URLSearchParams(seqParams); u.set('autoplay', '1'); return '/play/' + id + '?' + u.toString(); }
  if (plist.active) {
    var u = new URLSearchParams(seqParams); u.set('song', body.dataset.song);
    fetch('/play/nav?' + u.toString()).then(function (r) { return r.json(); }).then(function (d) {
      plist.next = d.next; plist.prev = d.prev;
      var pos = document.getElementById('pl-pos');
      if (pos) {   // next to ⏮ ⏭: "Bad Boys Blue · 1/2", under it "далее: …"
        var head = document.createElement('b'), sub = document.createElement('small');
        head.textContent = d.label + ' · ' + d.index + '/' + d.total;
        sub.textContent = d.next ? _('далее: {artist} — {title}', { artist: d.next.artist, title: d.next.title }) : _('последняя');
        pos.textContent = ''; pos.appendChild(head); pos.appendChild(sub);
        pos.title = head.textContent + ' · ' + sub.textContent;
      }
      var nb = document.getElementById('pl-next'), pb = document.getElementById('pl-prev');
      if (nb) { nb.disabled = !d.next; nb.onclick = function () { if (d.next) location.href = seqUrl(d.next.id); }; }
      if (pb) { pb.disabled = !d.prev; pb.onclick = function () { if (d.prev) location.href = seqUrl(d.prev.id); }; }
    }).catch(function (e) { logOnce('playlist', e); });
  }
  function onSongEnded() {
    setTimeout(function () {
      var shown = live.results();
      live.songEnded(playLog.done);  // into each phone singer's history ("to the end" as in the play statistics)
      function next(withResults) { if (plist.active && plist.next) countdown(withResults); }
      // the room rates the song (the phones, the /party pages) — one played at least half through; then the next one
      if (playLog.done) vote.open(live.sang(), function (opened) { next(shown || opened); });
      else next(shown);
    }, live.singing() ? 1300 : 0);
  }
  // the results card: the singers' rows (live.results) and/or the room — its ovation, reactions, rating
  function showResults() {
    var room = [fans.summary(), reacts.summary()].filter(Boolean).join('   ');
    var roomEl = document.getElementById('results-room');
    if (roomEl) { roomEl.textContent = room; roomEl.hidden = !room; }
    document.getElementById('results').hidden = false;
  }
  function countdown(withResults) {
    var n = withResults ? 10 : 5, el;
    if (withResults) el = document.getElementById('results-next');
    else {
      el = document.createElement('div');
      el.className = 'ln count'; el.style.cssText = 'position:fixed;left:0;right:0;top:40%;z-index:5;text-align:center';
      document.body.appendChild(el);
    }
    (function tickDown() {
      el.textContent = _('⏭ {artist} — {title} через {n}', { artist: plist.next.artist, title: plist.next.title, n: n });
      if (n-- <= 0) { location.href = seqUrl(plist.next.id); return; }
      setTimeout(tickDown, 1000);
    })();
  }

  // ---------- mix: original vs instrumental ----------
  function setVocal(v) {
    v = Math.max(0, Math.min(100, v | 0));
    vocal.value = v; vocalv.textContent = v + '%';
    orig.volume = v / 100;
    try { localStorage.setItem('vocal', v); } catch (e) {}
    if (live) live.report();
  }
  try { setVocal(parseInt(localStorage.getItem('vocal') || '0', 10)); } catch (e) { setVocal(0); }
  vocal.oninput = function () { setVocal(parseInt(vocal.value, 10)); };
  // lyric offset: per-song, remembered on the server (💾 writes it into the song file's #GAP)
  offset = parseInt(body.dataset.offset || '0', 10) || 0;
  var offsetTimer = null;
  function showOffset() { offsetv.textContent = (offset > 0 ? '+' : '') + offset; }
  showOffset();
  offsetEl.oninput = function () {
    offset = parseInt(offsetEl.value, 10) || 0; showOffset();
    clearTimeout(offsetTimer);
    offsetTimer = setTimeout(function () {
      fetch('/songs/' + body.dataset.song + '/offset', { method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded' }, body: 'offset=' + offset })
        .catch(function (e) { logOnce('offset', e); });
    }, 600);
  };
  document.getElementById('offset-apply').onclick = function () {
    if (!offset) return;
    fetch('/songs/' + body.dataset.song + '/offset/apply', { method: 'POST' }).then(function (r) { return r.json(); }).then(function () {
      offset = 0; offsetEl.value = 0; showOffset();
      return fetch('/songs/' + body.dataset.song + '/notes.json').then(function (r) { return r.json(); }).then(function (d) {
        lines = groupLines(d.lines); buildLines(); cur = -1; live.setNotes(lines);
      });
    }).catch(function (e) { logOnce('offset-apply', e); });
  };

  function seekTo(t) { orig.currentTime = t; yt.seek(orig.currentTime); live.report(); }
  function toggle() {
    if (orig.paused) { orig.play().then(function () { yt.play(); }); }
    else { orig.pause(); yt.pause(); }
  }
  orig.onplay = function () { playBtn.textContent = '❚❚'; };
  orig.onpause = function () { playBtn.textContent = '▶'; };
  orig.onended = function () { yt.pause(); onSongEnded(); };
  playBtn.onclick = toggle;

  // ---------- play statistics: one launch per page = first ▶; then time played and "sung to the end" ----------
  var playLog = { id: null, pending: false, acc: 0, since: 0, done: false };
  function playedSeconds() { return playLog.acc + (playLog.since ? (Date.now() - playLog.since) / 1000 : 0); }
  function sendPlayLog() {
    if (!playLog.id) return;
    var data = new URLSearchParams({ seconds: playedSeconds().toFixed(1), completed: playLog.done ? '1' : '0' });
    try { navigator.sendBeacon('/plays/' + playLog.id, data); } catch (e) { logOnce('stats-send', e); }
  }
  orig.addEventListener('play', function () {
    playLog.since = Date.now();
    if (playLog.id || playLog.pending) return;
    playLog.pending = true;
    fetch('/play/' + body.dataset.song + '/start', { method: 'POST' }).then(function (r) { return r.json(); })
      .then(function (d) { playLog.id = d.play_id; })
      .catch(function (e) { playLog.pending = false; logOnce('stats', e); });
  });
  orig.addEventListener('pause', function () {
    if (playLog.since) { playLog.acc += (Date.now() - playLog.since) / 1000; playLog.since = 0; }
    sendPlayLog();
  });
  // "to the end" only if at least half of the song was actually played (not just seeked to the last second)
  orig.addEventListener('ended', function () { if (playedSeconds() >= 0.5 * (orig.duration || 0)) { playLog.done = true; sendPlayLog(); } });
  window.addEventListener('pagehide', sendPlayLog);

  // ---------- 🚩 "needs to be redone" mark, with an optional note on what is wrong ----------
  var flagBtn = document.getElementById('flagbtn'), flagNote = document.getElementById('flagnote');
  function postFlag(params) {
    params.fmt = 'json';
    return fetch('/songs/' + body.dataset.song + '/flag', { method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded' }, body: new URLSearchParams(params).toString() })
      .then(function (r) { if (!r.ok) throw new Error('flag ' + r.status); return r.json(); })
      .then(function (d) {
        flagBtn.classList.toggle('on', d.flagged);
        flagBtn.title = d.flagged ? _('Помечена на переделку — нажмите, чтобы снять') : _('Пометить: нужно переделать');
        flagNote.hidden = !d.flagged;
        return d;
      });
  }
  flagBtn.onclick = function () {
    postFlag({ on: flagBtn.classList.contains('on') ? '0' : '1' })
      .then(function (d) { if (d.flagged) flagNote.focus(); }).catch(function (e) { logOnce('flag', e); });
  };
  flagNote.addEventListener('keydown', function (e) { if (e.key === 'Enter' || e.key === 'Escape') { e.preventDefault(); flagNote.blur(); } });
  flagNote.addEventListener('change', function () { postFlag({ on: '1', note: flagNote.value }).catch(function (e) { logOnce('flag-note', e); }); });
  seek.oninput = function () { seeking = true; };
  seek.onchange = function () { seekTo(seek.value / 1000 * (orig.duration || 0)); seeking = false; };
  document.addEventListener('keydown', function (e) {
    if (e.target.tagName === 'INPUT' || e.target.tagName === 'SELECT') return;
    if (e.key === 'Escape') { document.getElementById('join').hidden = true; document.getElementById('results').hidden = true; }
    else if (e.code === 'Space') { e.preventDefault(); toggle(); }
    else if (e.code === 'ArrowRight') seekTo(orig.currentTime + 5);
    else if (e.code === 'ArrowLeft') seekTo(Math.max(0, orig.currentTime - 5));
    else if (/^[kKлЛ]$/.test(e.key)) setVocal(orig.volume > 0.5 ? 0 : 100);  // i18n-ok: the K key on a Russian layout
    else if (/^[fFаА]$/.test(e.key)) fullscreen();  // i18n-ok: the F key on a Russian layout
  });
  function fullscreen() { if (document.fullscreenElement) document.exitFullscreen(); else document.documentElement.requestFullscreen(); }
  document.getElementById('fs').onclick = fullscreen;

  // hide the chrome while playing untouched for 4 s
  var hideTimer = null;
  function poke() { body.classList.remove('hidebar'); clearTimeout(hideTimer); hideTimer = setTimeout(function () { if (!orig.paused) body.classList.add('hidebar'); }, 4000); }
  ['mousemove', 'touchstart', 'keydown'].forEach(function (ev) { document.addEventListener(ev, poke); });
  orig.addEventListener('play', poke);

  // ---------- backgrounds ----------
  var yt = { ready: false, player: null, seek: function () {}, play: function () {}, pause: function () {} };
  function ytCall(fn) { try { return fn(); } catch (e) { logOnce('youtube', e); return undefined; } }
  function setBg(name) {
    try { setBgInner(name); } catch (e) { logOnce('setBg', e); }
  }
  function setBgInner(name) {
    if (name === 'video' && !body.dataset.ytid) name = 'aurora';
    bgsel.value = name;
    ['yt-wrap', 'bg-aurora', 'bg-blobs', 'bg-stars', 'bg-cmus'].forEach(function (id) { document.getElementById(id).classList.remove('active'); });
    if (name === 'video') { document.getElementById('yt-wrap').classList.add('active'); loadYouTube(); }
    else if (name === 'aurora') document.getElementById('bg-aurora').classList.add('active');
    else if (name === 'blobs') document.getElementById('bg-blobs').classList.add('active');
    else if (name === 'stars') { document.getElementById('bg-stars').classList.add('active'); stars.start(); }
    else if (name === 'cmus') { document.getElementById('bg-cmus').classList.add('active'); cmus.start(); }
    if (name !== 'stars') stars.stop();
    if (name !== 'cmus') cmus.stop();
    if (name !== 'video') yt.pause();
    else if (!orig.paused) yt.play();
  }
  // the settings page gives the default; a choice made here is remembered on this device only
  bgsel.onchange = function () { setBg(bgsel.value); try { localStorage.setItem('bg', bgsel.value); } catch (e) {} bgsel.blur(); };

  var ytLoading = false;
  function loadYouTube() {
    if (yt.player || ytLoading) return;
    ytLoading = true;
    window.onYouTubeIframeAPIReady = function () {
      yt.player = new YT.Player('yt', {
        videoId: body.dataset.ytid,
        playerVars: { autoplay: 0, controls: 0, mute: 1, disablekb: 1, rel: 0, modestbranding: 1, playsinline: 1, iv_load_policy: 3, fs: 0, loop: 0 },
        events: {
          onReady: function () {
            yt.ready = true; yt.player.mute();
            yt.seek = function (t) { if (yt.ready) ytCall(function () { yt.player.seekTo(t, true); }); };
            yt.play = function () { if (yt.ready && bgsel.value === 'video') ytCall(function () { yt.player.seekTo(orig.currentTime, true); yt.player.playVideo(); }); };
            yt.pause = function () { if (yt.ready) ytCall(function () { yt.player.pauseVideo(); }); };
            if (!orig.paused) yt.play();
          },
          onStateChange: function (e) {
            // YouTube ended/paused on its own while we still play → keep it in step
            ytCall(function () {
              if (!orig.paused && bgsel.value === 'video' && (e.data === YT.PlayerState.PAUSED || e.data === YT.PlayerState.ENDED)) {
                if (orig.currentTime < yt.player.getDuration() - 1) yt.player.playVideo();
              }
            });
          },
          onError: function () { setBg('aurora'); bgsel.querySelector('[value=video]').disabled = true; }
        }
      });
    };
    var s = document.createElement('script'); s.src = 'https://www.youtube.com/iframe_api';
    s.onerror = function () { setBg('aurora'); };
    document.head.appendChild(s);
  }
  function ytSync() {
    if (!yt.ready || bgsel.value !== 'video' || orig.paused || !window.YT || !yt.player || typeof yt.player.getPlayerState !== 'function') return;
    var st = yt.player.getPlayerState();
    if (st !== YT.PlayerState.PLAYING && st !== YT.PlayerState.BUFFERING) { yt.play(); return; }
    var drift = yt.player.getCurrentTime() - orig.currentTime;
    if (Math.abs(drift) > 0.35) yt.player.seekTo(orig.currentTime, true);
  }

  var stars = (function () {
    var c = document.getElementById('bg-stars'), g = c.getContext('2d'), pts = [], raf = null;
    function start() {
      if (raf) return;
      c.width = innerWidth; c.height = innerHeight; pts = [];
      for (var i = 0; i < 260; i++) pts.push({ x: Math.random() * c.width, y: Math.random() * c.height, z: 0.2 + Math.random() * 0.8, s: Math.random() * 6.28 });
      (function frame() {
        g.fillStyle = '#05060a'; g.fillRect(0, 0, c.width, c.height);
        var t = performance.now() / 1000;
        pts.forEach(function (p) {
          p.y -= p.z * 0.35; if (p.y < 0) { p.y = c.height; p.x = Math.random() * c.width; }
          var a = 0.35 + 0.65 * Math.abs(Math.sin(t * p.z + p.s));
          g.fillStyle = 'rgba(255,255,255,' + a + ')'; g.beginPath(); g.arc(p.x, p.y, p.z * 1.8, 0, 6.28); g.fill();
        });
        raf = requestAnimationFrame(frame);
      })();
    }
    function stop() { if (raf) cancelAnimationFrame(raf); raf = null; }
    addEventListener('resize', function () { if (raf) { c.width = innerWidth; c.height = innerHeight; } });
    return { start: start, stop: stop };
  })();

  // colour music («цветомузыка»): four lamps, each lit by the energy of its frequency band in what is playing
  var cmus = (function () {
    var c = document.getElementById('bg-cmus'), g = c.getContext('2d'), raf = null, data = null;
    var LAMPS = [  // [from Hz, to Hz, rgb]
      [30, 150, [255, 40, 40]],     // bass — red
      [150, 500, [255, 150, 20]],   // low mids — orange
      [500, 2000, [40, 230, 90]],   // mids — green
      [2000, 8000, [60, 110, 255]]  // highs — blue
    ];
    var level = [0, 0, 0, 0], peak = [1e-3, 1e-3, 1e-3, 1e-3], flash = 0, prevBass = 0;
    function bands() {
      var a = orig.analyser, out = [0, 0, 0, 0];
      if (!a || orig.paused) return out;
      if (!data || data.length !== a.frequencyBinCount) data = new Uint8Array(a.frequencyBinCount);
      a.getByteFrequencyData(data);
      var hz = orig.sampleRate / 2 / data.length;
      LAMPS.forEach(function (l, i) {
        var lo = Math.max(1, Math.floor(l[0] / hz)), hi = Math.min(data.length - 1, Math.ceil(l[1] / hz)), s = 0;
        for (var k = lo; k <= hi; k++) s += data[k] * data[k];
        out[i] = Math.sqrt(s / (hi - lo + 1)) / 255;
      });
      return out;
    }
    function frame() {
      var W = c.width, H = c.height, e = bands(), t = performance.now() / 1000;
      for (var i = 0; i < 4; i++) {
        // adaptive gain: each lamp is scaled to its own recent maximum, so quiet and loud songs both "play"
        peak[i] = Math.max(e[i], peak[i] * 0.9985, 0.05);
        var v = Math.pow(Math.min(1, e[i] / peak[i]), 2.2);  // gamma: lamps go dark between beats
        level[i] = v > level[i] ? v : level[i] * 0.9 + v * 0.1;  // instant attack, soft release
      }
      if (e[0] - prevBass > 0.08 && level[0] > 0.7) flash = 1;  // bass hit
      prevBass = e[0]; flash *= 0.88;
      g.globalCompositeOperation = 'source-over';
      g.fillStyle = '#030306'; g.fillRect(0, 0, W, H);
      g.globalCompositeOperation = 'lighter';
      var R = Math.max(W, H) * 0.42;
      LAMPS.forEach(function (l, i) {
        var x = W * (0.14 + 0.24 * i) + Math.sin(t * 0.3 + i * 1.7) * W * 0.04;
        var y = H * (0.45 + 0.12 * Math.sin(t * 0.23 + i * 2.3));
        var a = 0.08 + 0.92 * level[i], r = R * (0.7 + 0.45 * level[i]), rgb = l[2].join(',');
        var grad = g.createRadialGradient(x, y, 0, x, y, r);
        grad.addColorStop(0, 'rgba(' + rgb + ',' + a + ')');
        grad.addColorStop(0.45, 'rgba(' + rgb + ',' + a * 0.45 + ')');
        grad.addColorStop(1, 'rgba(' + rgb + ',0)');
        g.fillStyle = grad; g.fillRect(0, 0, W, H);
      });
      if (flash > 0.02) { g.fillStyle = 'rgba(255,255,255,' + flash * 0.18 + ')'; g.fillRect(0, 0, W, H); }
      // calm band behind the lyrics: the lamps stay bright at the edges, the text sits on a dark strip
      g.globalCompositeOperation = 'source-over';
      var box = lyricsBox.getBoundingClientRect(), sy = H / innerHeight;
      var top = box.top * sy, bot = box.bottom * sy, pad = (bot - top) * 0.25;
      var band = g.createLinearGradient(0, top - pad, 0, bot + pad);
      band.addColorStop(0, 'rgba(3,3,6,0)');
      band.addColorStop(0.3, 'rgba(3,3,6,0.75)');
      band.addColorStop(0.7, 'rgba(3,3,6,0.75)');
      band.addColorStop(1, 'rgba(3,3,6,0)');
      g.fillStyle = band; g.fillRect(0, top - pad, W, bot - top + 2 * pad);
      raf = requestAnimationFrame(frame);
    }
    function start() { if (raf) return; c.width = innerWidth; c.height = innerHeight; frame(); }
    function stop() { if (raf) cancelAnimationFrame(raf); raf = null; }
    addEventListener('resize', function () { if (raf) { c.width = innerWidth; c.height = innerHeight; } });
    return { start: start, stop: stop };
  })();

  // ---------- lyrics ----------
  function groupLines(raw) {
    // auto-generated notes come one word per line → merge into phrases (gap < 1 s, ≤ 40 chars)
    if (body.dataset.group !== '1') return raw;
    var out = [];
    raw.forEach(function (l) {
      var prev = out[out.length - 1];
      var text = l.notes.map(function (n) { return n.text.replace(/~/g, ''); }).join('');
      if (prev && l.start - prev.end < 1000 && (prev.text + text).length <= 40) {
        var lastNote = prev.notes[prev.notes.length - 1];
        if (lastNote && !/\s$/.test(lastNote.text)) lastNote.text += ' ';
        prev.notes = prev.notes.concat(l.notes); prev.end = l.end; prev.text += text;
      } else out.push({ start: l.start, end: l.end, notes: l.notes.slice(), text: text });
    });
    return out;
  }

  function buildLines() {
    crawl.innerHTML = '';
    lineEls = lines.map(function (l, i) {
      var div = document.createElement('div');
      div.className = 'ln';
      div.innerHTML = l.notes.map(function (n) {
        var t = n.text.replace(/~/g, '').replace(/</g, '&lt;');
        return t.trim() ? '<span class="s' + ((n.kind === '*' || n.kind === 'G') ? ' g' : '') + '">' + t + '</span>' : t;
      }).join('');
      var nextGap = lines[i + 1] ? lines[i + 1].start - l.end : 0;
      crawl.appendChild(div);
      if (nextGap > 6000) {
        var g = document.createElement('div'); g.className = 'ln gap'; g.textContent = '♪ ♪ ♪'; g.dataset.gapAfter = i; crawl.appendChild(g);
      }
      return div;
    });
    countEl = document.createElement('div'); countEl.className = 'ln count'; crawl.insertBefore(countEl, crawl.firstChild);
  }
  var countEl = null;

  function findLine(t) {
    var i = -1;
    for (var k = 0; k < lines.length; k++) { if (lines[k].start - LEAD <= t) i = k; else break; }
    // the next line may already be "approaching" (LEAD) while the previous one is still being sung:
    // stay on the previous line until its last syllable is done (+ a short grace), then switch
    while (i > 0 && t < lines[i - 1].end + GRACE && t < lines[i].start) i--;
    return i;
  }

  function render(t) {
    if (!lines.length) return;
    var i = findLine(t);
    // countdown before the first line / after a long gap
    var upcoming = i < 0 ? lines[0] : (t > lines[i].end && lines[i + 1] && lines[i + 1].start - t > 3000 ? lines[i + 1] : null);
    if (upcoming) {
      countEl.textContent = '♪ ' + Math.max(0, Math.ceil((upcoming.start - t) / 1000));
      countEl.style.display = '';
    } else countEl.style.display = 'none';

    lineEls.forEach(function (el, k) {
      var l = lines[k];
      var cls = 'ln';
      if (t >= l.end + GRACE && k !== i) cls += ' sung';
      else if (k === i) cls += (t >= l.end + GRACE ? ' sung' : ' cur');
      else if (k === i + 1) cls += ' next';
      if (el.className !== cls) el.className = cls;
      if (k >= i - 1 && k <= i + 1) {
        var spans = el.querySelectorAll('.s'), si = 0;
        l.notes.forEach(function (n) {
          if (!n.text.replace(/~/g, '').trim()) return;
          var sp = spans[si++]; if (!sp) return;
          var c = 's' + (sp.classList.contains('g') ? ' g' : '');
          if (t >= n.end) c += ' sung'; else if (t >= n.start) c += ' on';
          if (sp.className !== c) sp.className = c;
        });
      }
    });
    // gap markers disappear once passed
    crawl.querySelectorAll('.gap').forEach(function (g) { var after = +g.dataset.gapAfter; g.classList.toggle('sung', i > after); });

    // scroll: the current (or next upcoming) line sits at ~30% of the lyrics box
    var focus = i >= 0 && t < lines[i].end ? lineEls[i] : (lines[i + 1] ? lineEls[i + 1] : lineEls[Math.max(0, i)]);
    if (upcoming && i >= 0) focus = lineEls[i + 1];
    var anchor = lyricsBox.clientHeight * 0.3;
    var target = (focus ? focus.offsetTop : 0) - anchor;
    if (upcoming) { countEl.style.position = 'absolute'; countEl.style.left = 0; countEl.style.right = 0; countEl.style.top = (focus ? focus.offsetTop - countEl.offsetHeight : 0) + 'px'; }
    crawl.style.transform = 'translateY(' + (-target) + 'px)';
  }

  // ---------- note bars ----------
  function roundRect(x, y, w, h, r) { ctx.beginPath(); ctx.roundRect ? ctx.roundRect(x, y, w, h, r) : ctx.rect(x, y, w, h); ctx.fill(); }
  function drawNotes(t) {
    if (canvas.classList.contains('hidden')) return;
    var W = canvas.clientWidth, H = canvas.clientHeight;
    // both sizes: the lane gets taller when phones connect (body.live), its width stays the same
    var bw = Math.round(W * devicePixelRatio), bh = Math.round(H * devicePixelRatio);
    if (canvas.width !== bw || canvas.height !== bh) { canvas.width = bw; canvas.height = bh; }
    ctx.setTransform(devicePixelRatio, 0, 0, devicePixelRatio, 0, 0);
    ctx.clearRect(0, 0, W, H);
    var i = findLine(t), line = i >= 0 ? lines[i] : lines[0];
    if (line && t > line.end && lines[i + 1]) line = lines[i + 1];
    if (!line) return;
    var t0 = line.start - 600, t1 = line.end + 600, span = t1 - t0;
    var lo = 1e9, hi = -1e9;
    line.notes.forEach(function (n) { if (n.kind !== 'F') { lo = Math.min(lo, n.pitch); hi = Math.max(hi, n.pitch); } });
    if (lo > hi) { lo = 0; hi = 12; }
    if (hi - lo < 8) { var mid = (hi + lo) / 2; lo = mid - 4; hi = mid + 4; }
    var rowH = (H - 16) / (hi - lo + 1);
    line.notes.forEach(function (n) {
      if (n.kind === 'F') return;
      var x = (n.start - t0) / span * W, w = Math.max(3, (n.end - n.start) / span * W - 2);
      var y = H - 8 - (n.pitch - lo + 1) * rowH + 2, h = Math.max(4, rowH - 4);
      var golden = n.kind === '*' || n.kind === 'G';
      var dim = golden ? '#8a7020' : '#3b4160', lit = golden ? '#ffd24d' : '#ff4d8d';
      if (t >= n.end) { ctx.fillStyle = lit; roundRect(x, y, w, h, 4); }
      else if (t > n.start) { ctx.fillStyle = dim; roundRect(x, y, w, h, 4); ctx.fillStyle = lit; roundRect(x, y, w * (t - n.start) / (n.end - n.start), h, 4); }
      else { ctx.fillStyle = dim; roundRect(x, y, w, h, 4); }
    });
    live.draw(t, t0, span, W, H, lo, rowH, line);
    fans.drawHits(ctx, t, t0, span, W, H);
    var px = (t - t0) / span * W;
    ctx.strokeStyle = '#fff'; ctx.lineWidth = 2; ctx.beginPath(); ctx.moveTo(px, 0); ctx.lineTo(px, H); ctx.stroke();
  }
  // ---------- guests' reactions: a heart, applause, … from a phone's microphone screen or the /party page ----------
  // They float up the right edge with the sender's name; applause also sounds — on the page the server picks
  // ("sound": the one playing), so two open players do not clap twice.
  var applause = (function () {
    // a crowd of people clapping (crowd.js: each pair of hands its own pace and place, a room behind them); here only
    // how many clap: a 👏 brings some in for a while, the phones shaken hold the room's level
    var PER = 6, MOST = 30;          // people a "clap" brings in; the most at once
    var HOLD = 1.8, FADE = 1.2, RISE = 0.25;   // s: the crowd keeps clapping, then dies down; how fast it joins in
    var ac = null, synth = null, want = 0, crowd = 0, held = 0, last = 0, timer = 0;
    function setup() {
      ac = orig.audioContext();
      if (!ac || !window.KaraokeCrowd) return false;
      if (!synth) synth = KaraokeCrowd.Applause(ac, ac.destination);   // not into the colour music's analyser
      return true;
    }
    function tick() {
      var now = ac.currentTime, dt = Math.max(0, now - last);
      last = now;
      if (now > held) want *= Math.exp(-dt / FADE);
      crowd += (want - crowd) * (1 - Math.exp(-dt / RISE));
      if (want < 0.4 && crowd < 0.4) { want = crowd = 0; synth.step(now, now, 0); clearInterval(timer); timer = 0; return; }
      synth.step(now, now + 0.12, crowd);
    }
    function run() {
      if (!timer) { last = ac.currentTime; timer = setInterval(tick, 40); tick(); }
    }
    function add() {                 // a 👏: a crowd joins in for a few seconds
      if (!setup()) return;
      if (ac.state !== 'running') { ac.resume().catch(function () {}); return; }   // no click on the page yet: silent
      want = Math.min(MOST, want + PER); held = ac.currentTime + HOLD;
      run();
    }
    function hold(level) {           // phones shaken: the room's level 0..1, every frame while it lasts
      if (level < 0.03 || !setup() || ac.state !== 'running') return;
      want = Math.max(want, level * MOST); held = Math.max(held, ac.currentTime + 0.3);
      run();
    }
    return { add: add, hold: hold };
  })();
  var reacts = (function () {
    var EMOJI = { heart: '❤️', clap: '👏', fire: '🔥', laugh: '😂', wow: '😮', boo: '👎' };
    var MOST = 40, NAME_GAP = 1500;  // on the screen at once; ms before the same guest's name shows again
    var box = document.getElementById('reacts'), named = {}, count = {};
    function show(m) {
      var e = EMOJI[m.kind];
      if (!e || !box) return;
      count[m.kind] = (count[m.kind] || 0) + 1;
      while (box.childElementCount >= MOST) box.firstElementChild.remove();
      var el = document.createElement('div'), i = document.createElement('span');
      el.className = 'react' + (m.kind === 'boo' ? ' boo' : '');
      el.style.left = (15 + Math.random() * 70) + '%';
      el.style.setProperty('--sway', ((Math.random() * 2 - 1) * 2.5).toFixed(2) + 'vw');
      el.style.animationDuration = (3.2 + Math.random() * 1.2).toFixed(2) + 's';
      i.className = 'e'; i.textContent = e; el.appendChild(i);
      var now = performance.now(), who = (m.name || '') + '|' + (m.color || '');
      if (m.name && !(now - (named[who] || -1e9) < NAME_GAP)) {   // a name under the first of a burst
        named[who] = now;
        var n = document.createElement('small');
        n.textContent = m.name;
        if (m.color) n.style.color = m.color;
        el.appendChild(n);
      }
      el.addEventListener('animationend', function () { el.remove(); });
      box.appendChild(el);
      if (m.kind === 'clap' && m.sound) applause.add();
    }
    function summary() {             // for the results: ❤️ 12 👏 5 …
      return Object.keys(EMOJI).filter(function (k) { return count[k]; }).map(function (k) { return EMOJI[k] + ' ' + count[k]; }).join('  ');
    }
    return { show: show, summary: summary };
  })();

  // ---------- spectators' phones (and microphones between their songs): a shaker, lighters, applause by shaking ----
  // A shaker's hit is placed in song time and drawn over the notes: on a note's start it counts as on the beat.
  // A lighter sways on the screen as its phone does; the room's shaking fills a meter and sounds an ovation.
  var maracas = (function () {
    // the spectators' maracas from the speakers (crowd.js), each player in their own place left to right
    var synth = null;
    function pan(id) {
      var h = 0;
      for (var i = 0; i < id.length; i++) h = (h * 31 + id.charCodeAt(i)) >>> 0;
      return ((h % 1000) / 1000 * 2 - 1) * 0.7;
    }
    function hit(s, f) {
      var ac = orig.audioContext();
      if (!ac || ac.state !== 'running' || !window.KaraokeCrowd) return;   // no click on the page yet: silent
      if (!synth) synth = KaraokeCrowd.Maracas(ac, ac.destination);
      synth.hit(s, pan(String(f.id)));
    }
    return { hit: hit };
  })();
  var fans = (function () {
    var NET = 60;                    // ms: a hit's way from the phone to this page (Wi-Fi, the server)
    var BEAT = 110;                  // ms off a note's start that still counts as on the beat
    var KEEP = 30;                   // hits kept per phone (the last ones: the share on the beat)
    var LIGHT_TTL = 2500, CHEER_TTL = 1200;   // ms without news: the lighter is down, the shaking stopped
    var who = {}, onsets = [], loud = false, level = 0, best = 0, lightsA = 0, lastFrame = 0, crowd = null;
    var band = document.getElementById('band'), meter = document.getElementById('cheer'), cv = document.getElementById('lights');
    var lc = cv ? cv.getContext('2d') : null;
    function fan(m) {
      var f = who[m.id];
      if (!f) f = who[m.id] = { id: m.id, hits: [], seen: 0, light: { on: false, a: 0, s: 0, at: 0 }, cheer: { e: 0, at: 0 }, el: null };
      f.name = m.name || f.name || ''; f.color = m.color || f.color || '#fff';
      return f;
    }
    function setNotes(ls) {          // the song's rhythm: every sung note's start
      onsets = [];
      ls.forEach(function (l) { l.notes.forEach(function (n) { if (n.kind !== 'F') onsets.push(n.start); }); });
      onsets.sort(function (a, b) { return a - b; });
    }
    function offBeat(t) {            // ms from the nearest note's start (Infinity: no notes)
      var lo = 0, hi = onsets.length;
      while (lo < hi) { var mid = (lo + hi) >> 1; if (onsets[mid] < t) lo = mid + 1; else hi = mid; }
      var d = Infinity;
      if (lo < onsets.length) d = onsets[lo] - t;
      if (lo > 0) d = Math.min(d, t - onsets[lo - 1]);
      return d;
    }
    function on(m) {
      var f = fan(m), now = performance.now();
      loud = !!m.sound;
      if (m.what === 'shake') {
        if (loud) maracas.hit(m.s || 0.5, f);   // the room hears it from the speakers (the phone only in its hand)
        // heard: what the speakers played a moment ago; the hit came over the network
        var t = (orig.currentTime - orig.outputLatency) * 1000 + offset - NET;
        var playing = !orig.paused;
        f.hits.push({ t: t, beat: playing && offBeat(t) <= BEAT, s: m.s || 0.5, at: now, song: playing });
        if (f.hits.length > KEEP) f.hits.shift();
        f.seen = now;
      } else if (m.what === 'cheer') {
        f.cheer.e = m.e || 0; f.cheer.at = now;
      } else if (m.what === 'light') {
        f.light.on = !!m.on; f.light.at = now;
        if (m.on) { if (!f.light.lit) f.light.s = m.a; f.light.a = m.a; }
        f.light.lit = !!m.on;
      }
    }
    // over the notes: each hit at its time on the lane's floor; on the beat — big, with a ring
    function drawHits(c, t, t0, span, W, H) {
      Object.keys(who).forEach(function (k) {
        var f = who[k];
        f.hits.forEach(function (h) {
          if (!h.song || h.t < t0 || h.t > t0 + span) return;
          var x = (h.t - t0) / span * W, y = H - 7, r = h.beat ? 5 : 3;
          c.globalAlpha = h.beat ? 1 : 0.55;
          c.fillStyle = f.color; c.beginPath(); c.arc(x, y, r, 0, 6.283); c.fill();
          if (h.beat) { c.strokeStyle = '#fff'; c.lineWidth = 1.5; c.beginPath(); c.arc(x, y, r + 2.5, 0, 6.283); c.stroke(); }
        });
      });
      c.globalAlpha = 1;
    }
    // the band: who shook lately, and how much of it on the beat
    function drawBand(now) {
      if (!band) return;
      var live = Object.keys(who).map(function (k) { return who[k]; }).filter(function (f) { return now - f.seen < 8000 && f.hits.length; });
      band.hidden = !live.length;
      live.forEach(function (f) {
        if (!f.el) { f.el = document.createElement('div'); f.el.className = 'chip'; band.appendChild(f.el); }
        var song = f.hits.filter(function (h) { return h.song; }), beat = song.filter(function (h) { return h.beat; }).length;
        var txt = '🪇 ' + f.name + (song.length >= 4 && onsets.length ? ' · ' + _('в такт {p}%', { p: Math.round(100 * beat / song.length) }) : '');
        if (f.el.textContent !== txt) f.el.textContent = txt;
        f.el.style.setProperty('--c', f.color);
        var lastHit = f.hits[f.hits.length - 1];
        f.el.classList.toggle('hit', now - lastHit.at < 120);
      });
      Object.keys(who).forEach(function (k) { var f = who[k]; if (f.el && live.indexOf(f) < 0) { f.el.remove(); f.el = null; } });
    }
    // the ovation meter: every shaking phone adds its strength; the room as a whole fills it
    function drawMeter(now, dt) {
      var sum = 0;
      Object.keys(who).forEach(function (k) { var c = who[k].cheer; if (now - c.at < CHEER_TTL) sum += c.e; });
      var want = 1 - Math.exp(-sum);
      level += (want - level) * (1 - Math.exp(-dt / (want > level ? 0.15 : 0.6)));
      if (level > best && !orig.paused) best = level;
      if (loud) applause.hold(level);
      if (!meter) return;
      var showing = level > 0.02;
      meter.classList.toggle('on', showing);
      if (showing) meter.style.setProperty('--lvl', level.toFixed(3));
    }
    // lighters: each real phone a lighter swaying as it does, a sea of small ones behind them
    function drawLights(now, dt) {
      if (!lc) return;
      var lit = Object.keys(who).map(function (k) { return who[k]; }).filter(function (f) {
        if (f.light.on && now - f.light.at > LIGHT_TTL) f.light.on = false;
        return f.light.on;
      }).sort(function (a, b) { return a.id < b.id ? -1 : 1; });
      lightsA += ((lit.length ? 1 : 0) - lightsA) * (1 - Math.exp(-dt / 0.8));
      var W = cv.clientWidth, H = cv.clientHeight;
      if (lightsA < 0.01) { if (cv.width) { cv.width = 0; cv.height = 0; } return; }
      var bw = Math.round(W * devicePixelRatio), bh = Math.round(H * devicePixelRatio);
      if (cv.width !== bw || cv.height !== bh) { cv.width = bw; cv.height = bh; }
      lc.setTransform(devicePixelRatio, 0, 0, devicePixelRatio, 0, 0);
      lc.clearRect(0, 0, W, H);
      var sec = now / 1000, avg = 0;
      lit.forEach(function (f) { f.light.s += (f.light.a - f.light.s) * (1 - Math.exp(-dt / 0.12)); avg += f.light.s; });
      avg = lit.length ? avg / lit.length : 0;
      lc.globalAlpha = lightsA;
      var g = lc.createLinearGradient(0, H * 0.55, 0, H);        // the room goes dark around the flames
      g.addColorStop(0, 'rgba(0,0,0,0)'); g.addColorStop(1, 'rgba(0,0,0,.55)');
      lc.fillStyle = g; lc.fillRect(0, H * 0.55, W, H * 0.45);
      if (!crowd) {                  // the sea: fixed places, each its own sway
        crowd = [];
        for (var i = 0; i < 90; i++) crowd.push({ x: Math.random(), d: Math.random(), ph: Math.random() * 6.283, sp: 0.6 + Math.random() * 0.6 });
      }
      var n = Math.min(crowd.length, 26 + 12 * lit.length), u = H / 100;
      crowd.slice(0, n).sort(function (a, b) { return a.d - b.d; }).forEach(function (c) {
        var y = H * (0.8 + 0.16 * c.d), sz = u * (0.5 + 0.9 * c.d);
        var a = avg * 0.6 + 9 * Math.sin(sec * c.sp + c.ph);
        lighter(c.x * W, y, sz, a, 0.35 + 0.4 * c.d, sec * 7 + c.ph * 5, null, null);
      });
      lit.forEach(function (f, i) {
        var x = W * (i + 1) / (lit.length + 1);
        lighter(x, H * 0.96, u * 2.1, f.light.s, 1, sec * 9 + i * 3.1, f.color, f.name);
      });
      lc.globalAlpha = 1;
    }
    function lighter(x, y, sz, deg, alpha, ph, color, name) {
      var c = lc, flick = 1 + 0.08 * Math.sin(ph) + 0.05 * Math.sin(ph * 2.7 + 1.3);
      c.save();
      c.globalAlpha = lightsA * alpha;
      c.translate(x, y); c.rotate(deg * Math.PI / 180);
      if (color) {                   // a real phone: its body, its owner's colour on the edge
        c.fillStyle = '#16181f'; c.strokeStyle = color; c.lineWidth = Math.max(1, sz * 0.12);
        c.beginPath(); c.roundRect ? c.roundRect(-sz, -sz * 4, sz * 2, sz * 4, sz * 0.35) : c.rect(-sz, -sz * 4, sz * 2, sz * 4); c.fill(); c.stroke();
      }
      var fy = color ? -sz * 4.2 : 0, fh = sz * 2.6 * flick;
      var glow = c.createRadialGradient(0, fy - fh * 0.4, 0, 0, fy - fh * 0.4, sz * 5);
      glow.addColorStop(0, 'rgba(255,200,110,.55)'); glow.addColorStop(1, 'rgba(255,140,40,0)');
      c.globalCompositeOperation = 'lighter';
      c.fillStyle = glow; c.beginPath(); c.arc(0, fy - fh * 0.4, sz * 5, 0, 6.283); c.fill();
      var fl = c.createLinearGradient(0, fy, 0, fy - fh);
      fl.addColorStop(0, '#ff7a1a'); fl.addColorStop(0.45, '#ffd27a'); fl.addColorStop(1, 'rgba(255,250,230,.95)');
      c.fillStyle = fl; c.beginPath();
      c.moveTo(0, fy - fh);
      c.bezierCurveTo(sz * 0.75, fy - fh * 0.45, sz * 0.7, fy, 0, fy);
      c.bezierCurveTo(-sz * 0.7, fy, -sz * 0.75, fy - fh * 0.45, 0, fy - fh);
      c.fill();
      c.restore();
      if (name) {
        c.save(); c.globalAlpha = lightsA; c.font = '700 ' + Math.round(sz * 0.95) + 'px system-ui, sans-serif';
        c.textAlign = 'center'; c.fillStyle = color; c.shadowColor = '#000'; c.shadowBlur = 4;
        c.fillText(name, x, y - sz * 4.6 - sz * 3.4 * flick); c.restore();
      }
    }
    function frame(now) {
      var dt = lastFrame ? Math.min(0.2, (now - lastFrame) / 1000) : 0.016;
      lastFrame = now;
      drawBand(now); drawMeter(now, dt); drawLights(now, dt);
    }
    function summary() {             // for the results: how loud the room got
      return best > 0.05 ? _('Овации зала: {p}%', { p: Math.round(best * 100) }) : '';
    }
    function state() { return { who: who, level: level, best: best, lights: lightsA }; }
    return { on: on, setNotes: setNotes, drawHits: drawHits, frame: frame, summary: summary, state: state };
  })();

  // ---------- the room rates the song: 1–5 stars from the phones and the /party pages, the average in the results ----
  // At the song's end this page opens the vote (the server sends it to every phone), shows the tally as it comes and
  // ends it when the time is up — sooner once everyone who can vote has. Nobody can vote: no vote, nothing waits.
  var vote = (function () {
    var ALL_IN = 2500;               // ms left once everyone has voted (a last change of mind)
    var box = document.getElementById('results-vote');
    var cur = null, then = null, waitT = 0, tickT = 0;
    function open(singers, done) {   // done(opened): when it is over, or there was none
      stop();
      then = done;
      if (!live.send({ type: 'vote', cmd: 'open', song: +body.dataset.song, singers: singers })) return finish(false);
      waitT = setTimeout(function () { finish(false); }, 2500);   // no answer: as if nobody could vote
    }
    function finish(opened) {
      clearTimeout(waitT); clearTimeout(tickT);
      var f = then; then = null;
      if (f) f(opened);
    }
    function on(m) {
      if (m.phase === 'skip') { if (then && !cur) finish(false); return; }
      if (m.phase === 'open') {
        if (!then) { live.send({ type: 'vote', cmd: 'close' }); return; }   // stopped while asking: not wanted now
        clearTimeout(waitT);
        cur = { id: m.id, until: performance.now() + m.left * 1000, voters: m.voters, n: 0, avg: null, done: false };
        showResults(); tick();
        return;
      }
      if (!cur || m.id !== cur.id) return;
      cur.n = m.n; cur.avg = m.avg;
      if (m.phase === 'tally') {
        cur.voters = Math.max(m.voters, m.n);
        if (m.n >= cur.voters) cur.until = Math.min(cur.until, performance.now() + ALL_IN);
      } else if (m.phase === 'closed') {
        cur.done = true;
        finish(true);
      }
      render();
    }
    function tick() {
      clearTimeout(tickT);
      if (!cur || cur.done) return;
      if (performance.now() >= cur.until && !cur.closing) {
        cur.closing = true;
        live.send({ type: 'vote', cmd: 'close' });
        waitT = setTimeout(function () { if (cur && !cur.done) { cur.done = true; render(); finish(true); } }, 2000);
      }
      render();
      tickT = setTimeout(tick, 250);
    }
    function stop() {                // ▶ again: the vote ends now and nothing follows it
      then = null;
      clearTimeout(waitT); clearTimeout(tickT);
      if (cur && !cur.done) { live.send({ type: 'vote', cmd: 'close' }); cur.done = true; }
      cur = null;
      if (box) box.hidden = true;
    }
    function render() {
      if (!box || !cur) return;
      box.hidden = false;
      box.classList.toggle('done', cur.done);
      var avg = cur.avg == null ? null : Math.round(cur.avg * 10) / 10;
      box.querySelector('.vstar-lit').style.width = (avg == null ? 0 : avg / 5 * 100) + '%';
      box.querySelector('.avg').textContent = avg == null ? '' : avg.toFixed(1);
      var votes = cur.n + ' ' + plural(cur.n, 'голос', 'голоса', 'голосов');
      box.querySelector('.q').textContent = cur.done ? _('Оценка зала') : _('Оцените песню на телефоне: от 1 до 5 ★');
      box.querySelector('.n').textContent = cur.done ? (cur.n ? votes : _('Никто не проголосовал'))
        : votes + ' · ' + _('ещё {s} с', { s: Math.max(0, Math.ceil((cur.until - performance.now()) / 1000)) });
    }
    function state() { return cur; }
    return { open: open, on: on, stop: stop, state: state };
  })();

  // ---------- phones as microphones: this page is the "stage" (protocol: karaoke/live/__init__.py) ----------
  // The server sends each phone's pitch already placed in song time (it measures every delay on the way by the
  // music the phone hears); here it is drawn over the notes and scored. Nothing is played back.
  var live = (function () {
    var HZ = 100;        // pitch frames per song second
    var SETTLE = 1200;   // ms: a note is scored this long after it ends (phone buffers, Wi-Fi, speakers' delay)
    var TOL = 1;         // semitones off the note (any octave) that still count
    var ws = null, retry = 1000, lastSent = 0, lastAudio = 0;
    var players = {}, notes = [], lastOf = {}, skipped = [];
    var box = document.getElementById('players');

    function connect() {
      try { ws = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/ws/stage'); }
      catch (e) { logOnce('live', e); return; }
      ws.onopen = function () { retry = 1000; report(); };
      ws.onmessage = function (e) {
        try {
          var m = JSON.parse(e.data);
          if (m.type === 'phones') onPhones(m.list); else if (m.type === 'pitch') onPitch(m);
          else if (m.type === 'react') reacts.show(m);
          else if (m.type === 'fan') fans.on(m);
          else if (m.type === 'vote') vote.on(m);
        } catch (x) { logOnce('live-msg', x); }
      };
      ws.onclose = function () { ws = null; setTimeout(connect, retry); retry = Math.min(15000, retry * 2); };
    }
    // where the song is: on play / pause / seek / mix change and every 2 s (the server extrapolates in between)
    function report() {
      if (!ws || ws.readyState !== 1) return;
      lastSent = performance.now();
      ws.send(JSON.stringify({ type: 'playback', song: +body.dataset.song, pos: orig.currentTime, playing: !orig.paused,
                               mix: orig.volume, out_lat: orig.outputLatency }));
    }

    function player(slot) {
      var p = players[slot];
      if (!p) {
        var n = Math.ceil(((orig.duration || 600) + 10) * HZ);
        p = players[slot] = { slot: slot, name: _('Микрофон {n}', { n: slot }), color: '#fff', connected: true, synced: false, level: -100,
                              pv: new Float32Array(n).fill(NaN), ok: new Uint8Array(n), frames: 0, okFrames: 0,
                              firstT: Infinity, dirty: Infinity, score: [], total: 0, flash: '', flashUntil: 0, el: null, shown: '' };
      }
      return p;
    }
    function grow(p, n) {
      var pv = new Float32Array(n).fill(NaN), ok = new Uint8Array(n);
      pv.set(p.pv); ok.set(p.ok); p.pv = pv; p.ok = ok;
    }
    function onPhones(list) {
      list.forEach(function (d) {
        var p = player(d.slot);
        p.name = d.name; p.color = d.color; p.connected = d.connected; p.synced = d.synced; p.level = d.level;
      });
      Object.keys(players).forEach(function (k) {
        if (!list.some(function (d) { return d.slot === +k; })) players[k].connected = false;
      });
      badges();
    }
    function onPitch(m) {
      if (m.song !== +body.dataset.song) return;
      var p = player(m.slot);
      m.f.forEach(function (f) {
        var i = Math.round(f[0] * HZ);
        if (i < 0) return;
        if (i >= p.pv.length) grow(p, i + 60 * HZ);
        p.pv[i] = f[1] === null ? NaN : f[1];
        p.ok[i] = m.synced ? 1 : 0;
        if (m.synced) p.okFrames++;
        if (i < p.dirty) p.dirty = i;
        if (!p.frames++) p.firstT = Math.min(p.firstT, f[0] * 1000);
      });
      if (!p.el) badges();
    }

    // ---- scoring: each note in 100 ms pieces; a piece counts when voiced and mostly on the note's pitch ----
    function setNotes(ls) {
      notes = []; lastOf = {}; skipped = [];
      ls.forEach(function (l, li) {
        var first = notes.length;
        l.notes.forEach(function (n) {
          if (n.kind === 'F' || n.end <= n.start) return;
          notes.push({ start: n.start, end: n.end, pitch: n.pitch, rap: n.kind === 'R' || n.kind === 'G',
                       w: (n.end - n.start) * ((n.kind === '*' || n.kind === 'G') ? 2 : 1), li: li });
        });
        if (notes.length > first) lastOf[notes.length - 1] = [first, notes.length - 1];
      });
      Object.keys(players).forEach(function (k) { players[k].score = []; total(players[k]); });
    }
    function inTune(m, n) {
      if (n.rap) return true;
      var d = ((m - (n.pitch + 60)) % 12 + 12) % 12;
      return Math.min(d, 12 - d) <= TOL;
    }
    function scoreNote(p, n) {
      var a = Math.round((n.start - offset) / 10), b = Math.max(a + 1, Math.round((n.end - offset) / 10));
      var nseg = Math.max(1, Math.round((b - a) / 10)), hit = 0;
      for (var s = 0; s < nseg; s++) {
        var i0 = a + Math.floor(s * (b - a) / nseg), i1 = a + Math.floor((s + 1) * (b - a) / nseg), voiced = 0, good = 0;
        for (var i = Math.max(0, i0); i < i1 && i < p.pv.length; i++) {
          var m = p.pv[i];
          if (!p.ok[i] || m !== m) continue;
          voiced++;
          if (inTune(m, n)) good++;
        }
        if (voiced >= 0.3 * (i1 - i0) && good >= 0.5 * voiced) hit++;
      }
      return hit / nseg;
    }
    function counts(p, j) { return !skipped[j] && notes[j].start - offset >= p.firstT; }  // sung while connected, not seeked over
    function total(p) {
      var s = 0, w = 0;
      for (var j = 0; j < notes.length; j++) {
        if (!counts(p, j)) continue;
        w += notes[j].w;
        if (p.score[j]) s += p.score[j] * notes[j].w;
      }
      p.total = w ? Math.round(10000 * s / w) : 0;
    }
    function rateLine(p, span) {
      var s = 0, w = 0;
      for (var j = span[0]; j <= span[1]; j++) if (counts(p, j)) { w += notes[j].w; s += (p.score[j] || 0) * notes[j].w; }
      if (!w || !s) return;
      var r = s / w;
      var txt = r >= 0.9 ? _('Идеально!') : r >= 0.75 ? _('Отлично!') : r >= 0.55 ? _('Хорошо') : r >= 0.35 ? _('Неплохо') : '';
      if (txt) { p.flash = txt; p.flashUntil = performance.now() + 2500; }
    }
    function score(t, all) {
      for (var k in players) {
        var p = players[k], changed = false;
        if (!p.frames) continue;
        if (p.dirty < Infinity) {          // frames arrived for notes already scored (a slow phone or network): again
          var from = p.dirty * 10 + offset;
          for (var d = 0; d < notes.length; d++) if (p.score[d] != null && notes[d].end > from) p.score[d] = null;
          p.dirty = Infinity;
        }
        for (var j = 0; j < notes.length; j++) {
          if (p.score[j] != null || notes[j].end + (all ? 0 : SETTLE) > t) continue;
          p.score[j] = counts(p, j) ? scoreNote(p, notes[j]) : 0;
          changed = true;
          if (lastOf[j] && !all) rateLine(p, lastOf[j]);
        }
        if (changed) total(p);
      }
    }
    // the song moved: back → what follows is sung again; forward → the notes jumped over do not count
    function moved(audio) {
      if (audio < lastAudio - 300) {
        Object.keys(players).forEach(function (k) {
          var p = players[k], i = Math.max(0, Math.floor(audio / 10));
          if (i < p.pv.length) { p.pv.fill(NaN, i); p.ok.fill(0, i); }
          if (p.connected) p.firstT = Math.min(p.firstT, audio);
          for (var j = 0; j < notes.length; j++) if (notes[j].end - offset > audio) p.score[j] = null;
          total(p);
        });
        for (var j = 0; j < notes.length; j++) if (notes[j].end - offset > audio) skipped[j] = false;
      } else if (audio > lastAudio + 1500) {
        for (var q = 0; q < notes.length; q++) {
          var st = notes[q].start - offset;
          if (st > lastAudio && st < audio) skipped[q] = true;
        }
      }
      lastAudio = audio;
    }
    function update(t) {
      moved(t - offset);
      score(t, false);
      if (!orig.paused && performance.now() - lastSent > 2000) report();
      paint();
    }

    // ---- the players' row under the notes ----
    // 8 500 (a thin space) in Russian; other languages as they write numbers: 8,500 / 8.500 …
    function fmtScore(n) {
      return window.I18N.lang === 'ru' ? String(n).replace(/\B(?=(\d{3})+(?!\d))/g, '\u2009')
                                      : Number(n).toLocaleString(window.I18N.lang);
    }
    function shown() {
      return Object.keys(players).map(function (k) { return players[k]; })
        .filter(function (p) { return p.connected || p.frames; }).sort(function (a, b) { return a.slot - b.slot; });
    }
    function badges() {
      var ps = shown();
      box.hidden = !ps.length;
      body.classList.toggle('live', ps.length > 0);
      Array.prototype.slice.call(box.children).forEach(function (el) { if (!ps.some(function (p) { return p.el === el; })) box.removeChild(el); });
      ps.forEach(function (p) {
        if (!p.el) {
          p.el = document.createElement('div'); p.el.className = 'pl';
          p.el.innerHTML = '<span class="nm"></span><span class="vu"><i></i></span><span class="st"></span><b class="sc">0</b><span class="fl"></span>';
        }
        p.el.style.setProperty('--c', p.color);
        p.el.querySelector('.nm').textContent = p.name;
        p.el.querySelector('.vu i').style.width = Math.round(100 * Math.max(0, Math.min(1, (p.level + 60) / 50))) + '%';
        var st = p.el.querySelector('.st');
        if (!p.connected) { st.textContent = _('нет связи'); st.title = _('Телефон отключился'); }
        else if (!p.synced) { st.textContent = '⏳'; st.title = _('Телефон пока не слышит музыку из колонок: линия голоса станет яркой и очки начнут считаться, когда услышит'); }
        else { st.textContent = ''; st.title = ''; }
        p.el.classList.toggle('off', !p.connected);
        box.appendChild(p.el);
      });
    }
    function paint() {
      var now = performance.now();
      for (var k in players) {
        var p = players[k];
        if (!p.el) continue;
        var s = fmtScore(p.total) + '|' + (now < p.flashUntil ? p.flash : '');
        if (s === p.shown) continue;
        p.shown = s;
        p.el.querySelector('.sc').textContent = fmtScore(p.total);
        p.el.querySelector('.fl').textContent = now < p.flashUntil ? p.flash : '';
      }
    }

    // ---- each player's voice over the note bars (folded to the octave of the note sung there) ----
    function draw(t, t0, span, W, H, lo, rowH, line) {
      var ln = line.notes.filter(function (n) { return n.kind !== 'F'; });
      if (!ln.length) return;
      var a = Math.max(0, Math.floor((t0 - offset) / 10)), b = Math.floor((Math.min(t, t0 + span) - offset) / 10);
      ctx.save(); ctx.lineCap = 'round'; ctx.lineJoin = 'round';
      shown().forEach(function (p) {
        if (!p.frames) return;
        var segs = [], k = 0, px = null, py = null;
        for (var i = a; i <= b && i < p.pv.length; i++) {
          var m = p.pv[i];
          if (m !== m) { px = null; continue; }
          var T = i * 10 + offset;
          while (k + 1 < ln.length && ln[k + 1].start <= T) k++;
          var n = ln[k], ref = n;
          if (T >= n.end && ln[k + 1] && ln[k + 1].start - T < T - n.end) ref = ln[k + 1];
          var q = m - 60; q += 12 * Math.round((ref.pitch - q) / 12);
          var x = (T - t0) / span * W, y = Math.max(3, Math.min(H - 3, H - 8 - (q - lo + 0.5) * rowH));
          var hit = p.ok[i] && T >= n.start && T < n.end && inTune(m, { pitch: n.pitch, rap: n.kind === 'R' || n.kind === 'G' });
          if (px !== null && Math.abs(y - py) < 3 * rowH) segs.push([px, py, x, y, p.ok[i], hit]);
          px = x; py = y;
        }
        ctx.strokeStyle = p.color;
        ctx.globalAlpha = 0.3; ctx.lineWidth = Math.max(7, rowH * 0.6);        // glow where the note is hit
        ctx.beginPath(); segs.forEach(function (s) { if (s[5]) { ctx.moveTo(s[0], s[1]); ctx.lineTo(s[2], s[3]); } }); ctx.stroke();
        ctx.lineWidth = 4;
        [1, 0].forEach(function (ok) {                                         // faint until the phone's delay is known
          ctx.globalAlpha = ok ? 1 : 0.35;
          ctx.beginPath(); segs.forEach(function (s) { if (s[4] === ok) { ctx.moveTo(s[0], s[1]); ctx.lineTo(s[2], s[3]); } }); ctx.stroke();
        });
      });
      ctx.restore();
    }

    // ---- results at the end of the song ----
    function results() {
      score(lastAudio + offset, true);
      var ps = shown().filter(function (p) { return p.frames; });
      if (!ps.length) return false;
      ps.sort(function (a, b) { return b.total - a.total; });
      var rows = document.getElementById('results-rows');
      rows.innerHTML = '';
      ps.forEach(function (p, i) {
        var r = document.createElement('div'); r.className = 'res'; r.style.setProperty('--c', p.color);
        var word = !p.okFrames ? _('телефон не слышал музыку — очки не посчитаны')
          : p.total >= 9000 ? _('Суперзвезда!') : p.total >= 8000 ? _('Звезда!') : p.total >= 6500 ? _('Отлично!')
          : p.total >= 5000 ? _('Хорошо') : p.total >= 3000 ? _('Неплохо') : _('Для разминки');
        [['place', (i + 1) + ''], ['nm', p.name], ['sc', p.okFrames ? fmtScore(p.total) : '—'], ['rt', word]].forEach(function (c) {
          var s = document.createElement('span'); s.className = c[0]; s.textContent = c[1]; r.appendChild(s);
        });
        p.resEl = r;
        rows.appendChild(r);
      });
      showResults();
      return true;
    }
    function singing() { return shown().some(function (p) { return p.frames; }); }
    // who sang into the phones (they do not rate themselves; the voters' screens name them)
    function sang() { return shown().filter(function (p) { return p.frames; }).map(function (p) { return { slot: p.slot, name: p.name }; }); }
    function send(m) { if (!ws || ws.readyState !== 1) return false; ws.send(JSON.stringify(m)); return true; }

    // ---- each phone's singing into its singer's history (by the phone's name; karaoke/web/scores.py) ----
    // At the end of the song, and on leaving the page what was sung so far. One attempt = one row: sent again it
    // updates the row (the key), playing the song again after its end starts a new attempt.
    var pageId = Date.now().toString(36) + Math.random().toString(36).slice(2, 8), attempt = 1, ended = false, sent = {};
    var MIN_SUNG = 10000;  // ms of notes: a few notes are not a song
    function summary(p) {
      var all = 0, dur = 0, n = 0, hit = 0;
      for (var j = 0; j < notes.length; j++) {
        all += notes[j].end - notes[j].start;
        if (!counts(p, j) || p.score[j] == null) continue;
        dur += notes[j].end - notes[j].start; n++;
        if (p.score[j] >= 0.5) hit++;
      }
      return { dur: dur, part: all ? dur / all : 0, hit: n ? 100 * hit / n : null };
    }
    function save(complete, beacon) {
      var list = [];
      shown().forEach(function (p) {
        if (!p.okFrames) return;                  // never heard the music: there is no score
        var s = summary(p);
        if (s.dur < MIN_SUNG) return;
        var row = { key: pageId + '.' + attempt + '.' + p.slot, name: p.name, score: p.total,
                    hit: s.hit == null ? null : Math.round(s.hit * 10) / 10, part: Math.round(s.part * 1000) / 1000 };
        var sig = JSON.stringify(row) + complete;
        if (sent[row.key] !== sig) list.push({ row: row, sig: sig, p: p });
      });
      if (!list.length) return;
      var url = '/songs/' + body.dataset.song + '/scores';
      var data = JSON.stringify({ play_id: playLog.id, complete: !!complete, singers: list.map(function (x) { return x.row; }) });
      if (beacon) {                               // the page is closing: no answer will be read
        try { if (navigator.sendBeacon(url, new Blob([data], { type: 'application/json' }))) list.forEach(function (x) { sent[x.row.key] = x.sig; }); }
        catch (e) { logOnce('scores-send', e); }
        return;
      }
      fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: data })
        .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
        .then(function (d) {
          list.forEach(function (x) { sent[x.row.key] = x.sig; });
          d.singers.forEach(function (s) {
            var x = list.filter(function (y) { return y.row.key === s.key; })[0];
            if (!x || !x.p.resEl) return;
            var b = s.best_before, sc = x.row.score, rec = s.counts && b != null && sc > b;
            var was = { score: b == null ? '' : fmtScore(b) };
            var txt = !s.counts ? (b != null ? _('Спето меньше половины песни — в истории есть, в рекорды не идёт (рекорд — {score})', was)
                                             : _('Спето меньше половины песни — в истории есть, в рекорды не идёт'))
              : b == null ? _('Первый раз в этой песне — записано в историю')
              : rec ? _('🏆 Новый личный рекорд! Было {score}', was) : _('Личный рекорд в этой песне — {score}', was);
            var el = document.createElement('span'); el.className = 'rec' + (rec ? ' new' : ''); el.textContent = txt;
            x.p.resEl.appendChild(el);
          });
        })
        .catch(function (e) { logOnce('scores', e); });
    }
    var endedComplete = false;
    function songEnded(complete) { save(complete, false); ended = true; endedComplete = !!complete; }
    function replay() { if (ended) { ended = false; attempt++; } }  // ▶ after the end: a new attempt
    window.addEventListener('pagehide', function () { save(ended && endedComplete, true); });

    // ---- "connect a phone": the page with the app as a QR code ----
    function showJoin() {
      document.getElementById('join').hidden = false;
      fetch('/api/live/join').then(function (r) { return r.json(); }).then(function (d) {
        document.getElementById('join-qr').src = d.qr;
        document.getElementById('join-url').textContent = d.url.replace(/^https?:\/\//, '') +
          (d.alt ? '  ·  ' + d.alt.replace(/^https?:\/\//, '') : '');
      }).catch(function (e) { logOnce('join', e); });
    }
    document.getElementById('phonebtn').onclick = showJoin;
    document.getElementById('join-close').onclick = function () { document.getElementById('join').hidden = true; };
    document.getElementById('results-close').onclick = function () { document.getElementById('results').hidden = true; };

    connect();
    return { report: report, update: update, draw: draw, setNotes: setNotes, results: results, singing: singing,
             sang: sang, send: send, songEnded: songEnded, replay: replay, players: function () { return players; } };
  })();
  orig.addEventListener('play', function () { vote.stop(); document.getElementById('results').hidden = true; live.replay(); live.report(); });
  orig.addEventListener('playing', live.report);
  orig.addEventListener('pause', live.report);

  showNotes.onchange = function () { canvas.classList.toggle('hidden', !showNotes.checked); try { localStorage.setItem('shownotes', showNotes.checked ? '1' : '0'); } catch (e) {} };
  try { if (localStorage.getItem('shownotes') === '0') { showNotes.checked = false; canvas.classList.add('hidden'); } } catch (e) {}

  // ---------- main loop ----------
  function fmt(s) { s = Math.max(0, Math.floor(s)); return Math.floor(s / 60) + ':' + ('0' + (s % 60)).slice(-2); }
  var lastYtSync = 0, lastErr = '';
  function tick(now) {
    try {
      var t = (orig.currentTime || 0) * 1000 + offset;
      render(t); live.update(t); drawNotes(t); fans.frame(now);
      if (!seeking && orig.duration) seek.value = orig.currentTime / orig.duration * 1000;
      timeEl.textContent = fmt(orig.currentTime) + ' / ' + fmt(orig.duration || 0);
      if (!orig.paused && now - lastYtSync > 500) { lastYtSync = now; try { ytSync(); } catch (e) { logOnce('ytSync', e); } }
    } catch (e) {
      logOnce('frame', e);
    }
    requestAnimationFrame(tick);
  }
  function logOnce(where, e) {
    var msg = where + ': ' + (e && e.message || e);
    if (msg !== lastErr) { lastErr = msg; console.error('[karaoke player] ' + msg, e); }
  }
  // rAF is paused in background tabs; keep the lyrics moving on a slow timer there too
  setInterval(function () { if (document.visibilityState !== 'visible') tick(performance.now()); }, 250);

  // debug hook (used by automated checks): drive one frame / switch background without the UI
  window.karaokePlayer = { tick: function () { tick(performance.now()); }, setBg: setBg, lines: function () { return lines; }, yt: yt, audio: orig, live: live, fans: fans, vote: vote };

  fetch('/songs/' + songId + '/notes.json').then(function (r) { return r.json(); }).then(function (d) {
    lines = groupLines(d.lines);
    buildLines();
    live.setNotes(lines); fans.setNotes(lines);
    var saved = null; try { saved = localStorage.getItem('bg'); } catch (e) {}
    setBg(saved || body.dataset.bg || 'aurora');
    requestAnimationFrame(tick);
    orig.preload().then(function () {
      // arriving from a playlist jump: the click on ⏭ / the countdown counts as the user's gesture in most browsers
      if (/[?&]autoplay=1/.test(location.search)) toggle();
    }).catch(function () {});
  });
})();
