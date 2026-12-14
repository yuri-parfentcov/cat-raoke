/* The song's text editor (templates/song_edit.html): the tabs, the words form's «unsaved» mark, and the sync tab —
   the song plays, Enter puts the selected line's start at the playing moment, lines can be dragged / stretched on
   the vocal track's waveform; «Сохранить» sends the lines' times (web/editor.py → lyrics_edit.retime). Times are
   ms of the recording, as the player shows the lines (the song's timing correction included). */
(function () {
  'use strict';
  var tabsEl = document.getElementById('edTabs');
  if (!tabsEl) return;
  var panes = document.querySelectorAll('.ed-pane');
  var undoForm = document.getElementById('edUndo');
  var words = document.getElementById('wordsForm');
  var submitting = false, sync = null;

  function show(tab) {
    tabsEl.querySelectorAll('a[data-tab]').forEach(function (a) { a.classList.toggle('on', a.dataset.tab === tab); });
    panes.forEach(function (p) { p.hidden = p.dataset.pane !== tab; });
    if (undoForm) undoForm.elements.tab.value = tab;
    var u = new URL(location.href);
    ['saved', 'kept', 'changed', 'removed', 'undone', 'err'].forEach(function (k) { u.searchParams.delete(k); });
    u.searchParams.set('tab', tab);
    history.replaceState(null, '', u);
    if (tab === 'sync' && !sync) sync = Sync(document.getElementById('sync'));
  }
  tabsEl.addEventListener('click', function (e) {
    var a = e.target.closest('a[data-tab]');
    if (!a || e.ctrlKey || e.metaKey || e.shiftKey) return;
    e.preventDefault();
    show(a.dataset.tab);
  });
  document.querySelectorAll('form').forEach(function (f) { f.addEventListener('submit', function () { submitting = true; }); });

  var dirtyMark = document.getElementById('wordsDirty');
  function wordsDirty() { return !!words && words.elements.text.value !== words.elements.text.defaultValue; }
  if (words) {
    words.elements.text.addEventListener('input', function () { dirtyMark.hidden = !wordsDirty(); });
    words.addEventListener('reset', function () { setTimeout(function () { dirtyMark.hidden = !wordsDirty(); }, 0); });
  }
  window.addEventListener('beforeunload', function (e) {
    if (!submitting && (wordsDirty() || (sync && sync.dirty()))) { e.preventDefault(); e.returnValue = ''; }
  });

  function fmt(ms) {
    ms = Math.max(0, Math.round(ms / 100));
    var s = Math.floor(ms / 10), m = Math.floor(s / 60);
    return m + ':' + ('0' + (s % 60)).slice(-2) + '.' + (ms % 10);
  }

  function Sync(root) {
    var id = root.dataset.song;
    var audio = document.getElementById('syAudio'), canvas = document.getElementById('syCanvas');
    var wave = document.getElementById('syWave'), waveMsg = document.getElementById('syWaveMsg');
    var list = document.getElementById('syLines'), statusEl = document.getElementById('syStatus');
    var playBtn = document.getElementById('syPlay'), saveBtn = document.getElementById('sySave');
    var undoBtn = document.getElementById('syUndo'), timeEl = document.getElementById('syTime');
    var scroll = document.getElementById('syScroll'), allBox = document.getElementById('syAll');
    var lines = [], saved = '[]', v = '', sel = 0, hist = [], peaks = null, duration = 0, saving = false;
    var view = 0, msPerPx = 10, stopAt = null, drag = null, raf = 0, nowLine = -1;

    function spans() { return JSON.stringify(lines.map(function (l) { return [l.start, l.end]; })); }
    function dirty() { return spans() !== saved; }
    function status(text, warn) { statusEl.textContent = text || ''; statusEl.classList.toggle('warn', !!warn); }
    function now() { return Math.round(audio.currentTime * 1000); }
    function viewMs() { return canvas.clientWidth * msPerPx; }
    function total() {
      return Math.max(duration, lines.length ? lines[lines.length - 1].end + 3000 : 0, peaks ? peaks.length * 10 : 0);
    }
    function clampView() { view = Math.max(0, Math.min(view, total() - viewMs())); }
    function syncScroll() {
      clampView();
      var m = total() - viewMs();
      scroll.value = m > 0 ? Math.round(1000 * view / m) : 0;
    }

    // --- lines ---------------------------------------------------------------------------------------------------
    function load() {
      return fetch('/songs/' + id + '/edit/lines.json').then(function (r) {
        if (!r.ok) throw new Error(r.status);
        return r.json();
      }).then(function (d) {
        v = d.v;
        lines = d.lines.map(function (l) { return {start: l.start, end: l.end, text: l.text, words: l.words, o: [l.start, l.end]}; });
        saved = spans();
        renderList();
        select(Math.min(sel, lines.length - 1), false);
        saveBtn.disabled = true;
      });
    }
    function renderList() {
      list.innerHTML = '';
      lines.forEach(function (l, k) {
        var li = document.createElement('li');
        ['n', 't', 't', 'x'].forEach(function (c) { var s = document.createElement('span'); s.className = c; li.appendChild(s); });
        li.children[0].textContent = k + 1;
        li.children[3].textContent = l.text;
        li.addEventListener('click', function () { select(k, true); });
        list.appendChild(li);
      });
      updateList();
    }
    function updateList() {
      lines.forEach(function (l, k) {
        var li = list.children[k];
        li.children[1].textContent = fmt(l.start);
        li.children[2].textContent = fmt(l.end);
        li.classList.toggle('moved', l.start !== l.o[0] || l.end !== l.o[1]);
      });
    }
    function scrollList(li) {
      if (li.offsetTop < list.scrollTop) list.scrollTop = li.offsetTop;
      else if (li.offsetTop + li.offsetHeight > list.scrollTop + list.clientHeight) list.scrollTop = li.offsetTop + li.offsetHeight - list.clientHeight;
    }
    function mark(k) {
      sel = Math.max(0, Math.min(lines.length - 1, k));
      var old = list.querySelector('li.sel');
      if (old) old.classList.remove('sel');
      var li = list.children[sel];
      if (li) { li.classList.add('sel'); scrollList(li); }
      markRest();
    }
    // «⇉ И все строки после неё» (or Shift held): a move of the selected line takes every line after it along
    function withRest(e) { return allBox.checked || !!(e && e.shiftKey); }
    function markRest() {
      for (var k = 0; k < list.children.length; k++) list.children[k].classList.toggle('rest', allBox.checked && k > sel);
    }
    function select(k, seek) {
      if (!lines.length) return;
      mark(k);
      var l = lines[sel];
      if (seek) setTime(l.start - 500);
      if (audio.paused && (l.start < view || l.end > view + viewMs())) { view = l.start - viewMs() * 0.15; syncScroll(); }
      draw();
    }
    function remember(state) {
      hist.push(state || spans());
      if (hist.length > 300) hist.shift();
      undoBtn.disabled = false;
    }
    function undo() {
      if (!hist.length) return;
      JSON.parse(hist.pop()).forEach(function (x, k) { lines[k].start = x[0]; lines[k].end = x[1]; });
      undoBtn.disabled = !hist.length;
      changed();
    }
    function changed() {
      saveBtn.disabled = !dirty() || saving;
      updateList();
      draw();
      status(dirty() ? _('Есть несохранённые изменения — «Сохранить» или Ctrl+S.') : '');
    }
    function shift(k, d, all) {  // line k (with `all`: and every line after it) d ms later
      if (lines[k].start + d < 0) d = -lines[k].start;
      for (var j = k; j < (all ? lines.length : k + 1); j++) {
        lines[j].start = Math.max(0, lines[j].start + d);
        lines[j].end = Math.max(lines[j].start + 100, lines[j].end + d);
      }
    }
    function tap(all) {  // the selected line starts now; the line before it ends by then at the latest
      var l = lines[sel], t = now();
      if (!l) return;
      remember();
      shift(sel, t - l.start, all);
      var p = lines[sel - 1];
      if (p && p.end > t && p.start < t - 100) p.end = t;
      mark(sel + 1);
      changed();
    }
    function nudge(d, all) {
      if (!lines[sel]) return;
      remember();
      shift(sel, d, all);
      changed();
    }
    function save() {
      if (saving || !dirty()) return;
      saving = true;
      saveBtn.disabled = true;
      status(_('⏳ сохраняю…'));
      fetch('/songs/' + id + '/edit/sync', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({v: v, lines: lines.map(function (l) { return {start: l.start, end: l.end}; })})
      }).then(function (r) {
        return r.json().then(function (d) { if (!r.ok) throw new Error(d.error || r.status); return d; });
      }).then(function (d) {
        var wv = words && words.elements.v;
        if (wv) wv.value = d.v;
        showUndo(d.undo);
        saving = false;
        return load();
      }).then(function () {
        status(_('Сохранено.'));
      }).catch(function (e) {
        saving = false;
        saveBtn.disabled = !dirty();
        status(String(e && e.message || e), true);
      });
    }
    function showUndo(u) {
      if (!undoForm || !u) return;
      var b = undoForm.querySelector('button'), when = undoForm.querySelector('.muted');
      b.textContent = u.label;
      b.title = u.title;
      when.textContent = u.ago;
      when.title = u.when;
      undoForm.hidden = false;
    }

    // --- playing -------------------------------------------------------------------------------------------------
    function setTime(ms) { audio.currentTime = Math.max(0, ms) / 1000; draw(); }
    function toggle() {
      if (audio.paused) { stopAt = null; audio.play().catch(function (e) { status(String(e), true); }); }
      else audio.pause();
    }
    function playLine() {
      var l = lines[sel];
      if (!l) return;
      setTime(l.start - 600);
      stopAt = l.end + 300;
      audio.play().catch(function (e) { status(String(e), true); });
    }
    function tick() {
      raf = 0;
      var t = now();
      if (stopAt !== null && t >= stopAt) { stopAt = null; audio.pause(); }
      if (!drag && !audio.paused) {
        var w = viewMs();
        if (t > view + w * 0.85 || t < view) { view = t - w * 0.15; syncScroll(); }
      }
      draw();
      if (!audio.paused) raf = requestAnimationFrame(tick);
    }
    audio.addEventListener('play', function () { playBtn.textContent = _('⏸ Пауза'); if (!raf) raf = requestAnimationFrame(tick); });
    audio.addEventListener('pause', function () { playBtn.textContent = _('▶ Играть'); draw(); });
    audio.addEventListener('timeupdate', function () { if (audio.paused) draw(); });
    audio.addEventListener('loadedmetadata', function () { duration = Math.round(audio.duration * 1000) || 0; syncScroll(); draw(); });

    // --- the waveform --------------------------------------------------------------------------------------------
    function loadWave() {
      var AC = window.OfflineAudioContext || window.webkitOfflineAudioContext;
      var fail = function () { waveMsg.textContent = _('Дорожку голоса показать не удалось — строки можно двигать и по слуху.'); };
      if (!AC) return fail();
      fetch('/media/' + id + '/vocals').then(function (r) {
        if (!r.ok) throw new Error(r.status);
        return r.arrayBuffer();
      }).then(function (buf) {
        return new AC(1, 1, 8000).decodeAudioData(buf);
      }).then(function (ab) {
        var step = ab.sampleRate / 100, n = Math.floor(ab.length / step), out = new Float32Array(n), chans = [];
        for (var c = 0; c < ab.numberOfChannels; c++) chans.push(ab.getChannelData(c));
        for (var i = 0; i < n; i++) {
          var m = 0, a = Math.floor(i * step), b = Math.floor((i + 1) * step);
          for (var q = 0; q < chans.length; q++) {
            for (var j = a; j < b; j++) { var x = chans[q][j]; if (x < 0) x = -x; if (x > m) m = x; }
          }
          out[i] = m;
        }
        var sorted = Float32Array.from(out).sort(), ref = sorted[Math.floor(n * 0.99)] || 1;
        for (i = 0; i < n; i++) out[i] = Math.min(1, out[i] / ref);
        peaks = out;
        waveMsg.hidden = true;
        syncScroll();
        draw();
      }).catch(fail);
    }

    var RULER = 16, BAND = 30;
    function draw() {
      var d = window.devicePixelRatio || 1, W = canvas.clientWidth, H = canvas.clientHeight;
      if (!W || !H) return;
      if (canvas.width !== Math.round(W * d) || canvas.height !== Math.round(H * d)) {
        canvas.width = Math.round(W * d);
        canvas.height = Math.round(H * d);
      }
      var g = canvas.getContext('2d'), cs = getComputedStyle(document.documentElement);
      var col = function (n) { return cs.getPropertyValue(n).trim(); };
      var fg = col('--fg'), muted = col('--muted'), acc = col('--accent'), acc2 = col('--accent2');
      g.setTransform(d, 0, 0, d, 0, 0);
      g.clearRect(0, 0, W, H);
      var X = function (ms) { return (ms - view) / msPerPx; };
      var top = RULER, bottom = H - BAND - 6, mid = (top + bottom) / 2, half = (bottom - top) / 2;

      // ruler: a label every 1/2/5/10/… s, at least 60 px apart
      var steps = [1, 2, 5, 10, 20, 30, 60], st = 60;
      for (var s = 0; s < steps.length; s++) if (steps[s] * 1000 / msPerPx >= 60) { st = steps[s]; break; }
      g.fillStyle = muted; g.strokeStyle = muted; g.font = '11px system-ui, sans-serif'; g.globalAlpha = 0.7;
      for (var t = Math.floor(view / 1000 / st) * st; t * 1000 <= view + viewMs(); t += st) {
        var tx = X(t * 1000);
        g.fillRect(tx, 0, 1, 5);
        g.fillText(fmt(t * 1000).replace(/\.0$/, ''), tx + 3, 11);
      }
      g.globalAlpha = 1;

      // the vocal track
      if (peaks) {
        g.fillStyle = fg; g.globalAlpha = 0.45;
        for (var px = 0; px < W; px++) {
          var a = Math.floor((view + px * msPerPx) / 10), b = Math.max(a + 1, Math.floor((view + (px + 1) * msPerPx) / 10)), m = 0;
          for (var i = a; i < b && i < peaks.length; i++) if (i >= 0 && peaks[i] > m) m = peaks[i];
          if (m > 0.01) { var h = Math.sqrt(m) * half; g.fillRect(px, mid - h, 1, h * 2); }
        }
        g.globalAlpha = 1;
      }

      // lines: a shade over the track and a block with the text below it
      g.font = '12px system-ui, sans-serif';
      for (var k = 0; k < lines.length; k++) {
        var l = lines[k], x0 = X(l.start), x1 = X(l.end);
        if (x1 < 0 || x0 > W) continue;
        var on = k === sel, c = on || (allBox.checked && k > sel) ? acc : acc2;
        g.fillStyle = c; g.globalAlpha = on ? 0.16 : 0.08;
        g.fillRect(x0, top, x1 - x0, bottom - top);
        g.globalAlpha = on ? 0.9 : 0.55;
        g.fillRect(x0, H - BAND - 2, Math.max(2, x1 - x0), BAND);
        g.globalAlpha = 1;
        g.fillStyle = '#fff';
        var os = l.o[0], oe = l.o[1], sc = oe > os ? (l.end - l.start) / (oe - os) : 1;
        for (var w = 1; w < l.words.length; w++) g.fillRect(X(l.start + (l.words[w].start - os) * sc), H - BAND - 2, 1, 6);
        g.save();
        g.beginPath(); g.rect(x0 + 3, H - BAND - 2, Math.max(0, x1 - x0 - 6), BAND); g.clip();
        g.fillText((k + 1) + '  ' + l.text, x0 + 5, H - BAND / 2 + 2);
        g.restore();
        if (on) { g.fillStyle = acc; g.fillRect(x0 - 1, top, 3, H - top); g.fillRect(x1 - 2, top, 3, H - top); }
      }

      // the playing moment
      var pt = now(), pxn = X(pt);
      g.fillStyle = fg; g.fillRect(pxn, 0, 2, H);
      timeEl.textContent = fmt(pt);
      var nl = -1;
      for (k = 0; k < lines.length; k++) if (lines[k].start <= pt) nl = k;
      if (nl >= 0 && pt > lines[nl].end + 1500) nl = -1;
      if (nl !== nowLine) {
        if (list.children[nowLine]) list.children[nowLine].classList.remove('now');
        if (list.children[nl]) list.children[nl].classList.add('now');
        nowLine = nl;
      }
    }

    // --- mouse: drag a line / its edge (withRest: and all lines after it), drag the empty track to scroll -------
    function hit(px) {
      var t = view + px * msPerPx, edge = 6 * msPerPx, best = null;
      for (var k = 0; k < lines.length; k++) {
        var l = lines[k];
        if (t < l.start - edge || t > l.end + edge) continue;
        var mode = Math.abs(t - l.start) <= edge ? 'start' : Math.abs(t - l.end) <= edge ? 'end' : (t >= l.start && t <= l.end ? 'move' : null);
        if (mode && (!best || k === sel)) best = {k: k, mode: mode};
      }
      return best;
    }
    function localX(e) { return e.clientX - canvas.getBoundingClientRect().left; }
    canvas.addEventListener('pointerdown', function (e) {
      if (e.button !== 0) return;
      var h = hit(localX(e));
      drag = {x0: e.clientX, view0: view, h: h, moved: false, before: spans(), all: withRest(e),
              orig: h ? lines.slice(h.k).map(function (l) { return [l.start, l.end]; }) : null};
      canvas.setPointerCapture(e.pointerId);
      if (h) { mark(h.k); draw(); }
    });
    canvas.addEventListener('pointermove', function (e) {
      if (!drag) {
        var h = hit(localX(e));
        canvas.style.cursor = !h ? 'pointer' : h.mode === 'move' ? 'grab' : 'ew-resize';
        return;
      }
      var dx = e.clientX - drag.x0;
      if (!drag.moved && Math.abs(dx) < 4) return;
      drag.moved = true;
      if (!drag.h) { view = drag.view0 - dx * msPerPx; syncScroll(); draw(); return; }
      var dms = Math.round(dx * msPerPx / 10) * 10, k = drag.h.k, l = lines[k], o = drag.orig;
      if (drag.h.mode === 'move') {
        dms = Math.max(dms, -o[0][0]);
        for (var j = 0; j < (drag.all ? o.length : 1); j++) { lines[k + j].start = o[j][0] + dms; lines[k + j].end = o[j][1] + dms; }
      } else if (drag.h.mode === 'start') {
        l.start = Math.max(0, Math.min(o[0][0] + dms, l.end - 100));
      } else {
        l.end = Math.max(o[0][1] + dms, l.start + 100);
      }
      updateList();
      draw();
    });
    function endDrag(e) {
      if (!drag) return;
      var dr = drag;
      drag = null;
      if (dr.moved && dr.h) {
        if (spans() !== dr.before) remember(dr.before);
        changed();
      } else if (!dr.moved && e.type === 'pointerup') {
        setTime(view + localX(e) * msPerPx);
      }
    }
    canvas.addEventListener('pointerup', endDrag);
    canvas.addEventListener('pointercancel', endDrag);
    wave.addEventListener('wheel', function (e) {
      e.preventDefault();
      if (e.ctrlKey) {
        var px = localX(e), t = view + px * msPerPx;
        msPerPx = Math.max(1, Math.min(100, msPerPx * (e.deltaY > 0 ? 1.25 : 0.8)));
        view = t - px * msPerPx;
      } else {
        view += (Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY) * msPerPx;
      }
      syncScroll();
      draw();
    }, {passive: false});
    scroll.addEventListener('input', function () { view = scroll.value / 1000 * Math.max(0, total() - viewMs()); draw(); });
    window.addEventListener('resize', function () { syncScroll(); draw(); });

    // --- buttons and keys ----------------------------------------------------------------------------------------
    function button(el, fn) { el.addEventListener('click', function (e) { fn(e); el.blur(); }); }
    button(playBtn, toggle);
    button(document.getElementById('syTap'), function (e) { tap(withRest(e)); });
    allBox.addEventListener('change', function () { markRest(); draw(); allBox.blur(); });
    button(document.getElementById('syLine'), playLine);
    button(undoBtn, undo);
    button(saveBtn, save);
    var speed = document.getElementById('sySpeed');
    speed.addEventListener('change', function () { audio.playbackRate = parseFloat(speed.value) || 1; speed.blur(); });
    document.addEventListener('keydown', function (e) {
      if (root.hidden) return;
      var tag = (e.target.tagName || '').toLowerCase();
      if (tag === 'textarea' || tag === 'select' || (tag === 'input' && e.target.type !== 'range')) return;
      if ((e.ctrlKey || e.metaKey) && !e.altKey) {
        if (e.code === 'KeyZ') { e.preventDefault(); undo(); }
        else if (e.code === 'KeyS') { e.preventDefault(); save(); }
        return;
      }
      if (e.altKey) return;
      switch (e.code) {
        case 'Space': toggle(); break;
        case 'Enter': case 'NumpadEnter': tap(withRest(e)); break;
        case 'ArrowLeft': nudge(-100, withRest(e)); break;
        case 'ArrowRight': nudge(100, withRest(e)); break;
        case 'ArrowUp': select(sel - 1, false); break;
        case 'ArrowDown': select(sel + 1, false); break;
        case 'KeyR': playLine(); break;
        default: return;
      }
      e.preventDefault();
    });

    load().catch(function () { status(_('Не удалось загрузить строки песни.'), true); });
    loadWave();
    return {dirty: dirty};
  }

  var first = document.querySelector('.ed-pane:not([hidden])');
  if (first && first.dataset.pane === 'sync') sync = Sync(document.getElementById('sync'));
})();
