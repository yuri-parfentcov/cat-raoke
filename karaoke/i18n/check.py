"""The packs against the code: text wrapped in _()/plural() that a pack lacks, pack entries nothing uses, placeholders
that differ, and Russian text left in the interface code unwrapped.

    python -m karaoke.i18n             all interface files, all packs
    python -m karaoke.i18n FILE…       only these files: their unwrapped Russian text and their keys the packs lack

Russian text that is data, not interface (a regex, a word list, a URL alias) stays: mark its line with "i18n-ok" in a
comment ({# i18n-ok #} in a template).
"""
from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

from . import LOCALES, PLURAL_RULES, SOURCE

PKG = Path(__file__).resolve().parents[1]
CYR = re.compile(r"[А-Яа-яЁё]")
OK_MARK = "i18n-ok"
CALLS = {"_", "_h", "N_", "plural"}
CALL_RE = re.compile(r"(?<![\w.$])(_h|N_|_|plural)\s*\(")
PH = re.compile(r"\{(\w+)\}")


def ui_files() -> list[Path]:
    """Files whose text the interface shows: every Russian string in them must be wrapped."""
    web = PKG / "web"
    files = sorted((web / "templates").glob("*.html"))
    files += sorted(p for p in (web / "static").glob("*.js") if not p.name.endswith(".min.js"))
    files += sorted(web.glob("*.py")) + sorted((PKG / "control").glob("*.py")) + sorted((PKG / "live").glob("*.py"))
    files += [PKG / "songfiles.py", PKG / "lyrics_edit.py"]  # their errors are shown on the song / editor page
    files += [PKG / "examples.py"]  # its errors are shown in the empty library
    files += [PKG / "models.py"]    # Настройки → Модели
    return files


def key_files() -> list[Path]:
    """Files whose _() calls give the pack keys (the pipeline's messages shown on the jobs page too)."""
    return ui_files() + sorted((PKG / "pipeline").glob("*.py")) + [PKG / "config.py", PKG / "db.py"]


# --- templates and JS: a small scanner (string literals, calls, comments) --------------------------------------

def _unescape(s: str) -> str:
    return re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t"}.get(m.group(1), m.group(1)), s)


def _call(text: str, i: int) -> tuple[int, list[tuple[int, int, int]]]:
    """From the "(" at i: index of its ")" and the string literals inside as (start quote, end quote, depth)."""
    depth, lits, j = 0, [], i
    while j < len(text):
        c = text[j]
        if c in "\"'`":
            k = j + 1
            while k < len(text) and text[k] != c:
                k += 2 if text[k] == "\\" else 1
            lits.append((j, k, depth))
            j = k + 1
            continue
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth == 0:
                return j, lits
        j += 1
    return j, lits


def _blank(chars: list[str], a: int, b: int) -> None:
    for k in range(a, min(b, len(chars))):
        if chars[k] != "\n":
            chars[k] = " "


def _text_keys_and_masked(text: str) -> tuple[list[tuple[str, int]], str, list[tuple[int, str]]]:
    """Keys of the _()/plural() calls (with line numbers), the text with those calls' literals blanked, and calls whose
    key is not one literal (a concatenation: the key at run time differs from the one in the pack)."""
    keys, chars, bad = [], list(text), []
    for m in CALL_RE.finditer(text):
        name, open_i = m.group(1), m.end() - 1
        end, lits = _call(text, open_i)
        top = [(a, b) for a, b, d in lits if d == 1]
        line = text.count("\n", 0, m.start()) + 1
        if name == "plural":
            if len(top) >= 3:
                keys.append(("|".join(_unescape(text[a + 1:b]) for a, b in top[:3]), line))
        elif top and text[open_i + 1:top[0][0]].strip() == "":
            a, b = top[0]
            keys.append((_unescape(text[a + 1:b]), line))
            if text[b + 1:end].lstrip().startswith(("+", "~")):
                bad.append((line, f"{name}() of joined text: make it one literal, values as {{name}}"))
        for a, b, _d in lits:
            _blank(chars, a + 1, b)
    return keys, "".join(chars), bad


def _strip_js_comments(text: str) -> str:
    chars, i, n, q = list(text), 0, len(text), None
    while i < n:
        c = text[i]
        if q:
            if c == "\\":
                i += 2
                continue
            if c == q:
                q = None
        elif c in "\"'`":
            q = c
        elif text.startswith("//", i):
            j = text.find("\n", i)
            j = n if j < 0 else j
            _blank(chars, i, j)
            i = j
            continue
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            _blank(chars, i, j)
            i = j
            continue
        i += 1
    return "".join(chars)


def _strip_template_comments(text: str) -> str:
    chars = list(text)
    for rx in (r"\{#.*?#\}", r"<!--.*?-->", r"/\*.*?\*/", r"(?m)^\s*//[^\n]*"):
        for m in re.finditer(rx, text, re.S):
            _blank(chars, m.start(), m.end())
    return "".join(chars)


# --- Python: the syntax tree -----------------------------------------------------------------------------------

def _fname(f: ast.expr) -> str:
    return f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""


