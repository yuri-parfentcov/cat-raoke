/* Look of the pages on this device: theme (dark / light / as the system) and text size; on the player also the lyrics'
   size. Kept in localStorage, so a TV, a laptop and a phone each have their own. Loaded synchronously in <head>: the
   look is applied before the page paints, no flash. 1rem = the text size (style.css sizes text in rem).
   <html data-stage> (the player) stays dark: video, backgrounds and lyrics are made for a dark screen.
   Controls: an element with [data-look] gets the panel ("stage" — the player's set: text and lyrics sizes);
   a .look-btn next to a .look-pop opens it as a popover. The panel also switches the interface language of this device
   (a cookie: the pages are made in that language on the server; /lang/<code>, karaoke/i18n). */
(function () {
  var KEY = 'karaoke.look';
  var THEMES = [['dark', _('🌙 Тёмная')], ['light', _('☀️ Светлая')], ['auto', _('🖥 Как в системе')]];
  var SIZES = [['s', _('Мелкий'), 13], ['m', _('Обычный'), 15], ['l', _('Крупный'), 17], ['xl', _('Очень крупный'), 20],
               ['tv', _('Для телевизора'), 24]];
  var LYRICS = [['s', _('Меньше'), 0.8], ['m', _('Обычный'), 1], ['l', _('Крупнее'), 1.25], ['xl', _('Огромный'), 1.5]];
  var root = document.documentElement;
  var mq = window.matchMedia ? window.matchMedia('(prefers-color-scheme: light)') : null;

  function load() {
    try { var v = JSON.parse(localStorage.getItem(KEY)); return v && typeof v === 'object' ? v : {}; }
    catch (e) { return {}; }
  }
  var look = load();

  function pick(list, id) {
    for (var i = 0; i < list.length; i++) if (list[i][0] === id) return list[i];
    return list[1] || list[0];
  }
  function theme() {
    for (var i = 0; i < THEMES.length; i++) if (THEMES[i][0] === look.theme) return look.theme;
    return 'dark';
  }

  function apply() {
    var t = theme(), stage = root.hasAttribute('data-stage');
    var light = !stage && (t === 'light' || (t === 'auto' && mq && mq.matches));
    if (light) root.setAttribute('data-theme', 'light'); else root.removeAttribute('data-theme');
    root.style.fontSize = pick(SIZES, look.size)[2] + 'px';
    root.style.setProperty('--lyr', String(pick(LYRICS, look.lyrics)[2]));
  }
  apply();

  function set(k, v) {
    look[k] = v;
    try { localStorage.setItem(KEY, JSON.stringify(look)); } catch (e) {}
    apply(); sync();
  }

  function group(title, k, list, cur) {
    var h = '<div class="look-row"><div class="look-lab">' + title + '</div><div class="look-opts">';
    for (var i = 0; i < list.length; i++) {
      var o = list[i], style = k === 'size' ? ' style="font-size:' + o[2] + 'px"' : '';
      h += '<button type="button" class="btn small toggle' + (o[0] === cur ? ' on' : '') + '" data-k="' + k +
           '" data-v="' + o[0] + '"' + style + '>' + o[1] + '</button>';
    }
    return h + '</div></div>';
  }
  // the language of this browser: links, the page is made again on the server; "Language" also in English —
  // findable in any language. Lit: the language chosen here (the "lang" cookie), or «Авто» when none is.
  function languages() {
    var I = window.I18N || {}, langs = I.langs || [];
    if (langs.length < 2) return '';
    var m = document.cookie.match(/(?:^|;\s*)lang=([^;]+)/), chosen = m ? decodeURIComponent(m[1]) : '';
    var next = encodeURIComponent(location.pathname + location.search), title = _('Язык');
    var h = '<div class="look-row"><div class="look-lab">' + title + (title !== 'Language' ? ' · Language' : '') +
            '</div><div class="look-opts">', known = false;
    for (var i = 0; i < langs.length; i++) {
      if (langs[i][0] === chosen) known = true;
      h += '<a class="btn small toggle' + (langs[i][0] === chosen ? ' on' : '') + '" href="/lang/' + langs[i][0] +
           '?next=' + next + '">' + langs[i][1] + '</a>';
    }
    return h + '<a class="btn small toggle' + (known ? '' : ' on') + '" href="/lang/auto?next=' + next + '">' +
           _('Авто') + '</a></div><div class="look-hint">' +
           _('Только в этом браузере. «Авто» — язык по умолчанию из «Настройки → Язык интерфейса по умолчанию».') +
           '</div></div>';
  }
  function render(el) {
    var stage = el.getAttribute('data-look') === 'stage', h = '';
    if (!stage) h += group(_('Тема'), 'theme', THEMES, theme());
    h += group(_('Размер текста'), 'size', SIZES, pick(SIZES, look.size)[0]);
    h += group(stage ? _('Текст песни') : _('Текст песни в плеере'), 'lyrics', LYRICS, pick(LYRICS, look.lyrics)[0]);
    if (!stage) h += languages();
    if (!stage) h += '<div class="look-note">' +
                     _('Запоминается на этом устройстве: на телевизоре и телефоне можно по-разному. Плеер всегда тёмный.') +
                     '</div>';
    el.innerHTML = h;
  }
  function sync() {
    var els = document.querySelectorAll('[data-look]');
    for (var i = 0; i < els.length; i++) render(els[i]);
  }

  document.addEventListener('click', function (e) {
    var b = e.target.closest && e.target.closest('[data-look] [data-k]');
    if (b) { set(b.getAttribute('data-k'), b.getAttribute('data-v')); return; }
    var btn = e.target.closest && e.target.closest('.look-btn');
    var pops = document.querySelectorAll('.look-pop');
    for (var i = 0; i < pops.length; i++) {
      var p = pops[i], mine = btn && btn.parentNode === p.parentNode;
      if (mine) { p.hidden = !p.hidden; btn.setAttribute('aria-expanded', String(!p.hidden)); }
      else if (!p.contains(e.target)) p.hidden = true;
    }
  });
  document.addEventListener('keydown', function (e) {
    if (e.key !== 'Escape') return;
    var pops = document.querySelectorAll('.look-pop');
    for (var i = 0; i < pops.length; i++) pops[i].hidden = true;
  });
  if (mq) {
    var follow = function () { if (theme() === 'auto') apply(); };
    if (mq.addEventListener) mq.addEventListener('change', follow); else if (mq.addListener) mq.addListener(follow);
  }
  window.addEventListener('storage', function (e) { if (e.key === KEY) { look = load(); apply(); sync(); } });
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', sync); else sync();

  window.karaokeLook = { get: function () { return JSON.parse(JSON.stringify(look)); }, set: set };
})();
