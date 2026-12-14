/* Распевка: упражнения с эталонным звуком (Web Audio) и оценкой попадания по микрофону (YIN pitch).
   Режим «послушать → спеть»: эталон звучит, потом поёшь сам и микрофон слышит только тебя.
   Режим «вместе»: эталон звучит одновременно с тобой (нужны наушники, иначе микрофон услышит эталон). */
(function () {
  'use strict';

  // ---------- notes ----------
  var RU = [_('до'), _('до♯'), _('ре'), _('ре♯'), _('ми'), _('фа'), _('фа♯'), _('соль'), _('соль♯'), _('ля'), _('ля♯'), _('си')];
  var EN = ['C', 'C♯', 'D', 'D♯', 'E', 'F', 'F♯', 'G', 'G♯', 'A', 'A♯', 'B'];
  function pc(m) { return ((Math.round(m) % 12) + 12) % 12; }
  function nameEn(m) { return EN[pc(m)] + (Math.floor(Math.round(m) / 12) - 1); }
  function nameRu(m) { return RU[pc(m)]; }
  // two names (до (C3)) only where the language names notes otherwise than the letters (solfège: ru, fr, it, es…)
  var TWO = RU[0] !== EN[0];
  function m2f(m) { return 440 * Math.pow(2, (m - 69) / 12); }
  function f2m(f) { return 69 + 12 * Math.log(f / 440) / Math.LN2; }
  function $(id) { return document.getElementById(id); }
  function clamp(x, a, b) { return Math.max(a, Math.min(b, x)); }
  function shuffle(a) {
    for (var i = a.length - 1; i > 0; i--) { var j = Math.floor(Math.random() * (i + 1)), t = a[i]; a[i] = a[j]; a[j] = t; }
    return a;
  }
  function fmtDev(c) {
    var a = Math.abs(c);
    if (a >= 70) { var n = Math.round(a / 100); return n + ' ' + plural(n, 'полутон', 'полутона', 'полутонов'); }
    return Math.round(a) + '¢';
  }
  function tendency(c) {
    if (c == null) return '';
    if (Math.abs(c) < 10) return _('без сдвига вверх-вниз');
    return c > 0 ? _('в среднем выше на {dev}', { dev: fmtDev(c) }) : _('в среднем ниже на {dev}', { dev: fmtDev(c) });
  }

  // ---------- settings (this computer) ----------
  var LS_KEY = 'karaoke.warmup';
  var cfg = { low: null, high: null, mode: 'call', vol: 60, tol: 40, tempo: 1, ex: null, dev: '', src: '' };  // src: '' | 'phone'
  try {
    var saved = JSON.parse(localStorage.getItem(LS_KEY) || 'null');
    if (saved) for (var key in saved) if (key in cfg) cfg[key] = saved[key];
  } catch (e) { /* ignore */ }
  // Who sings: the phone's name, '' = this computer's microphone. The voice and the program are the singer's (kept on
  // the server: /warmup/profile), the microphone, the source and the volume are this computer's (localStorage).
  var WU = {};
  try { WU = JSON.parse($('wuData').textContent) || {}; } catch (e) { /* ignore */ }
  var PER_SINGER = ['low', 'high', 'mode', 'tol', 'tempo', 'ex'];
  var profiles = WU.profiles || {}, singer = '', profTimers = {};
  function sname(s) { return String(s || '').split(/\s+/).filter(Boolean).join(' ').slice(0, 40); }  // as the server keeps it
  function profileOf(c) { var o = {}; PER_SINGER.forEach(function (k) { o[k] = c[k]; }); return o; }
  function useProfile(p) {  // null in a profile = not set: keeps what is there (the range is always the singer's own)
    PER_SINGER.forEach(function (k) {
      if (p[k] != null || k === 'low' || k === 'high') cfg[k] = k === 'ex' ? Object.assign({}, p.ex) : p[k];
    });
  }
  if (profiles['']) useProfile(profiles['']);
  function save() {
    try { localStorage.setItem(LS_KEY, JSON.stringify({ dev: cfg.dev, src: cfg.src, vol: cfg.vol })); } catch (e) { /* ignore */ }
    var who = singer, js = JSON.stringify(profileOf(cfg));
    if (JSON.stringify(profiles[who] || null) === js) return;
    profiles[who] = JSON.parse(js);
    clearTimeout(profTimers[who]);
    profTimers[who] = setTimeout(function () {
      fetch('/warmup/profile', { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                 body: JSON.stringify({ singer: who, settings: profiles[who] }) }).catch(function () { /* next change retries */ });
    }, 400);
  }

  var PRESETS = [
    { label: _('Мужской низкий'), low: 43, high: 62 },   // G2–D4
    { label: _('Мужской'), low: 45, high: 65 },          // A2–F4
    { label: _('Женский'), low: 53, high: 72 },          // F3–C5
    { label: _('Женский высокий'), low: 57, high: 77 }   // A3–F5
  ];

  // ---------- exercises ----------
  var EX = [
    { key: 'breath', title: _('Дыхание'), min: 1.5, short: true,
      how: _('Вдох носом «в живот» — плечи не поднимаются. Потом выдох на «ссс» тонкой ровной струёй, как можно дольше. Три раза.') },
    { key: 'siren', title: _('Сирена на губной трели «бррр»'), min: 1, short: true,
      how: _('Губы расслаблены и дрожат («бррр», как мотор). Плавно скользи вверх и обратно, без ступенек. Не выходит трель — мычи «м» или пой «у».') },
    { key: 'hum', title: _('Мычание: пять нот вверх и вниз'), min: 1.5, short: true,
      how: _('«м-м-м», губы сомкнуты, зубы разжаты — должно гудеть в губах и в носу. Как до-ре-ми-фа-соль-фа-ми-ре-до; каждый повтор на полтона выше.') },
    { key: 'scale', title: _('Гамма на «ма»'), min: 1.5, short: false,
      how: _('«ма-ма-ма…» связно, на одном дыхании, рот свободно открыт. Не дави — громкость средняя.') },
    { key: 'arp', title: _('Арпеджио через октаву'), min: 1.5, short: true,
      how: _('до-ми-соль-до-соль-ми-до на «а» (или «ну»). Верхнюю ноту не толкай снизу — услышь её заранее и возьми легко.') },
    { key: 'oct', title: _('Октавные скачки'), min: 1, short: false,
      how: _('Нижняя → верхняя → нижняя, на «у». Перед скачком мысленно услышь верхнюю ноту.') },
    { key: 'long', title: _('Долгая нота — ровность'), min: 1, short: true,
      how: _('Послушай ноту и тяни её 5 секунд ровно — без «качелей» и без съезжания в конце. Смотри на стрелку справа.') },
    { key: 'intervals', title: _('Интервалы на слух'), min: 1.5, short: false,
      how: _('Звучит только нижняя нота. Спой её, затем названный интервал вверх. Правильную ноту услышишь после попытки.') },
    { key: 'diction', title: _('Дикция: скороговорки'), min: 1.5, short: false,
      how: _('Сначала медленно и очень чётко, потом быстрее. Губы и язык работают активно, челюсть свободна.') }
  ];
  function defaultEx() {  // the program: long break → the full one; exercises added later get their default
    var full = $('wu').dataset.long === '1';
    if (!cfg.ex) cfg.ex = {};
    EX.forEach(function (e) { if (!(e.key in cfg.ex)) cfg.ex[e.key] = full || e.short; });
  }
  defaultEx();
  if (!profiles['']) save();  // first time: this computer's settings so far become its profile

  var SCALE5 = [0, 2, 4, 5, 7, 5, 4, 2, 0], D_SCALE5 = [0.42, 0.42, 0.42, 0.42, 0.42, 0.42, 0.42, 0.42, 0.84];
  var ARP = [0, 4, 7, 12, 7, 4, 0], D_ARP = [0.45, 0.45, 0.45, 0.6, 0.45, 0.45, 0.9];
  var OCT = [0, 12, 0], D_OCT = [1, 1.1, 1.3];
  // n: "sing a minor third up", nom: "this is a minor third"
  var IVS = [{ s: 3, n: _('малую терцию'), nom: _('малая терция') }, { s: 4, n: _('большую терцию'), nom: _('большая терция') },
             { s: 5, n: _('кварту'), nom: _('кварта') }, { s: 7, n: _('квинту'), nom: _('квинта') },
             { s: 9, n: _('большую сексту'), nom: _('большая секста') }, { s: 12, n: _('октаву'), nom: _('октава') }];
  // tongue twisters of the interface's language (a pack gives its own, not a translation)
  var TWISTERS = [
    _('ми-мэ-ма-мо-му<br>би-бэ-ба-бо-бу<br>ри-рэ-ра-ро-ру'),
    _('Шла Саша по шоссе и сосала сушку'),
    _('Карл у Клары украл кораллы,<br>а Клара у Карла украла кларнет'),
    _('На дворе трава, на траве дрова.<br>Не руби дрова на траве двора'),
    _('От топота копыт пыль по полю летит'),
    _('Бык тупогуб, тупогубенький бычок,<br>у быка бела губа была тупа'),
    _('Тридцать три корабля лавировали, лавировали,<br>да не вылавировали'),
    _('Четыре чёрненьких чумазеньких чертёнка<br>чертили чёрными чернилами чертёж'),
    _('Ехал Грека через реку, видит Грека — в реке рак.<br>Сунул Грека руку в реку, рак за руку Греку цап!'),
    _('Сшит колпак не по-колпаковски,<br>вылит колокол не по-колоколовски'),
    _('Повар Павел, повар Пётр.<br>Павел парил, Пётр пёк')
  ];

  function T(sec) { return sec / (cfg.tempo || 1); }
  function seq(offs, durs, root) {
    var notes = [], s = 0;
    for (var i = 0; i < offs.length; i++) { var d = T(durs[i]); notes.push({ m: root + offs[i], s: s, d: d }); s += d; }
    return { notes: notes, dur: s };
  }
  // roots for a pattern spanning `span` semitones: climb by semitones inside the range, then come back a little
  function rootsFor(span, startOff, up, down) {
    var lo = cfg.low, hi = cfg.high;
    var r0 = Math.max(lo, Math.min(lo + startOff, hi - span));
    var r1 = Math.max(r0, Math.min(r0 + up, hi - span));
    var out = [], r;
    for (r = r0; r <= r1; r++) out.push(r);
    for (r = r1 - 1; r >= Math.max(r0, r1 - down); r--) out.push(r);
    return out;
  }
  function rootStep(r) { return _('от {note} ({en})', { note: nameRu(r), en: nameEn(r) }); }
  function pattern(offs, durs, startOff, up, down) {
    return {
      reps: function () { return rootsFor(Math.max.apply(null, offs), startOff, up, down); },
      rep: function (root) { var ph = seq(offs, durs, root); return phraseRep({ listen: ph, sing: ph }); },
      step: rootStep
    };
  }

  var RUN = {
    breath: { reps: function () { return [1, 2, 3]; }, rep: breathRep },
    siren: {
      reps: function () {
        var r = cfg.low + 1, room = cfg.high - r;
        var spans = [5, 7, 9, 12, 14].filter(function (s) { return s <= room; });
        return (spans.length ? spans : [Math.max(2, room)]).map(function (s) { return { r: r, s: s }; });
      },
      rep: function (x) {
        var d = T(1.6 + x.s * 0.07);
        var ph = { notes: [{ m: x.r, m2: x.r + x.s, s: 0, d: d }, { m: x.r + x.s, m2: x.r, s: d, d: d }], dur: 2 * d };
        return phraseRep({ listen: ph, sing: ph, tolMul: 1.5 });
      },
      step: function (x) { return _('до {note} ({en})', { note: nameRu(x.r + x.s), en: nameEn(x.r + x.s) }); }
    },
    hum: pattern(SCALE5, D_SCALE5, 2, 5, 2),
    scale: pattern(SCALE5, D_SCALE5, 4, 6, 3),
    arp: pattern(ARP, D_ARP, 1, 5, 2),
    oct: pattern(OCT, D_OCT, 2, 3, 0),
    long: {
      reps: function () {
        var lo = cfg.low, sp = cfg.high - cfg.low;
        return [0.3, 0.45, 0.6, 0.5, 0.35, 0.7].map(function (f) { return Math.round(lo + sp * f); });
      },
      rep: function (m) {
        return phraseRep({ listen: { notes: [{ m: m, s: 0, d: 1.5 }], dur: 1.5 },
                           sing: { notes: [{ m: m, s: 0, d: 5 }], dur: 5 }, long: true });
      },
      step: function (m) { return TWO ? nameRu(m) + ' (' + nameEn(m) + ')' : nameEn(m); }
    },
    intervals: {
      reps: function () {
        var room = cfg.high - cfg.low;
        return shuffle(IVS.filter(function (v) { return v.s + 3 <= room; })).map(function (v) {
          var a = cfg.low + 2, b = Math.max(a, cfg.high - v.s - 1);
          return { iv: v, r: a + Math.floor(Math.random() * (b - a + 1)) };
        });
      },
      rep: intervalRep,
      step: function (x) { return rootStep(x.r); }
    },
    diction: {
      reps: function () { return [TWISTERS[0]].concat(shuffle(TWISTERS.slice(1)).slice(0, 4)); },
      rep: dictionRep
    }
  };

  // ---------- audio out: reference tones ----------
  var ctx = null, out = null, wave = null, voices = [];
  function audio() {
    if (!ctx) {
      ctx = new (window.AudioContext || window.webkitAudioContext)();
      out = ctx.createGain(); out.gain.value = cfg.vol / 100; out.connect(ctx.destination);
      var re = new Float32Array([0, 1, 0.5, 0.28, 0.14, 0.08, 0.04, 0.02]);  // soft, organ-like timbre
      wave = ctx.createPeriodicWave(re, new Float32Array(re.length));
    }
    if (ctx.state === 'suspended') ctx.resume();
    return ctx;
  }
  function now() { return ctx ? ctx.currentTime : performance.now() / 1000; }
  function tone(m, t0, d, m2) {
    var o = ctx.createOscillator(), g = ctx.createGain();
    o.setPeriodicWave(wave);
    o.frequency.setValueAtTime(m2f(m), t0);
    if (m2 != null && m2 !== m) o.frequency.exponentialRampToValueAtTime(m2f(m2), t0 + d);
    g.gain.setValueAtTime(0, t0);
    g.gain.linearRampToValueAtTime(0.32, t0 + 0.015);
    g.gain.setTargetAtTime(0.2, t0 + 0.015, 0.15);
    g.gain.setTargetAtTime(0, t0 + d, 0.04);
    o.connect(g); g.connect(out);
    o.start(t0); o.stop(t0 + d + 0.3);
    var v = { o: o, g: g };
    voices.push(v);
    o.onended = function () { var i = voices.indexOf(v); if (i >= 0) voices.splice(i, 1); };
  }
  function hush() {
    if (!ctx) return;
    var t = ctx.currentTime;
    voices.slice().forEach(function (v) {
      try { v.g.gain.cancelScheduledValues(t); v.g.gain.setTargetAtTime(0, t, 0.02); v.o.stop(t + 0.15); } catch (e) { /* already stopped */ }
    });
  }
  function playPhrase(ph, t0, filter) {
    ph.notes.forEach(function (n) { if (!filter || filter(n)) tone(n.m, t0 + n.s, n.d, n.m2); });
  }

  // ---------- microphone + pitch ----------
  // mic.on: a voice source is live; mic.src: 'mic' (this device's microphone) or 'phone' (see "the phone" below)
  var mic = { on: false, src: null, an: null, buf: null, stream: null };
  var cur = { midi: null, rms: 0, raw: [] }, hist = [];
  var GATE = 0.003;  // silence gate (≈ −50 dBFS); noise is rejected by YIN itself (no periodicity)
  function micAvailable() { return !!(window.isSecureContext && navigator.mediaDevices && navigator.mediaDevices.getUserMedia); }
  function micStatus(text, bad) { var el = $('micStatus'); el.textContent = text; el.className = 'small ' + (bad ? 'off' : 'muted'); }
  function micStop() {
    if (mic.stream) mic.stream.getTracks().forEach(function (t) { t.stop(); });
    mic.on = false; mic.stream = null;
  }
  async function micStart() {
    if (!micAvailable()) { $('wuInsecure').hidden = false; micStatus(_('Микрофон недоступен по этому адресу — см. подсказку вверху.'), true); return false; }
    audio();
    phoneStop();
    micStop();
    var c = { echoCancellation: false, noiseSuppression: false, autoGainControl: false };
    if (cfg.dev) c.deviceId = { exact: cfg.dev };
    var st;
    try {
      st = await navigator.mediaDevices.getUserMedia({ audio: c });
    } catch (e) {
      if (cfg.dev) { cfg.dev = ''; save(); return micStart(); }
      micStatus(_('Нет доступа к микрофону: {err}. Разреши микрофон в адресной строке и нажми ещё раз.', { err: e.message || e.name }), true);
      return false;
    }
    mic.stream = st;
    var src = ctx.createMediaStreamSource(st);
    mic.an = ctx.createAnalyser(); mic.an.fftSize = 4096; mic.buf = new Float32Array(mic.an.fftSize);
    src.connect(mic.an);  // not to the speakers
    mic.on = true; mic.src = 'mic';
    var tr = st.getAudioTracks()[0];
    micStatus(_('Слушаю: {mic}. Пой — справа видно ноту.', { mic: (tr && tr.label) || _('микрофон') }));
    srcButtons();
    idleText();
    listDevices();
    return true;
  }
  function srcButtons() {
    var ph = mic.src === 'phone';
    $('bMic').textContent = mic.on && !ph ? _('🎤 Микрофон включён') : _('🎤 Включить микрофон');
    $('bMic').classList.toggle('on', mic.on && !ph);
    $('bPhone').textContent = ph && mic.on ? _('📱 Слушаю телефон') : _('📱 Телефон как микрофон');
    $('bPhone').classList.toggle('on', ph);
    if (ph) $('micDev').hidden = true;
    phoneChips();
    setSinger(whoNow());
  }

  // ---------- who sings: settings, history and the name on screen follow them ----------
  function whoNow() {
    if (cfg.src !== 'phone') return '';
    return phone.slot != null ? sname(phoneName()) : singer;  // the phone dropped out for a moment: still them
  }
  var pendingSinger = null;
  function setSinger(name, force) {
    if (running || measuring) { pendingSinger = name; whoShow(); return; }  // not in the middle of a warm-up
    pendingSinger = null;
    if (name !== singer || force) {
      singer = name;
      var p = profiles[name];
      if (p) useProfile(p);
      else { cfg.low = null; cfg.high = null; }  // someone new: the voice is theirs to choose, the rest stays as it was
      defaultEx();
      cfgToUi();
      Array.prototype.forEach.call(document.querySelectorAll('.wu-last'), function (s) { s.hidden = s.dataset.singer !== name; });
      histShow(name);
    }
    whoShow();
  }
  function cfgToUi() {
    syncRange();
    $('cMode').value = cfg.mode; $('cTol').value = String(cfg.tol); $('cTempo').value = String(cfg.tempo);
    var list = $('wuList');
    EX.forEach(function (e, i) { if (list.children[i]) list.children[i].querySelector('input').checked = !!cfg.ex[e.key]; });
    zone(); progTime();
  }
  function dot(c) { return /^#[0-9a-f]{6}$/i.test(c || '') ? '<i class="dot" style="background:' + c + '"></i>' : ''; }
  function whoShow() {
    var el = $('wuWho'), ph = cfg.src === 'phone', p = null;
    phone.list.forEach(function (x) { if (x.slot === phone.slot) p = x; });
    if (ph && p) {
      el.innerHTML = dot(p.color) + (mic.on ? _('📱 <b>{name}</b> распевается', { name: esc(phoneName()) })
                                            : _('📱 <b>{name}</b> на связи', { name: esc(phoneName()) }));
    }
    else if (ph) el.innerHTML = singer ? _('📱 <b>{name}</b> · ждём телефон', { name: esc(singer) }) : _('📱 ждём телефон');
    else el.innerHTML = mic.on ? _('🎤 микрофон компьютера') : '';
    $('wuFor').innerHTML = singer
      ? _('Голос, режим и программа ниже — для «<b>{name}</b>»: у каждого телефона свои, по имени в приложении.', { name: esc(singer) })
      : _('Голос, режим и программа ниже — для этого компьютера: у каждого телефона свои, по имени в приложении.');
  }
  function phoneChips() {  // the connected phones; a click chooses who is heard
    var box = $('phoneList');
    box.hidden = !(cfg.src === 'phone' && phone.list.length);
    box.innerHTML = '';
    if (box.hidden) return;
    var l = document.createElement('span'); l.className = 'muted small'; l.textContent = _('Подключены:'); box.appendChild(l);
    phone.list.forEach(function (p) {
      var b = document.createElement('button'), cur = p.slot === phone.slot;
      b.type = 'button'; b.className = 'btn small' + (cur ? ' on' : '');
      b.innerHTML = dot(p.color) + p.slot + ' · ' + esc(p.name || _('без имени'));
      b.title = cur ? _('Этот телефон слушаю') : _('Слушать этот телефон');
      b.onclick = function () { phoneSlot(p.slot); phoneStatus(); };
      box.appendChild(b);
    });
  }
  var histView = '';
  function histShow(name) {  // the table shows one singer's warm-ups
    histView = name;
    var any = false;
    Array.prototype.forEach.call($('wuHist').querySelectorAll('tr[data-singer]'), function (r) {
      var on = r.dataset.singer === name; r.hidden = !on; any = any || on;
    });
    $('wuHist').querySelector('tr.empty').hidden = any;
    $('histWho').textContent = '— ' + (name || _('этот компьютер'));
    var anyS = false, old = false;  // their songs through a phone (karaoke/web/scores.py)
    Array.prototype.forEach.call($('songHist').querySelectorAll('tr[data-singer]'), function (r) {
      var on = r.dataset.singer === name; r.hidden = !on; anyS = anyS || on; old = old || (on && r.classList.contains('old'));
    });
    $('songHist').querySelector('tr.empty').hidden = anyS;
    $('songHistOld').hidden = !old;
    $('songHistWho').textContent = '— ' + (name || _('этот компьютер'));
    var names = (WU.singers || []).slice();
    if (names.indexOf(singer) < 0) names.unshift(singer);
    var box = $('histSingers'); box.innerHTML = ''; box.hidden = names.length < 2;
    names.forEach(function (n) {
      var b = document.createElement('button');
      b.type = 'button'; b.className = 'btn small' + (n === histView ? ' on' : '');
      b.textContent = (n ? '📱 ' + n : _('🎤 этот компьютер')) + (n === singer ? ' · ' + _('сейчас') : '');
      b.onclick = function () { histShow(n); };
      box.appendChild(b);
    });
  }

  // ---------- the phone as the microphone ----------
  // The Cat RaOke app streams to the server; the server finds the pitch and sends it here over /ws/stage
  // ("voice" messages, see karaoke/live). Works on any address, https or not. Frames come 0.1–0.3 s late, each with
  // the moment it was sung: they go into the scoring at that moment of this page's clock, so the score is as fair as
  // with a microphone here; only the line on screen trails a little.
  var phone = { want: false, ws: null, list: [], slot: null, q: [], raw: [], offs: [], ages: [], lag: 0.3,
                last: -1e9, fedT: -1e9, retry: null };
  function esc(s) {
    return String(s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; });
  }
  function phoneName() {
    for (var i = 0; i < phone.list.length; i++) if (phone.list[i].slot === phone.slot) return phone.list[i].name || _('без имени');
    return _('без имени');
  }
  function phoneConnect() {
    if (phone.ws || cfg.src !== 'phone') return;
    var ws;
    try { ws = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/ws/stage'); }
    catch (e) { phoneRetry(); return; }
    phone.ws = ws;
    ws.onopen = function () { phoneListen(); phoneStatus(); };
    ws.onmessage = function (ev) { var m; try { m = JSON.parse(ev.data); } catch (e) { return; } phoneMsg(m); };
    ws.onclose = function () {
      if (phone.ws !== ws) return;  // closed on purpose
      phone.ws = null; phone.list = []; phoneSlot(null);
      phoneStatus(); phoneRetry();
    };
  }
  function phoneRetry() { clearTimeout(phone.retry); if (cfg.src === 'phone') phone.retry = setTimeout(phoneConnect, 2000); }
  function phoneSend(m) { if (phone.ws && phone.ws.readyState === 1) phone.ws.send(JSON.stringify(m)); }
  function phoneListen() { if (phone.want && phone.slot != null) phoneSend({ type: 'listen', slot: phone.slot }); }
  // which phone is heard; mic.on = the phone source is chosen and a phone is there
  function phoneSlot(s) {
    var changed = s !== phone.slot;
    phone.slot = s;
    var on = mic.src === 'phone' && phone.want && s != null;
    if (changed || (mic.src === 'phone' && on !== mic.on)) {
      phone.q = []; phone.raw = []; phone.offs = []; phone.ages = []; phone.fedT = now(); cur.midi = null; cur.rms = 0;
    }
    if (changed) phoneListen();
    if (mic.src === 'phone' && on !== mic.on) { mic.on = on; idleText(); }
    srcButtons();
  }
  function phoneMsg(m) {
    if (m.type === 'phones') {
      var list = (m.list || []).filter(function (p) { return p.connected; });
      phone.list = list;
      var keep = list.some(function (p) { return p.slot === phone.slot; });
      phoneSlot(keep ? phone.slot : list.length ? list[0].slot : null);  // also redraws the list and follows the name
      phoneStatus();
    } else if (m.type === 'voice' && m.slot === phone.slot && mic.src === 'phone' && mic.on && m.f && m.f.length) {
      var at = now(), o = phone.offs;
      o.push(at - m.now);  // this page's clock minus the server's, plus the trip here
      if (o.length > 50) o.shift();
      var off = Math.min.apply(null, o);  // the quickest trip: the least jitter
      if (at - m.now - off > 2) { phone.offs = [at - m.now]; off = at - m.now; }  // a clock jumped (the page slept)
      for (var i = 0; i < m.f.length; i++) phone.q.push({ t: m.f[i][0] + off, m: m.f[i][1], db: m.f[i][2] });
      if (phone.q.length > 3000) phone.q.splice(0, phone.q.length - 3000);
      var a = phone.ages;
      a.push(at - (m.f[0][0] + off));
      if (a.length > 30) a.shift();
      phone.lag = clamp(Math.max.apply(null, a) + 0.03, 0.05, 1.5);
      phone.last = at;
    }
  }
  // the phone's frames into the line, the tuner and the scoring, each at the moment it was sung
  function phoneFeed(t) {
    var q = phone.q;
    while (q.length && q[0].t <= t) {
      var f = q.shift();
      if (f.t <= phone.fedT) continue;
      phone.fedT = f.t;
      var r = phone.raw, m = f.m;
      r.push(m); if (r.length > 9) r.shift();
      if (m == null) cur.midi = null;
      else {
        var v = r.filter(function (x) { return x != null; });
        if (v.length < 5) cur.midi = m;
        else { v.sort(function (x, y) { return x - y; }); cur.midi = v[v.length >> 1]; }  // median of 90 ms: no octave jumps
      }
      cur.rms = Math.pow(10, f.db / 20);
      feed(f.t, cur.midi, cur.rms);
    }
    if (t - phone.last > 1 && t - phone.lag > phone.fedT) {  // the phone went quiet: the steps go on without it
      phone.fedT = t - phone.lag; cur.midi = null; cur.rms = 0; phone.raw = [];
      feed(phone.fedT, null, 0);
    }
  }
  function phoneLagNow() { return mic.src === 'phone' && mic.on ? phone.lag : 0; }
  function phoneStatus() {
    if (cfg.src !== 'phone') return;
    var el = $('micStatus'), bad = false, html;
    if (!phone.ws || phone.ws.readyState !== 1) html = _('Связываюсь с караоке…');
    else if (!phone.list.length) {
      bad = true;
      html = _('Телефон не подключён. Открой на телефоне приложение Cat RaOke и нажми «Подключиться».') + ' ' +
             _('Приложения ещё нет — <a href="/app" target="_blank">вот оно</a> (там адрес и ссылка для телефона).');
    } else if (!phone.want) {
      html = _('Телефон «{name}» на связи. Нажми «📱 Телефон как микрофон», чтобы слушать его.', { name: esc(phoneName()) });
    } else {
      html = _('Слушаю телефон «{name}» — держи его у рта и пой, справа видно ноту.', { name: esc(phoneName()) }) +
             (phone.ages.length ? ' ' + _('Звук идёт с телефона ≈ {ms} мс: линия чуть отстаёт, на оценку это не влияет.',
                                          { ms: Math.round(phone.lag * 100) * 10 }) : '');
    }
    el.innerHTML = html; el.className = 'small ' + (bad ? 'off' : 'muted');
  }
  function phoneStart() {
    audio();
    micStop();
    mic.src = 'phone'; cfg.src = 'phone'; save();
    phone.want = true; phone.last = -1e9;
    phoneConnect(); phoneListen();
    phoneSlot(phone.slot);
    phoneStatus(); idleText();
  }
  function phoneStop() {  // back to this device's microphone
    if (cfg.src !== 'phone' && mic.src !== 'phone') return;
    phoneSend({ type: 'listen', off: true });
    var ws = phone.ws;
    phone.ws = null; phone.want = false; phone.list = []; phone.slot = null;
    clearTimeout(phone.retry);
    if (ws) ws.close();
    if (mic.src === 'phone') { mic.on = false; mic.src = null; }
    cfg.src = ''; save();
    srcButtons();
  }
  async function listDevices() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.enumerateDevices) return;
    var ds = (await navigator.mediaDevices.enumerateDevices()).filter(function (d) { return d.kind === 'audioinput'; });
    var curId = mic.stream ? mic.stream.getAudioTracks()[0].getSettings().deviceId : '';
    var sel = $('micDev'); sel.innerHTML = '';
    ds.forEach(function (d, i) {
      var o = document.createElement('option'); o.value = d.deviceId; o.textContent = d.label || _('Микрофон {n}', { n: i + 1 });
      if (d.deviceId === curId) o.selected = true;
      sel.appendChild(o);
    });
    sel.hidden = ds.length < 2;
  }

  // YIN (de Cheveigné & Kawahara): cumulative-mean-normalised difference, first dip under the threshold
  var yd = null;
  function detect(buf, sr) {
    var W = buf.length >> 1, tMin = Math.floor(sr / 1000), tMax = Math.min(W - 1, Math.floor(sr / 60));
    if (!yd || yd.length < tMax + 2) yd = new Float32Array(tMax + 2);
    var d = yd, tau, i, s, x, run = 0;
    d[0] = 1;
    for (tau = 1; tau <= tMax; tau++) {
      s = 0;
      for (i = 0; i < W; i++) { x = buf[i] - buf[i + tau]; s += x * x; }
      run += s;
      d[tau] = run > 0 ? s * tau / run : 1;
    }
    var best = -1;
    for (tau = tMin; tau <= tMax; tau++) {
      if (d[tau] < 0.15) { while (tau + 1 <= tMax && d[tau + 1] < d[tau]) tau++; best = tau; break; }
    }
    if (best < 1) return null;
    var a = d[best - 1], b = d[best], c = best + 1 <= tMax ? d[best + 1] : b;
    var den = a + c - 2 * b, shift = den ? clamp((a - c) / (2 * den), -1, 1) : 0;
    return sr / (best + shift);
  }
  function sense() {
    if (!mic.on || mic.src !== 'mic') { cur.midi = null; cur.rms = 0; return; }
    mic.an.getFloatTimeDomainData(mic.buf);
    var b = mic.buf, s = 0, i;
    for (i = 0; i < b.length; i++) s += b[i] * b[i];
    var rms = Math.sqrt(s / b.length);
    cur.rms = rms;
    var m = null;
    if (rms > GATE) {
      var f = detect(b, ctx.sampleRate);
      if (f && f > 60 && f < 1000) m = f2m(f);
    }
    var raw = cur.raw; raw.push(m); if (raw.length > 5) raw.shift();
    if (m == null) { cur.midi = null; return; }
    var v = raw.filter(function (x) { return x != null; });
    if (v.length < 3) { cur.midi = m; return; }
    v.sort(function (p, q) { return p - q; });
    cur.midi = v[v.length >> 1];  // median of the last frames: kills single-frame octave jumps
  }

  // ---------- run control: pause / again / skip / stop ----------
  function Interrupt(why) { this.why = why; }
  var ctl = { why: null, resume: null, next: false };
  var collector = null;  // per-frame callback while a step listens to the microphone
  function sleep(sec, allowNext) {
    ctl.next = false;
    return new Promise(function (res, rej) {
      var until = performance.now() + Math.max(0, sec) * 1000;
      (function tick() {
        if (ctl.why) return rej(new Interrupt(ctl.why));
        if (allowNext && ctl.next) { ctl.next = false; return res(); }
        if (performance.now() >= until) return res();
        setTimeout(tick, 25);
      })();
    });
  }
  function press(a) {
    if (!running) return;
    if (a === 'next') { ctl.next = true; return; }
    if (ctl.resume) { var r = ctl.resume; ctl.resume = null; r(a === 'pause' || a === 'resume' ? 'again' : a); return; }
    if (a === 'resume') return;
    ctl.why = a; hush(); collector = null;
  }
  function setPaused(on) {
    $('bPause').textContent = on ? _('▶ Продолжить') : _('⏸ Пауза');
    if (on) { $('wuRes').innerHTML = _('⏸ Пауза. «Продолжить» повторит этот шаг.'); view.label = _('Пауза'); }
  }
  // run fn; on an interrupt return {why}, waiting through a pause first
  async function attempt(fn) {
    try { return { ok: true, v: await fn() }; } catch (e) {
      if (!(e instanceof Interrupt)) throw e;
      var why = ctl.why || e.why; ctl.why = null; hush(); collector = null;
      if (why === 'pause') {
        setPaused(true);
        why = await new Promise(function (r) { ctl.resume = r; });
        setPaused(false);
      }
      return { why: why };
    }
  }

  // ---------- one phrase: listen, then sing (or sing together) ----------
  var LAG = 0.08, GRACE = 0.12;  // reaction/latency allowance; note onsets are not scored
  function targetAt(ph, t) {
    if (!ph) return null;
    for (var i = 0; i < ph.notes.length; i++) {
      var n = ph.notes[i];
      if (t >= n.s && t < n.s + n.d) {
        var m = n.m2 != null ? n.m + (n.m2 - n.m) * (t - n.s) / n.d : n.m;
        return { m: m, n: n, grace: t - n.s < GRACE };
      }
    }
    return null;
  }
  function newStats() { return { n: 0, hit: 0, voiced: 0, sum: 0, sum2: 0, k: 0, all: 0 }; }
  function addStat(st, dev, tol) {
    st.n++;
    if (dev == null) return;
    st.voiced++; st.all += dev;
    if (Math.abs(dev) <= tol) st.hit++;
    if (Math.abs(dev) <= 150) { st.sum += dev; st.sum2 += dev * dev; st.k++; }
  }
  function result(st) {
    if (!mic.on || !st.n) return { acc: null };
    var mean = st.k ? st.sum / st.k : null;
    // cents: tendency over near misses only (±1.5 semitones); centsAll: where the voice actually was, gross misses included
    return { acc: 100 * st.hit / st.n, cents: mean, centsAll: st.voiced ? st.all / st.voiced : null, voiced: st.voiced / st.n,
             sd: st.k > 1 ? Math.sqrt(Math.max(0, st.sum2 / st.k - mean * mean)) : null, n: st.n, hit: st.hit, k: st.k };
  }
  async function phraseRep(o) {
    var together = cfg.mode === 'together' && !o.noTogether;
    var tol = cfg.tol * (o.tolMul || 1);
    if (!together) {
      var t0 = ctx.currentTime + 0.1;
      playPhrase(o.listen, t0, o.listenOnly);
      setView({ phase: 'listen', phrase: o.listen, t0: t0, tol: tol });
      await sleep(o.listen.dur + 0.15);
    }
    var t1 = ctx.currentTime + (together ? 1.0 : 0.75);
    if (together) playPhrase(o.sing, t1);
    var st = newStats(), trace = [];
    setView({ phase: 'sing', phrase: o.sing, t0: t1, trace: trace, tol: tol });
    collector = function (tNow, m) {
      var t = tNow - t1;
      if (t < -0.2 || t > o.sing.dur + 0.2) return;
      var tg = targetAt(o.sing, t - LAG), dev = (tg && m != null) ? (m - tg.m) * 100 : null;
      trace.push({ t: t, m: m, dev: dev, n: tg ? tg.n : null });
      if (tg && !tg.grace && (!o.scoreOnly || o.scoreOnly(tg.n))) addStat(st, dev, tol);
    };
    // a phone's voice comes a little late: wait for the end of the phrase to arrive too
    try { await sleep(t1 - ctx.currentTime + o.sing.dur + 0.3 + phoneLagNow()); } finally { collector = null; }
    var r = result(st);
    if (!o.keepRes) showRep(r, o);
    return r;
  }
  function showRep(r, o) {
    var el = $('wuRes');
    if (r.acc == null) { el.innerHTML = '&nbsp;'; return; }
    if (r.voiced < 0.2) { el.innerHTML = '<span class="near">' + _('Почти не слышно голоса — ближе к микрофону или чуть громче.') + '</span>'; return; }
    var cls = r.acc >= 70 ? 'ok' : r.acc >= 40 ? 'near' : 'off';
    var s = _('Попадание {pct}', { pct: '<b class="' + cls + '">' + Math.round(r.acc) + '%</b>' });
    if (r.cents != null) s += ' · ' + tendency(r.cents);
    if (o && o.long && r.sd != null) s += ' · ' + _('качание ±{sd}¢', { sd: Math.round(r.sd) });
    el.innerHTML = s;
  }

  async function intervalRep(x) {
    var root = { m: x.r, s: 0, d: T(1.2) }, tgt = { m: x.r + x.iv.s, s: T(1.2) + 0.2, d: T(1.6), hidden: true };
    var ph = { notes: [root, tgt], dur: tgt.s + tgt.d };
    $('wuRes').innerHTML = _('Спой <b>{iv}</b> вверх: сначала нижнюю ноту, потом верхнюю.', { iv: x.iv.n });
    var r = await phraseRep({ listen: ph, sing: ph, noTogether: true, keepRes: true,
                              listenOnly: function (n) { return !n.hidden; }, scoreOnly: function (n) { return n.hidden; } });
    tgt.hidden = false;
    var t = ctx.currentTime + 0.05;
    tone(root.m, t, 0.5); tone(tgt.m, t + 0.55, 0.9);
    r.ok = r.acc == null ? null : r.acc >= 50;
    var name = x.iv.nom, miss = r.voiced < 0.4 ? _('верхнюю ноту почти не слышно')
      : r.centsAll == null || Math.abs(r.centsAll) < 15 ? _('нота неровная')
      : r.centsAll > 0 ? _('спета выше на {dev}', { dev: fmtDev(r.centsAll) }) : _('спета ниже на {dev}', { dev: fmtDev(r.centsAll) });
    var kw = { name: name, miss: miss, a: nameRu(root.m), b: nameRu(tgt.m) };
    $('wuRes').innerHTML = r.ok == null ? _('Вот так звучит {name}: {a} → {b}', kw)
      : r.ok ? _('<span class="ok">✓ Точно</span> — {name} ({a} → {b})', kw)
      : _('<span class="off">✗ Мимо</span> — {miss}. Слушай: {a} → {b}', kw);
    await sleep(1.8);
    return r;
  }

  async function breathRep() {
    var b = { stage: 'in', t0: ctx.currentTime, dur: 4, secs: null, on: false, best: bestBreath };
    setView({ phase: 'breath', b: b });
    var quiet = [];
    collector = function (t, m, rms) { quiet.push(rms); };
    try { await sleep(4); } finally { collector = null; }
    quiet.sort(function (p, q) { return p - q; });
    var thr = Math.max(0.004, (quiet.length ? quiet[Math.floor(quiet.length * 0.3)] : 0.002) * 3);
    b.stage = 'out'; b.t0 = ctx.currentTime; b.dur = mic.on ? 20 : 15;
    var start = null, last = null, done = false;
    collector = function (t, m, rms) {
      if (!mic.on) return;
      if (rms > thr) { if (start == null) start = t; last = t; }
      if (start != null) {
        b.secs = last - start; b.on = t - last < 0.25;
        if (t - last > 0.7 && b.secs > 0.8) done = true;
      } else if (t - b.t0 > 8) done = true;  // no "sss" heard at all
    };
    var tEnd = performance.now() + (mic.on ? 45000 : 15000);
    try { while (!done && performance.now() < tEnd) await sleep(0.1); } finally { collector = null; }
    var secs = mic.on && start != null ? b.secs : null;
    if (secs != null && (bestBreath == null || secs > bestBreath)) bestBreath = secs;
    b.best = bestBreath;
    $('wuRes').innerHTML = !mic.on ? '&nbsp;'
      : secs == null ? '<span class="near">' + _('Не слышно «ссс» — придвинься к микрофону.') + '</span>'
      : _('Выдох: <b>{s} с</b>', { s: secs.toFixed(1) }) + (bestBreath ? ' · ' + _('лучший {s} с', { s: bestBreath.toFixed(1) }) : '') +
        (secs < 10 ? ' — ' + _('набирай воздух глубже, «в живот», и выпускай экономнее') : secs >= 20 ? ' — ' + _('отлично') : '');
    b.stage = 'rest'; b.t0 = ctx.currentTime; b.dur = 2.5;
    await sleep(2.5);
    return { secs: secs };
  }

  async function dictionRep(txt) {
    setView({ phase: 'text' });
    $('wuTextLine').innerHTML = txt; $('wuText').hidden = false;
    try { await sleep(15, true); } finally { $('wuText').hidden = true; }
    return {};
  }

  // ---------- session ----------
  var running = false, session = null, bestBreath = null;
  function progress(ex, i, n, rep) {
    var step = RUN[ex.key].step;
    $('wuStep').textContent = '· ' + _('{i} из {n}', { i: i + 1, n: n }) + (step ? ' · ' + step(rep) : '');
  }
  async function runExercise(ex) {
    var a = await attempt(function () { setView({ phase: 'count', label: ex.title, until: ctx.currentTime + 2.5 }); return sleep(2.5); });
    if (a.why === 'stop') throw new Interrupt('stop');
    if (a.why === 'skip') return [];
    var reps = RUN[ex.key].reps(), res = [];
    for (var i = 0; i < reps.length; i++) {
      progress(ex, i, reps.length, reps[i]);
      a = await attempt(function () { return RUN[ex.key].rep(reps[i], i); });
      if (a.ok) { res.push(a.v); continue; }
      if (a.why === 'again') { i--; continue; }
      if (a.why === 'skip') break;
      throw new Interrupt('stop');
    }
    return res;
  }
  async function startSession() {
    if (running || measuring) return;
    if (!cfg.low || !cfg.high) {
      $('startNote').innerHTML = '<span class="off">' + _('Сначала выбери голос (кнопки выше) или измерь диапазон.') + '</span>';
      $('wuPresets').scrollIntoView({ behavior: 'smooth', block: 'center' });
      return;
    }
    var list = EX.filter(function (e) { return cfg.ex[e.key]; });
    if (!list.length) { $('startNote').innerHTML = '<span class="off">' + _('Отметь хотя бы одно упражнение.') + '</span>'; return; }
    audio();
    if (cfg.src === 'phone') { if (!phone.want) phoneStart(); }
    else if (!mic.on && micAvailable()) await micStart();
    running = true; bestBreath = null; ctl.why = null; ctl.resume = null;
    session = { t0: Date.now(), results: [], singer: singer };  // the warm-up is theirs even if a phone changes
    document.body.classList.add('wu-running');
    $('wuCtl').hidden = false; $('wuSummary').hidden = true; setPaused(false);
    $('wuStage').scrollIntoView({ behavior: 'smooth', block: 'start' });
    try {
      for (var i = 0; i < list.length; i++) {
        var ex = list[i];
        $('wuTitle').textContent = (i + 1) + '/' + list.length + ' · ' + ex.title;
        $('wuHow').textContent = ex.how; $('wuRes').innerHTML = '&nbsp;'; $('wuStep').textContent = '';
        var res = await runExercise(ex);
        session.results.push({ ex: ex, res: res });
      }
    } catch (e) {
      if (!(e instanceof Interrupt)) console.error(e);
    }
    hush(); collector = null; ctl.why = null; ctl.resume = null;
    running = false;
    document.body.classList.remove('wu-running');
    $('wuCtl').hidden = true; $('wuText').hidden = true;
    $('wuTitle').textContent = _('Свободный режим'); $('wuStep').textContent = ''; $('wuRes').innerHTML = '&nbsp;';
    setView({ phase: 'idle' }); idleText();
    finishSession();
    setSinger(pendingSinger != null ? pendingSinger : whoNow());
  }

  function aggregate(res) {
    var n = 0, hit = 0, k = 0, sum = 0, sds = [];
    res.forEach(function (r) {
      if (!r || r.acc == null) return;
      n += r.n; hit += r.hit; k += r.k; sum += (r.cents || 0) * r.k;
      if (r.sd != null) sds.push(r.sd);
    });
    if (!n) return { acc: null };
    return { acc: 100 * hit / n, cents: k ? sum / k : null, n: n, hit: hit, k: k,
             sd: sds.length ? sds.reduce(function (p, q) { return p + q; }, 0) / sds.length : null };
  }
  function r1(x) { return x == null ? null : Math.round(x * 10) / 10; }
  function finishSession() {
    var secs = (Date.now() - session.t0) / 1000, rows = [], N = 0, H = 0, K = 0, S = 0, breath = null, longSd = null;
    session.results.forEach(function (x) {
      var key = x.ex.key, res = x.res.filter(Boolean);
      if (!res.length) return;  // skipped
      var row = { key: key, title: x.ex.title, reps: res.length };
      if (key === 'breath') {
        res.forEach(function (r) { if (r.secs != null && (breath == null || r.secs > breath)) breath = r.secs; });
        row.best = r1(breath);
      } else if (key !== 'diction') {
        var a = aggregate(res);
        row.acc = r1(a.acc); row.cents = r1(a.cents); row.sd = r1(a.sd);
        if (a.acc != null) { N += a.n; H += a.hit; K += a.k; S += (a.cents || 0) * a.k; }
        if (key === 'long') longSd = a.sd;
        if (key === 'intervals') {
          row.tries = res.filter(function (r) { return r.ok != null; }).length;
          row.ok = res.filter(function (r) { return r.ok; }).length;
        }
      }
      rows.push(row);
    });
    var acc = N ? 100 * H / N : null, cents = K ? S / K : null;
    renderSummary(rows, acc, cents, breath, longSd, secs);
    if (rows.length) {
      var data = { seconds: Math.round(secs), accuracy: r1(acc), cents: r1(cents), breath: r1(breath),
                   low: cfg.low, high: cfg.high, details: rows, singer: session.singer };
      fetch('/warmup/log', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) })
        .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
        .then(function () {
          $('sumSaved').textContent = data.singer ? _('Сохранено в историю «{name}».', { name: data.singer })
                                                  : _('Сохранено в историю этого компьютера.');
          addHistRow(data);
        })
        .catch(function () { $('sumSaved').textContent = _('Не удалось сохранить в историю.'); });
    } else {
      $('sumSaved').textContent = _('Ни одно упражнение не пройдено — в историю не записано.');
    }
  }
  function renderSummary(rows, acc, cents, breath, longSd, secs) {
    var h = '<p>' + _('Длилась <b>{n} мин</b>', { n: Math.max(1, Math.round(secs / 60)) });
    if (acc != null) h += ' · ' + _('попадание в ноты {pct}', { pct: '<b class="' + (acc >= 70 ? 'ok' : acc >= 40 ? 'near' : 'off') + '">' + Math.round(acc) + '%</b>' }) + (cents != null ? ' · ' + tendency(cents) : '');
    else h += ' · ' + _('без микрофона — без оценки');
    h += '</p><table class="wu-sum">';
    rows.forEach(function (r) {
      var v;
      if (r.key === 'breath') v = r.best != null ? _('лучший выдох {s} с', { s: r.best.toFixed(1) }) : '—';
      else if (r.key === 'diction') v = r.reps + ' ' + plural(r.reps, 'скороговорка', 'скороговорки', 'скороговорок');
      else if (r.acc == null) v = r.reps + ' ' + plural(r.reps, 'повтор', 'повтора', 'повторов');
      else {
        v = Math.round(r.acc) + '%' + (r.cents != null ? ' · ' + tendency(r.cents) : '');
        if (r.key === 'long' && r.sd != null) v += ' · ' + _('качание ±{sd}¢', { sd: Math.round(r.sd) });
        if (r.key === 'intervals' && r.tries) v = _('угадано {ok} из {n}', { ok: r.ok, n: r.tries }) + ' · ' + v;
      }
      h += '<tr><td>' + r.title + '</td><td>' + v + '</td></tr>';
    });
    h += '</table>';
    var tips = [];
    if (cents != null && cents < -15) tips.push(_('Чаще поёшь <b>ниже</b> нот — обычное дело после перерыва. Помогает опора дыхания и привычка «услышать» ноту заранее, чуть сверху.'));
    if (cents != null && cents > 15) tips.push(_('Чаще поёшь <b>выше</b> нот — не толкай звук, пой легче и чуть тише.'));
    if (longSd != null && longSd > 25) tips.push(_('Долгие ноты «качаются» (±{sd}¢) — тяни тише и ровнее, на ровном выдохе; повтори «Долгую ноту».', { sd: Math.round(longSd) }));
    if (acc != null && acc < 50) tips.push(_('Попадание пока низкое — попробуй темп «медленно» или режим «Петь вместе с эталоном» в наушниках.'));
    if (breath != null && breath < 10) tips.push(_('Выдох короче 10 секунд — перед песней сделай ещё пару дыхательных подходов.'));
    if (acc != null && acc >= 75 && Math.abs(cents || 0) < 15) tips.push(_('Голос собран — можно петь.'));
    if (tips.length) h += '<ul class="wu-advice"><li>' + tips.join('</li><li>') + '</li></ul>';
    $('sumBody').innerHTML = h; $('sumSaved').textContent = '';
    $('wuSummary').hidden = false;
    $('wuSummary').scrollIntoView({ behavior: 'smooth', block: 'start' });
  }
  function addHistRow(d) {
    var tb = $('wuHist');
    var c = d.cents, dev = c == null ? '' : Math.abs(c) < 10 ? _('без сдвига')
      : c > 0 ? _('выше на {n}¢', { n: Math.round(Math.abs(c)) }) : _('ниже на {n}¢', { n: Math.round(Math.abs(c)) });
    var tr = document.createElement('tr');
    tr.innerHTML = '<td>' + _('только что') + '</td><td>' + _('{n} мин', { n: Math.max(1, Math.ceil(d.seconds / 60)) }) + '</td><td>' +
      (d.accuracy != null ? '<b>' + Math.round(d.accuracy) + '%</b>' : '<span class="muted">' + _('без микрофона') + '</span>') + '</td><td>' + dev +
      '</td><td>' + (d.breath ? _('{s} с', { s: d.breath.toFixed(1) }) : '') + '</td><td>' + nameEn(d.low) + '–' + nameEn(d.high) + '</td>';
    tr.dataset.singer = d.singer || '';
    tb.insertBefore(tr, tb.firstChild);
    if ((WU.singers = WU.singers || []).indexOf(tr.dataset.singer) < 0) WU.singers.unshift(tr.dataset.singer);
    histShow(tr.dataset.singer);
  }

  // ---------- range measuring ----------
  var measuring = false, measureCancel = null;
  function wait(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }
  function holdNote(html) {
    $('measureMsg').innerHTML = html;
    return new Promise(function (res, rej) {
      var buf = [], t0 = ctx.currentTime;
      measureCancel = function () { collector = null; rej(new Error('cancel')); };
      collector = function (t, m) {
        put($('measureNow'), m == null ? '—' : TWO ? nameRu(m) + '<small>' + nameEn(m) + '</small>' : nameEn(m));
        buf.push({ t: t, m: m });
        while (buf.length && buf[0].t < t - 1.5) buf.shift();
        if (t - t0 > 30) { collector = null; rej(new Error('timeout')); return; }
        if (t - t0 < 1.6) return;
        var v = buf.filter(function (p) { return p.m != null; }).map(function (p) { return p.m; });
        if (v.length < 20 || v.length < 0.85 * buf.length) return;
        v.sort(function (p, q) { return p - q; });
        if (v[Math.floor(v.length * 0.9)] - v[Math.floor(v.length * 0.1)] > 0.8) return;  // not steady yet
        collector = null; res(Math.round(v[v.length >> 1]));
      };
    });
  }
  async function measureRange() {
    if (running || measuring) return;
    if (cfg.src === 'phone') { if (!phone.want) phoneStart(); if (!mic.on) return; }  // no phone: the status says why
    else if (!mic.on && !(await micStart())) return;
    measuring = true; $('wuMeasure').hidden = false; $('bMeasure').disabled = true;
    try {
      var lo = await holdNote(_('1/2 · Спой самую <b>низкую</b> ноту, которую берёшь свободно, на «а» — и держи 2 секунды.'));
      $('measureMsg').innerHTML = _('Нижняя: <b>{note} {en}</b>', { note: nameRu(lo), en: nameEn(lo) });
      await wait(1200);
      var hi = await holdNote(_('2/2 · Теперь самую <b>высокую</b> удобную ноту — без крика и напряжения, тоже на «а».'));
      if (hi - lo < 7) {
        $('measureMsg').innerHTML = _('Вышло слишком узко ({lo}–{hi}). Попробуй ещё раз: внизу — расслабленно, вверху — легко.',
                                      { lo: nameEn(lo), hi: nameEn(hi) });
        await wait(3500);
      } else {
        cfg.low = lo; cfg.high = hi; save(); syncRange();
        $('measureMsg').innerHTML = _('Диапазон <b>{lo} — {hi}</b> ({n} {semitones}) сохранён.',
                                      { lo: nameEn(lo), hi: nameEn(hi), n: hi - lo, semitones: plural(hi - lo, 'полутон', 'полутона', 'полутонов') });
        await wait(2500);
      }
    } catch (e) {
      if (e.message === 'timeout') { $('measureMsg').textContent = _('Не удалось поймать ровную ноту. Пой ближе к микрофону и держи звук ровно.'); await wait(3000); }
    } finally {
      measuring = false; collector = null; measureCancel = null;
      if (pendingSinger != null) setSinger(pendingSinger);
      $('wuMeasure').hidden = true; $('bMeasure').disabled = false;
    }
  }

  // ---------- drawing ----------
  var cv = $('wuCanvas'), g = cv.getContext('2d');
  var view = { phase: 'idle' };
  var GUT = 46, TOP = 30, BOT = 10;
  function setView(v) {
    var lo = (cfg.low || 45) - 2, hi = (cfg.high || 65) + 2;  // whole range stays on screen: you see where you are in it
    if (v.phrase) v.phrase.notes.forEach(function (n) {
      lo = Math.min(lo, n.m - 1, n.m2 != null ? n.m2 - 1 : lo);
      hi = Math.max(hi, n.m + 1, n.m2 != null ? n.m2 + 1 : hi);
    });
    v.lo = lo; v.hi = hi;
    view = v;
  }
  function colorFor(p, tol) {
    if (p.dev == null || (p.n && p.n.hidden)) return '#8fd3ff';
    var a = Math.abs(p.dev);
    return a <= tol ? '#3ccf7a' : a <= 2 * tol ? '#f5b942' : '#ff5c5c';
  }
  function rrect(x, y, w, h, r) {
    g.beginPath();
    if (g.roundRect) g.roundRect(x, y, w, h, r); else g.rect(x, y, w, h);
  }
  function draw(t) {
    var rect = cv.getBoundingClientRect();
    if (!rect.width) return;
    var k = window.devicePixelRatio || 1, W = Math.round(rect.width * k), H = Math.round(rect.height * k);
    if (cv.width !== W || cv.height !== H) { cv.width = W; cv.height = H; }
    g.setTransform(k, 0, 0, k, 0, 0);
    var w = rect.width, h = rect.height;
    g.clearRect(0, 0, w, h);
    g.textBaseline = 'middle'; g.textAlign = 'left';
    if (view.phase === 'breath') return drawBreath(t, w, h);
    if (view.phase === 'count') return drawCount(t, w, h);
    if (view.phase === 'text') return;
    var lo = view.lo != null ? view.lo : (cfg.low || 45) - 2, hi = view.hi != null ? view.hi : (cfg.high || 65) + 2;
    var rowH = (h - TOP - BOT) / (hi - lo + 1);
    var Y = function (m) { return TOP + (hi - m + 0.5) * rowH; };
    g.font = '11px system-ui, sans-serif';
    for (var m = lo; m <= hi; m++) {
      var y = Y(m), p = pc(m), black = p === 1 || p === 3 || p === 6 || p === 8 || p === 10;
      if (black) { g.fillStyle = 'rgba(255,255,255,0.025)'; g.fillRect(GUT, y - rowH / 2, w - GUT, rowH); }
      if (p === 0) { g.fillStyle = 'rgba(255,255,255,0.10)'; g.fillRect(GUT, y + rowH / 2 - 0.5, w - GUT, 1); }
      // E/F and B/C are neighbours: on a tight grid label only C D F G A so names don't collide
      if (!black && (rowH >= 15 || p === 0 || (rowH >= 9 && p !== 4 && p !== 11))) { g.fillStyle = p === 0 ? '#c9ccd6' : '#6c7182'; g.fillText(nameEn(m), 6, y); }
    }
    if (cfg.low && cfg.high) {  // your range: a bar along the note names
      g.fillStyle = 'rgba(124,92,255,0.45)';
      g.fillRect(GUT - 6, Y(cfg.high) - rowH / 2, 3, Y(cfg.low) - Y(cfg.high) + rowH);
    }
    g.save(); g.beginPath(); g.rect(GUT, TOP - 2, w - GUT, h - TOP - BOT + 4); g.clip();
    if (view.phrase) drawPhrase(t, w, h, Y, rowH); else drawFree(t, w, h, Y);
    g.restore();
    drawLabel(t);
  }
  function drawLabel(t) {
    var lab = view.label || '', col = '#c9ccd6';
    if (!view.label) {
      if (view.phase === 'listen') lab = _('👂 Слушай');
      else if (view.phase === 'sing') { var s = t - view.t0; lab = s < 0 ? _('… приготовься') : _('🎤 Пой!'); if (s >= 0) col = '#ff4d8d'; }
      else lab = mic.on ? _('Свободный режим — пой, линия покажет ноту')
        : mic.src === 'phone' ? _('📱 Ждём телефон') : _('🎤 Включи микрофон, чтобы видеть свой голос');
    }
    g.font = '600 15px system-ui, sans-serif'; g.fillStyle = col; g.fillText(lab, GUT + 8, 15);
  }
  function drawPhrase(t, w, h, Y, rowH) {
    var ph = view.phrase, x0 = GUT + 8, x1 = w - 12, span = ph.dur + 0.5;
    var X = function (s) { return x0 + (s + 0.25) / span * (x1 - x0); };
    var rel = t - view.t0, active = view.phase === 'listen' || view.phase === 'sing';
    var act = active ? targetAt(ph, rel) : null, hh = Math.max(6, rowH * 0.72);
    ph.notes.forEach(function (n) {
      var on = act && act.n === n, xa = X(n.s), xb = X(n.s + n.d) - 2;
      if (n.hidden) {
        g.fillStyle = 'rgba(255,255,255,0.04)'; g.fillRect(xa, TOP, xb - xa, h - TOP - BOT);
        g.setLineDash([5, 4]); g.strokeStyle = '#555b6e'; g.lineWidth = 1;
        g.strokeRect(xa + 0.5, TOP + 0.5, xb - xa - 1, h - TOP - BOT - 1); g.setLineDash([]);
        g.fillStyle = '#8b90a0'; g.font = 'bold 30px system-ui, sans-serif'; g.textAlign = 'center';
        g.fillText('?', (xa + xb) / 2, (TOP + h - BOT) / 2); g.textAlign = 'left';
        return;
      }
      var col = on ? (view.phase === 'sing' ? '#ff4d8d' : '#a58bff') : 'rgba(124,92,255,0.5)';
      if (n.m2 != null) {  // glide
        g.strokeStyle = col; g.lineWidth = hh; g.lineCap = 'round';
        g.beginPath(); g.moveTo(xa + hh / 2, Y(n.m)); g.lineTo(xb - hh / 2, Y(n.m2)); g.stroke();
        return;
      }
      g.fillStyle = col; rrect(xa, Y(n.m) - hh / 2, xb - xa, hh, Math.min(6, hh / 2)); g.fill();
      if (rowH >= 9 && xb - xa > 30) {
        g.fillStyle = '#fff'; g.font = '600 ' + Math.round(clamp(rowH * 0.75, 10, 13)) + 'px system-ui, sans-serif';
        g.fillText(nameRu(n.m), xa + 6, Y(n.m));
      }
    });
    var tr = view.trace;
    if (tr && tr.length > 1) {
      g.lineWidth = 3; g.lineCap = 'round';
      for (var i = 1; i < tr.length; i++) {
        var a = tr[i - 1], b = tr[i];
        if (a.m == null || b.m == null || b.t - a.t > 0.12 || Math.abs(b.m - a.m) > 1.5) continue;
        g.strokeStyle = colorFor(b, view.tol);
        g.beginPath(); g.moveTo(X(a.t), Y(a.m)); g.lineTo(X(b.t), Y(b.m)); g.stroke();
      }
    }
    if (active && rel >= -0.25 && rel <= ph.dur + 0.25) {
      g.fillStyle = view.phase === 'sing' ? 'rgba(255,77,141,0.9)' : 'rgba(200,200,220,0.5)';
      g.fillRect(X(rel) - 1, TOP, 2, h - TOP - BOT);
    }
  }
  function drawFree(t, w, h, Y) {
    var x0 = GUT + 8, x1 = w - 12;
    var X = function (s) { return x1 - (t - s) / 8 * (x1 - x0); };
    g.lineWidth = 3; g.lineCap = 'round'; g.strokeStyle = '#ff4d8d';
    for (var i = 1; i < hist.length; i++) {
      var a = hist[i - 1], b = hist[i];
      if (a.m == null || b.m == null || b.t - a.t > 0.12 || Math.abs(b.m - a.m) > 1.5) continue;
      g.beginPath(); g.moveTo(X(a.t), Y(a.m)); g.lineTo(X(b.t), Y(b.m)); g.stroke();
    }
  }
  function drawBreath(t, w, h) {
    var b = view.b, cx = w / 2, cy = h / 2 + 8, R = Math.max(30, Math.min(h / 2 - 36, 120)), r0 = R * 0.35;
    var el = t - b.t0, p = clamp(el / b.dur, 0, 1), r;
    if (b.stage === 'in') r = r0 + (R - r0) * (0.5 - Math.cos(p * Math.PI) / 2);
    else if (b.stage === 'out') r = R - (R - r0) * p;
    else r = r0;
    g.beginPath(); g.arc(cx, cy, R, 0, 2 * Math.PI); g.strokeStyle = 'rgba(255,255,255,0.08)'; g.lineWidth = 2; g.stroke();
    g.beginPath(); g.arc(cx, cy, r, 0, 2 * Math.PI);
    g.fillStyle = b.stage === 'out' && b.on ? 'rgba(60,207,122,0.35)' : 'rgba(124,92,255,0.35)'; g.fill();
    var big, small;
    if (b.stage === 'in') { big = String(Math.max(1, Math.ceil(b.dur - el))); small = _('Вдох носом, «в живот»'); }
    else if (b.stage === 'out') {
      big = mic.on ? _('{s} с', { s: (b.secs || 0).toFixed(1) }) : String(Math.max(0, Math.ceil(b.dur - el)));
      small = _('Выдох на «ссс» — ровно и как можно дольше');
    } else { big = '…'; small = _('Отдых'); }
    g.textAlign = 'center'; g.fillStyle = '#e8eaf0';
    g.font = '700 40px system-ui, sans-serif'; g.fillText(big, cx, cy);
    g.font = '600 15px system-ui, sans-serif'; g.fillText(small, cx, 16);
    if (b.best) { g.fillStyle = '#8b90a0'; g.font = '13px system-ui, sans-serif'; g.fillText(_('лучший: {s} с', { s: b.best.toFixed(1) }), cx, h - 14); }
    g.textAlign = 'left';
  }
  function drawCount(t, w, h) {
    g.textAlign = 'center';
    g.fillStyle = '#c9ccd6'; g.font = '600 18px system-ui, sans-serif'; g.fillText(view.label, w / 2, h / 2 - 50);
    g.fillStyle = '#ff4d8d'; g.font = '700 64px system-ui, sans-serif';
    g.fillText(String(Math.max(1, Math.ceil(view.until - t))), w / 2, h / 2 + 12);
    g.textAlign = 'left';
  }

  // ---------- tuner + level ----------
  function put(el, html) { if (el._h !== html) { el._h = html; el.innerHTML = html; } }
  function tuner(t) {
    var m = cur.midi, note = $('tnNote'), needle = $('tnNeedle');
    var tg = view.phase === 'sing' && view.phrase ? targetAt(view.phrase, t - view.t0 - LAG) : null;
    if (tg && tg.n.hidden) tg = null;
    put($('tnTarget'), tg ? _('цель: <b>{note}</b> {en}', { note: nameRu(tg.m), en: nameEn(tg.m) }) : '&nbsp;');
    if (m == null) {
      put(note, '—'); note.className = 'tn-note'; needle.hidden = true; put($('tnSub'), '&nbsp;');
      return;
    }
    var ref = tg ? tg.m : Math.round(m), c = (m - ref) * 100, a = Math.abs(c);
    var tol = tg ? (view.tol || cfg.tol) : 15;
    var cls = a <= tol ? 'ok' : a <= 2 * tol ? 'near' : 'off';
    put(note, TWO ? nameRu(m) + '<small>' + nameEn(m) + '</small>' : nameEn(m));
    note.className = 'tn-note ' + cls;
    needle.hidden = false; needle.className = cls;
    needle.style.left = (50 + clamp(c, -50, 50)) + '%';
    var kw = { dev: fmtDev(c), cents: (c >= 0 ? '+' : '−') + Math.round(a) + '¢' };
    var off = a >= 70 ? (tg ? (c > 0 ? _('выше на {dev} от цели', kw) : _('ниже на {dev} от цели', kw))
                            : (c > 0 ? _('выше на {dev} от ноты', kw) : _('ниже на {dev} от ноты', kw)))
      : tg ? _('{cents} от цели', kw) : _('{cents} от ноты', kw);
    put($('tnSub'), off + ' · ' + _('{hz} Гц', { hz: Math.round(m2f(m)) }));
  }
  function zone() {
    var z = $('tnZone'), tol = Math.min(50, cfg.tol);
    z.style.left = (50 - tol) + '%'; z.style.width = (2 * tol) + '%';
  }
  function meter() {
    var db = cur.rms > 0 ? 20 * Math.log(cur.rms) / Math.LN10 : -100;
    $('micLevel').style.width = (clamp((db + 60) / 55, 0, 1) * 100) + '%';
  }

  function feed(t, m, rms) {  // one moment of the voice (now, or a phone's moment a little ago)
    if (mic.on) {
      hist.push({ t: t, m: m });
      while (hist.length && hist[0].t < t - 8.5) hist.shift();
    }
    if (collector) collector(t, m, rms);
  }
  function loop() {
    requestAnimationFrame(loop);
    var t = now(), ph = mic.src === 'phone' && mic.on;
    if (ph) phoneFeed(t);
    else { if (ctx) sense(); feed(t, cur.midi, cur.rms); }
    meter(); tuner(ph ? phone.fedT : t); draw(t);
  }

  // ---------- setup UI ----------
  function idleText() {
    if (running) return;
    $('wuHow').textContent = mic.on
      ? _('Пой что угодно — линия покажет ноту, справа тюнер. Когда готов, жми «Начать распевку».')
      : mic.src === 'phone' ? _('Ждём телефон: открой на нём Cat RaOke и нажми «Подключиться». Можно начать и без него.')
      : _('Включи микрофон — компьютера или телефона, — чтобы видеть свой голос и получать оценку. Можно начать и без него.');
  }
  function syncRange() {
    $('rLow').value = cfg.low || ''; $('rHigh').value = cfg.high || '';
    Array.prototype.forEach.call($('wuPresets').children, function (b, i) {
      b.classList.toggle('on', PRESETS[i].low === cfg.low && PRESETS[i].high === cfg.high);
    });
    if (view.phase === 'idle') setView({ phase: 'idle' });
  }
  function buildSetup() {
    ['rLow', 'rHigh'].forEach(function (id) {
      var sel = $(id), o = document.createElement('option');
      o.value = ''; o.textContent = '—'; sel.appendChild(o);
      for (var m = 36; m <= 84; m++) {
        o = document.createElement('option'); o.value = m; o.textContent = TWO ? nameEn(m) + ' · ' + nameRu(m) : nameEn(m); sel.appendChild(o);
      }
    });
    $('rLow').onchange = function () { cfg.low = +this.value || null; if (cfg.high && cfg.low && cfg.high < cfg.low + 7) cfg.high = cfg.low + 7; save(); syncRange(); };
    $('rHigh').onchange = function () { cfg.high = +this.value || null; if (cfg.high && cfg.low && cfg.low > cfg.high - 7) cfg.low = cfg.high - 7; save(); syncRange(); };
    PRESETS.forEach(function (p) {
      var b = document.createElement('button');
      b.type = 'button'; b.className = 'btn small'; b.textContent = p.label;
      b.title = nameEn(p.low) + ' — ' + nameEn(p.high);
      b.onclick = function () { cfg.low = p.low; cfg.high = p.high; save(); syncRange(); };
      $('wuPresets').appendChild(b);
    });
    syncRange();
    $('bHear').onclick = function () {
      if (!cfg.low || !cfg.high) return;
      audio(); var t = ctx.currentTime + 0.05;
      tone(cfg.low, t, 0.9); tone(cfg.high, t + 1.0, 0.9);
    };
    $('bMeasure').onclick = measureRange;
    $('bMeasureCancel').onclick = function () { if (measureCancel) measureCancel(); };
    $('bMic').onclick = function () { micStart(); };
    $('micDev').onchange = function () { cfg.dev = this.value; save(); micStart(); };
    $('bPhone').onclick = function () { phoneStart(); };

    $('cMode').value = cfg.mode; $('cMode').onchange = function () { cfg.mode = this.value; save(); progTime(); };
    $('cTol').value = String(cfg.tol); $('cTol').onchange = function () { cfg.tol = +this.value; save(); zone(); };
    $('cTempo').value = String(cfg.tempo); $('cTempo').onchange = function () { cfg.tempo = +this.value; save(); };
    $('cVol').value = cfg.vol;
    $('cVol').oninput = function () { cfg.vol = +this.value; save(); if (out) out.gain.value = cfg.vol / 100; };
    zone();

    var list = $('wuList');
    EX.forEach(function (e) {
      var l = document.createElement('label');
      l.innerHTML = '<input type="checkbox"> <span>' + e.title + '</span><span class="min">' +
                    _('{n} мин', { n: e.min.toLocaleString(window.I18N.lang) }) + '</span>';
      var cb = l.querySelector('input'); cb.checked = !!cfg.ex[e.key];
      cb.onchange = function () { cfg.ex[e.key] = cb.checked; save(); progTime(); };
      l.title = e.how;
      list.appendChild(l);
    });
    Array.prototype.forEach.call(document.querySelectorAll('[data-prog]'), function (b) {
      b.onclick = function () {
        var full = b.dataset.prog === 'full';
        EX.forEach(function (e, i) { cfg.ex[e.key] = full || e.short; list.children[i].querySelector('input').checked = cfg.ex[e.key]; });
        save(); progTime();
      };
    });
    progTime();
    $('bStart').onclick = startSession;

    $('bPause').onclick = function () { this.blur(); press(ctl.resume ? 'resume' : 'pause'); };
    $('bAgain').onclick = function () { this.blur(); press('again'); };
    $('bSkip').onclick = function () { this.blur(); press('skip'); };
    $('bStop').onclick = function () { this.blur(); press('stop'); };
    $('bNext').onclick = function () { this.blur(); press('next'); };
    document.addEventListener('keydown', function (e) {
      if (!running) return;
      var tag = (e.target.tagName || '').toLowerCase();
      if (tag === 'input' || tag === 'select' || tag === 'textarea') return;
      if (e.code === 'Space') { e.preventDefault(); press(ctl.resume ? 'resume' : 'pause'); }
      else if (e.code === 'KeyR') press('again');
      else if (e.key === 'ArrowRight') { e.preventDefault(); press('skip'); }
      else if (e.key === 'Enter') { e.preventDefault(); press('next'); }
      else if (e.key === 'Escape') press('stop');
    });

    if (!window.isSecureContext) {
      $('wuInsecure').hidden = false;
      $('wuLocal').href = 'http://localhost' + (location.port ? ':' + location.port : '') + location.pathname;
      $('wuLocal').textContent = $('wuLocal').href;
      if (cfg.src !== 'phone') {
        micStatus(_('Микрофон по этому адресу недоступен — см. подсказку вверху. Можно петь в телефон: «📱 Телефон как микрофон».'), true);
      }
    }
    if (cfg.src === 'phone') { phoneConnect(); phoneStatus(); }  // chosen last time: shows whether the phone is there
    srcButtons();
    setSinger(whoNow(), true);  // the table, the last-warm-up line and the name on screen for whoever sings
    idleText();
  }
  function progTime() {
    var sum = 0;
    EX.forEach(function (e) { if (cfg.ex[e.key]) sum += e.min; });
    $('progTime').textContent = sum ? '≈ ' + _('{n} мин', { n: Math.round(sum) }) + (cfg.mode === 'together' ? ' ' + _('(вместе с эталоном — быстрее)') : '') : '';
  }

  buildSetup();
  setView({ phase: 'idle' });
  requestAnimationFrame(loop);
})();
