/* Interface language in the browser: _(), plural(), N_() — the same calls as in Python and the templates
   (karaoke/i18n/__init__.py). window.I18N (the pack of the page's language) is put in front of this file by
   /i18n/<code>.js, which every page loads in <head> before its own scripts. */
(function () {
  var I = window.I18N || (window.I18N = {lang: 'ru', plural: 'ru', s: {}, langs: []});
  var RULES = {
    ru: function (n) { return n % 10 === 1 && n % 100 !== 11 ? 0 : (n % 10 >= 2 && n % 10 <= 4 && !(n % 100 >= 12 && n % 100 <= 14) ? 1 : 2); },
    pl: function (n) { return n === 1 ? 0 : (n % 10 >= 2 && n % 10 <= 4 && !(n % 100 >= 12 && n % 100 <= 14) ? 1 : 2); },
    en: function (n) { return n === 1 ? 0 : 1; },
    fr: function (n) { return n === 0 || n === 1 ? 0 : 1; },
    none: function () { return 0; }
  };
  function fmt(s, kw) {
    return kw ? s.replace(/\{(\w+)\}/g, function (m, k) { return k in kw ? kw[k] : m; }) : s;
  }
  // text in the page's language; {name} placeholders filled from kw: _('Найдено: {n}', {n: 5})
  window._ = function (text, kw) { return fmt(I.s[text] || text, kw); };
  // the form of a word for n, given in Russian: plural(n, 'песня', 'песни', 'песен')
  window.plural = function (n, one, few, many) {
    n = Math.abs(Math.round(Number(n) || 0));
    var tr = I.s[one + '|' + few + '|' + many];
    if (!tr) return [one, few, many][RULES.ru(n)];
    var forms = tr.split('|');
    return forms[Math.min((RULES[I.plural] || RULES.en)(n), forms.length - 1)];
  };
  // marks text translated later, where it is shown
  window.N_ = function (text) { return text; };
})();
