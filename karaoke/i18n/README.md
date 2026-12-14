# Interface languages

Cat RaOke is written with Russian interface text; every other language is a **pack** that maps that text to its own.

## Adding a language

1. Copy `locales/en` to `locales/<code>` (`de`, `es`, `fr`, … — the ISO 639-1 code a browser sends in Accept-Language).
2. In `meta.json` set `name` (in the language itself: "Deutsch"), `plural` (`en` for two forms like German/Spanish/Italian,
   `fr`, `ru`/`pl` for three, `none` for one — see `PLURAL_RULES` in `__init__.py`), `date` (strftime, e.g. `%d.%m.%Y`)
   and `thousands` (the separator in 7,450: `,`, `.` or a space).
3. Translate the **values** of the other `*.json` files; the keys are the Russian originals — keep them as they are.
   - `{n}`, `{name}`… are filled in by the program: keep the placeholders of the key in the translation (one your
     language does not need may be left out — English drops the solfège name in `от {note} ({en})` → `from {en}`;
     a placeholder the key does not have stays unfilled).
   - A key `песня|песни|песен` is a word with a number: give your language's forms separated by `|` (`Lied|Lieder`).
   - Text with HTML (`<b>`, `<a href=…>`) keeps the tags.
   - An empty value (`""`) shows the Russian original.
4. `python -m karaoke.i18n` lists keys your pack lacks and placeholders that differ. The server picks up pack edits
   within 2 seconds — reload the page.

The phone app (`android/`) has its own Android string resources: `res/values/strings.xml` (English) and
`res/values-<code>/strings.xml`.

## Which language a page is in

The device's choice (the **Aa** button → Language; a cookie), else the server's default (Settings → Interface
language), else the browser's language (Accept-Language). A browser that asks only for languages without a pack gets
English. Text the server makes outside a page (job errors, the tray app) is in the server default, or with "auto" in
the language of the server computer's Windows.

## In the code

| where | text | text with values | plural |
|---|---|---|---|
| Python | `_("Готово")` | `_("Найдено: {n}", n=5)` | `plural(n, "песня", "песни", "песен")` |
| Jinja | `{{ _("Готово") }}` | `{{ _("Найдено: {n}", n=5) }}` | `{{ n|plural("песня", "песни", "песен") }}` |
| Jinja, with HTML | `{{ _h("Нажмите <b>Пересчёт</b>") }}` | `{{ _h("Песня <b>{t}</b>", t=title) }}` (values escaped) | |
| JS | `_('Готово')` | `_('Найдено: {n}', {n: 5})` | `plural(n, 'песня', 'песни', 'песен')` |

- `from karaoke.i18n import _, _h, N_, plural`. In JS the functions are globals: every page loads `/i18n/<code>.js`
  in `<head>` before its scripts.
- The key must be **one string literal**: not `_("a" + b)`, not an f-string, not `~` in Jinja — values go in `{name}`.
- Text in a module-level constant (a dict of labels) is marked `N_("…")` and translated with `_(label)` where it is
  shown: `_()` at import time would run before any request knows its language.
- A whole sentence is one key — do not translate halves glued around a value: word order differs between languages.
- Russian text that is data, not interface (a regex, a list of words to strip), is marked `# i18n-ok`
  (`{# i18n-ok #}` in a template) on its line.
- `python -m karaoke.i18n FILE…` checks the files you changed: Russian text left unwrapped, keys the packs lack.