def _py(path: Path) -> tuple[list[tuple[str, int]], list[tuple[int, str]]]:
    src = path.read_text("utf-8")
    tree, lines = ast.parse(src), src.splitlines()
    keys, problems, allowed = [], [], set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and body \
                and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
            allowed.add(id(body[0].value))  # docstrings
        if isinstance(node, ast.Call) and _fname(node.func) in CALLS:
            name = _fname(node.func)
            args = node.args[1:4] if name == "plural" else node.args[:1]
            if args and all(isinstance(a, ast.Constant) and isinstance(a.value, str) for a in args):
                keys.append(("|".join(a.value for a in args), node.lineno))
                allowed.update(id(a) for a in args)
            elif args and isinstance(args[0], ast.BinOp):
                problems.append((node.lineno, f"{name}() of joined text: make it one literal, values as {{name}}"))
                allowed.update(id(v) for v in ast.walk(args[0]))
            elif args and isinstance(args[0], ast.JoinedStr):
                problems.append((node.lineno, f"f-string in {name}(): use {name}(\"… {{x}} …\", x=…)"))
                allowed.update(id(v) for v in ast.walk(args[0]))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and CYR.search(node.value) \
                and id(node) not in allowed:
            span = lines[node.lineno - 1:(node.end_lineno or node.lineno)]
            if not any(OK_MARK in ln for ln in span):
                problems.append((node.lineno, node.value.strip().splitlines()[0][:70] if node.value.strip() else ""))
    return keys, problems


# --- per file ------------------------------------------------------------------------------------------------------

def scan(path: Path) -> tuple[list[tuple[str, int]], list[tuple[int, str]]]:
    """(keys, unwrapped Russian text as (line, text))."""
    if path.suffix == ".py":
        return _py(path)
    text = path.read_text("utf-8")
    keys, masked, problems = _text_keys_and_masked(text)
    masked = _strip_js_comments(masked) if path.suffix == ".js" else _strip_template_comments(masked)
    orig = text.splitlines()
    for i, ln in enumerate(masked.splitlines(), 1):
        if CYR.search(ln) and OK_MARK not in orig[i - 1]:
            problems.append((i, orig[i - 1].strip()[:90]))
    return keys, problems


def _pack_files(code: str) -> list[Path]:
    return sorted(p for p in (LOCALES / code).glob("*.json") if p.name != "meta.json")


def check(files: list[Path] | None = None, out=print) -> int:
    """Prints the problems; returns their number (unused pack entries are only listed)."""
    only = files is not None
    files = [Path(f).resolve() for f in files] if only else ui_files()
    ui = {p.resolve() for p in ui_files()}
    n_problems = 0
    keys: dict[str, str] = {}
    for f in (files if only else key_files()):
        if not f.exists():
            continue
        k, problems = scan(f)
        rel = f.relative_to(PKG.parent) if f.is_relative_to(PKG.parent) else f
        for key, line in k:
            keys.setdefault(key, f"{rel}:{line}")
        if f.resolve() in ui or only:
            for line, text in problems:
                out(f"{rel}:{line}: not wrapped: {text}")
                n_problems += 1
    for d in sorted(p for p in LOCALES.iterdir() if p.is_dir() and p.name != SOURCE):
        meta = json.loads((d / "meta.json").read_text("utf-8"))
        rule = PLURAL_RULES.get(meta.get("plural", "en"), PLURAL_RULES["en"])
        need_forms = 1 + max(rule(n) for n in range(0, 200))
        strings: dict[str, str] = {}
        for pf in _pack_files(d.name):
            for k, v in json.loads(pf.read_text("utf-8")).items():
                if k in strings and v and strings[k] and strings[k] != v:
                    out(f"{d.name}/{pf.name}: «{k}» differs from another file of the pack: «{v}» / «{strings[k]}»")
                    n_problems += 1
                if v or k not in strings:
                    strings[k] = v
        for key, where in sorted(keys.items(), key=lambda kv: kv[1]):
            v = strings.get(key)
            if not v:
                out(f"{d.name}: missing ({where}): {key}")
                n_problems += 1
                continue
            if "|" in key and key.count("|") == 2:
                forms = v.split("|")
                if len(forms) < need_forms:
                    out(f"{d.name}: «{key}» needs {need_forms} forms: {v}")
                    n_problems += 1
            elif not set(PH.findall(v)) <= set(PH.findall(key)):
                # leaving a value out is allowed (English needs no solfège name), one the program never fills is not
                out(f"{d.name}: placeholders the key lacks: «{key}» → «{v}»")
                n_problems += 1
        if not only:
            unused = sorted(set(strings) - set(keys))
            if unused:
                out(f"{d.name}: {len(unused)} entries nothing uses (left from changed text?): "
                    + "; ".join(unused[:12]) + (" …" if len(unused) > 12 else ""))
    return n_problems


def main(argv: list[str]) -> int:
    files = [Path(a) for a in argv] or None
    n = check(files)
    print(f"{n} problems" if n else "ok")
    return 1 if n else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
