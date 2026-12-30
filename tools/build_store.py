"""Assemble the Microsoft Store program folder, dist\\CatRaOke (the Store plan, phase 2), and check it.

    python tools/build_store.py                  build; downloads are kept in build\\store-cache for the next build
    python tools/build_store.py --pack           then make the package: AppxManifest.xml (tools/store), tiles from
                                                 the cat icon, resources.pri, dist\\CatRaOke_<version>_x64.msix
                                                 (makepri and makeappx of the Windows SDK)
    python tools/build_store.py --check          check the built folder (see check()); --song FILE also prepares a
                                                 song with it, --readonly first denies writes to the folder (as in
                                                 WindowsApps), --reuse-caches lends it this computer's Whisper and
                                                 alignment models instead of downloading them

The folder runs without this checkout, a Python installation or the venvs, and from a read-only place:
  CatRaOke.exe, CatRaOke-start.exe   launchers, python\\pythonw.exe -m karaoke open | start (tools/store/launcher.cs,
                                      compiled with the C# compiler of the .NET Framework that comes with Windows)
  dist.json                           marks the installed program for karaoke/paths.py; what went into the build
  python\\                             the official CPython embeddable package, the version of .venv, with .venv's
                                      site-packages minus development tools, tests, C headers and unused Qt parts
  karaoke\\                            the program
  tools\\ffmpeg\\                       ffmpeg and ffprobe, an LGPL build (BtbN FFmpeg-Builds, shared)
  tools\\deno\\deno.exe                 the JavaScript runtime yt-dlp needs for YouTube
  tools\\UltraSinger\\src               UltraSinger; its runtime\\ is a second embeddable Python with the packages of
                                      UltraSinger's venv (different numpy/librosa/onnxruntime than .venv)
  data\\models\\                        the default separation model (copied to the models folder on first use)
  data\\app\\karaoke-mic.apk            the phone app
  licenses\\                           Python, ffmpeg, UltraSinger, deno, and every Python package with its licence
Every .py is compiled with unchecked-hash .pyc: the folder is read-only and a package need not keep file times, so
Python must neither write nor validate its caches. Executables all come with the package (Store policy 10.2.2):
the program downloads only models, which are data."""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata as md
import json
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
import urllib.request
import zipfile
from pathlib import Path

from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "build" / "store-cache"
CHECK_HOME = ROOT / "build" / "store-check"
OUT = ROOT / "dist" / "CatRaOke"
VENV = ROOT / ".venv"
US = ROOT / "tools" / "UltraSinger"
US_VENV = US / ".venv"
CSC = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Microsoft.NET" / "Framework64" / "v4.0.30319" / "csc.exe"
ICON = ROOT / "karaoke" / "control" / "static" / "karaoke.ico"
UA = {"User-Agent": "cat-raoke-build"}
SDK_BIN = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Windows Kits" / "10" / "bin"

# development tools: not shipped, nor what only they need
DROP_DISTS = {"pip", "pytest", "pyflakes", "pylint", "black", "isort", "mypy", "ruff"}
# installed from a checkout (editable): their own files are links to it — the build copies the code itself
EDITABLE = {"karaoke", "ultrasinger"}
# (.pyi stay: lazy_loader — librosa — reads its imports from __init__.pyi at run time)
DROP_SUFFIXES = {".pyc", ".pyo", ".pdb", ".lib", ".a", ".exp", ".h", ".hpp", ".hxx", ".cuh", ".inl", ".pyx", ".pxd",
                 ".pxi", ".c", ".cc", ".cpp"}
DROP_DIRS = {"torch/include", "torch/bin", "torch/share/cmake", "PySide6/qml", "PySide6/include", "PySide6/typesystems",
             "PySide6/glue", "PySide6/scripts", "PySide6/plugins/qmltooling", "PySide6/plugins/designer",
             "shiboken6/include", "shiboken6_generator"}
# Qt: the panel uses QtCore, QtGui and QtWidgets; the rest of PySide6-Essentials (Quick, QML, Designer, OpenGL, the
# tools) stays out
QT_KEEP = re.compile(r"^(qt6(core|gui|widgets|svg|network)\.dll|qt(core|gui|widgets|svg|network)\.pyd|"
                     r"pyside6\.abi3\.dll|msvcp140.*\.dll|vcruntime140.*\.dll|concrt140\.dll|vccorlib140\.dll)$")


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def tree_size(p: Path) -> int:
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file()) if p.is_dir() else p.stat().st_size


def mb(n: int) -> str:
    return f"{n / 1e6:,.0f} MB"


# ------------------------------------------------------------------------------------------------ downloads

def download(url: str, name: str | None = None, sha256: str | None = None) -> Path:
    CACHE.mkdir(parents=True, exist_ok=True)
    dest = CACHE / (name or url.rsplit("/", 1)[-1])
    if not dest.is_file():
        log(f"downloading {url}")
        part = dest.with_name(dest.name + ".part")
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r, part.open("wb") as f:
            shutil.copyfileobj(r, f, 1 << 20)
        part.replace(dest)
    digest = hashlib.sha256(dest.read_bytes()).hexdigest()
    if sha256 and digest != sha256:
        dest.unlink()
        raise SystemExit(f"{dest.name}: sha256 {digest} != {sha256} (deleted, run again)")
    return dest


def latest_ffmpeg() -> tuple[str, str, str | None]:
    """BtbN's newest release build, LGPL, shared DLLs (ffmpeg and ffprobe share them): name, url, sha256."""
    req = urllib.request.Request("https://api.github.com/repos/BtbN/FFmpeg-Builds/releases/latest", headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        assets = json.load(r)["assets"]
    pat = re.compile(r"^ffmpeg-n(\d+)\.(\d+)-latest-win64-lgpl-shared-\d+\.\d+\.zip$")
    found = [(tuple(map(int, m.groups())), a) for a in assets if (m := pat.match(a["name"]))]
    if not found:
        raise SystemExit("no win64 LGPL shared release build among BtbN's assets")
    a = max(found, key=lambda t: t[0])[1]
    digest = (a.get("digest") or "").removeprefix("sha256:") or None
    return a["name"], a["browser_download_url"], digest


# ------------------------------------------------------------------------------------------------ Python

def venv_python_version(venv: Path) -> str:
    m = re.search(r"^version(?:_info)?\s*=\s*(\d+\.\d+\.\d+)", (venv / "pyvenv.cfg").read_text(), re.M)
    if not m:
        raise SystemExit(f"no Python version in {venv / 'pyvenv.cfg'}")
    return m.group(1)


def embed_python(dest: Path, version: str) -> None:
    z = download(f"https://www.python.org/ftp/python/{version}/python-{version}-embed-amd64.zip")
    with zipfile.ZipFile(z) as zf:
        zf.extractall(dest)
    (dest / "Lib" / "site-packages").mkdir(parents=True, exist_ok=True)


def write_pth(dest: Path, version: str, program_root: bool) -> None:
    """The ._pth file is all of sys.path: the stdlib zip, the embeddable's own folder (its .pyd), Lib\\site-packages
    and — for the program's Python — the program folder, where `karaoke` is. No `import site`: nothing from the user's
    machine gets in (PYTHONPATH, PYTHONHOME, the per-user site-packages under %APPDATA%\\Python, which may hold another
    numpy), and site-packages' .pth files are not run — their folders are written here instead (only setuptools'
    distutils shim is skipped: nothing needs it at run time)."""
    sp = dest / "Lib" / "site-packages"
    extra = []
    for pth in sorted(sp.glob("*.pth")):
        if pth.name == "distutils-precedence.pth":
            continue
        for line in pth.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith(("import ", "import\t")):
                raise SystemExit(f"{pth} runs code at start-up ({line[:60]}): decide what to do with it here")
            extra.append(str(Path("Lib", "site-packages", line)))
    xy = "".join(version.split(".")[:2])
    lines = [f"python{xy}.zip", ".", r"Lib\site-packages", *extra, *([".."] if program_root else [])]
    (dest / f"python{xy}._pth").write_text("\n".join(lines) + "\n", encoding="ascii")


def requirements(d: md.Distribution, extras: frozenset[str]) -> list[tuple[str, frozenset[str]]]:
    out = []
    for r in d.requires or []:
        req = Requirement(r)
        if req.marker and not any(req.marker.evaluate({"extra": e}) for e in (extras or {""})):
            continue
        out.append((norm(req.name), frozenset(req.extras)))
    return out


def select_packages(sp: Path) -> tuple[dict[str, md.Distribution], set[str]]:
    """Distributions to ship: everything installed on purpose (what nothing else requires), minus DROP_DISTS, with all
    it requires (extras included) — so pytest goes and takes iniconfig and pluggy along, while colorama, which tqdm
    also needs, stays."""
    dists = {norm(d.metadata["Name"]): d for d in md.distributions(path=[str(sp)]) if d.metadata["Name"]}
    needed = {dep for d in dists.values() for dep, _ in requirements(d, frozenset())}
    roots = [n for n in dists if n not in needed and n not in DROP_DISTS]
    keep: set[str] = set()
    seen: set[tuple[str, frozenset[str]]] = set()
    stack = [(n, frozenset()) for n in roots]
    while stack:
        item = stack.pop()
        if item in seen or item[0] not in dists:
            continue
        seen.add(item)
        keep.add(item[0])
        stack.extend(requirements(dists[item[0]], item[1]))
    return dists, keep


def wanted(rel: Path) -> bool:
    """Prune rules for one file of a shipped distribution."""
    parts = rel.parts
    if "__pycache__" in parts or "tests" in parts[:-1]:
        return False
    if rel.suffix.lower() in DROP_SUFFIXES:
        return False
    if "include" in parts[:-1] and rel.suffix != ".py":
        return False
    posix = rel.as_posix()
    if any(posix.startswith(d + "/") for d in DROP_DIRS):
        return False
    if parts[0] == "PySide6":
        if len(parts) == 2 and rel.suffix.lower() in {".dll", ".pyd", ".exe"}:
            return bool(QT_KEEP.match(parts[1].lower()))
        if len(parts) == 3 and parts[1] == "translations":
            return parts[2].startswith("qtbase_")
    return True


def copy_site_packages(src: Path, dest: Path) -> list[md.Distribution]:
    dists, keep = select_packages(src)
    dropped = set(dists) - keep
    owner: dict[str, str] = {}
    for name, d in dists.items():
        for f in d.files or []:
            owner[os.path.normcase(os.path.normpath(str(f)))] = name
    log(f"  {src}: {len(keep - EDITABLE)} packages; left out: {', '.join(sorted(dropped)) or '-'}")
    n = size = 0
    for dirpath, dirnames, filenames in os.walk(src):
        rel_dir = Path(dirpath).relative_to(src)
        dirnames[:] = [x for x in dirnames if x not in {"__pycache__", "tests"}
                       and (rel_dir / x).as_posix() not in DROP_DIRS]
        for fn in filenames:
            rel = rel_dir / fn
            who = owner.get(os.path.normcase(str(rel)))
            if who in dropped or who in EDITABLE:
                continue
            if who is None and (fn.startswith(("__editable__", "_virtualenv", "_editable_impl_"))):
                continue
            if not wanted(rel):
                continue
            target = dest / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(Path(dirpath) / fn, target)
            n += 1
            size += target.stat().st_size
    log(f"  copied {n} files, {mb(size)}")
    return [dists[k] for k in sorted(keep - EDITABLE)]


def compile_tree(python: Path, dirs: list[Path]) -> None:
    r = subprocess.run([str(python), "-m", "compileall", "-q", "-j", "0", "--invalidation-mode", "unchecked-hash",
                        *map(str, dirs)], capture_output=True, text=True, encoding="utf-8", errors="replace")
    bad = [ln for ln in r.stdout.splitlines() if ln.startswith("*** Error compiling")]
    log(f"  compiled {', '.join(d.name for d in dirs)}" + (f"; {len(bad)} files are not valid Python 3.12 "
                                                          f"(templates, py2 samples), left as source" if bad else ""))


def licence_of(d: md.Distribution) -> str:
    m = d.metadata
    lic = m.get("License-Expression") or ""
    if not lic:
        raw = (m.get("License") or "").strip()
        lic = raw.splitlines()[0][:80] if raw and len(raw) < 200 else ""
    if not lic:
        lic = "; ".join(c.split(" :: ")[-1] for c in m.get_all("Classifier") or [] if c.startswith("License ::"))
    return lic or "see the package's licence files"


# ------------------------------------------------------------------------------------------------ build

def build(out: Path) -> None:
    t0 = time.time()
    if out.exists():
        if ROOT / "dist" not in out.parents:
            raise SystemExit(f"refusing to delete {out}: not under {ROOT / 'dist'}")
        log(f"removing the previous {out}")
        unlock(out)
        shutil.rmtree(out)
    out.mkdir(parents=True)
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    py = venv_python_version(VENV)
    us_py = venv_python_version(US_VENV)
    if py.split(".")[:2] != us_py.split(".")[:2]:
        log(f"note: UltraSinger's venv is Python {us_py}, .venv is {py}")

    log(f"Python {py} (embeddable) + .venv packages")
    embed_python(out / "python", py)
    main_dists = copy_site_packages(VENV / "Lib" / "site-packages", out / "python" / "Lib" / "site-packages")
    write_pth(out / "python", py, program_root=True)

    log("the program")
    shutil.copytree(ROOT / "karaoke", out / "karaoke", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    shutil.copy2(ROOT / "LICENSE", out / "LICENSE.txt")

    log(f"UltraSinger: Python {us_py} (embeddable) + its venv packages")
    us_out = out / "tools" / "UltraSinger"
    shutil.copytree(US / "src", us_out / "src", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    embed_python(us_out / "runtime", us_py)
    us_dists = copy_site_packages(US_VENV / "Lib" / "site-packages", us_out / "runtime" / "Lib" / "site-packages")
    write_pth(us_out / "runtime", us_py, program_root=False)

    log("compiling .pyc (unchecked hash)")
    compile_tree(out / "python" / "python.exe", [out / "python" / "Lib" / "site-packages", out / "karaoke"])
    compile_tree(us_out / "runtime" / "python.exe", [us_out / "runtime" / "Lib" / "site-packages", us_out / "src"])

    log("ffmpeg (LGPL)")
    ff_name, ff_url, ff_sha = latest_ffmpeg()
    ff_zip = download(ff_url, ff_name, ff_sha)
    ff_out = out / "tools" / "ffmpeg"
    ff_out.mkdir(parents=True)
    licenses = out / "licenses"
    licenses.mkdir()
    with zipfile.ZipFile(ff_zip) as zf:
        for info in zf.infolist():
            p = Path(info.filename)
            if len(p.parts) == 3 and p.parts[1] == "bin" and p.suffix in {".exe", ".dll"} and p.stem != "ffplay":
                (ff_out / p.name).write_bytes(zf.read(info))
            elif len(p.parts) == 2 and p.name == "LICENSE.txt":
                (licenses / "ffmpeg.txt").write_bytes(zf.read(info))
    ff_version = subprocess.run([str(ff_out / "ffmpeg.exe"), "-hide_banner", "-version"], capture_output=True,
                                text=True).stdout.splitlines()[0]
    ff_conf = subprocess.run([str(ff_out / "ffmpeg.exe"), "-hide_banner", "-buildconf"], capture_output=True,
                             text=True).stdout
    if "--enable-gpl" in ff_conf or "--enable-nonfree" in ff_conf:
        raise SystemExit("this ffmpeg build is GPL or non-free")
    ff_licence = "LGPL v3 or later" if "--enable-version3" in ff_conf else "LGPL v2.1 or later"

    log("deno")
    (out / "tools" / "deno").mkdir(parents=True)
    shutil.copy2(VENV / "Scripts" / "deno.exe", out / "tools" / "deno" / "deno.exe")
    deno_version = subprocess.run([str(out / "tools" / "deno" / "deno.exe"), "--version"], capture_output=True,
                                  text=True).stdout.split("\n")[0]

    log("data: the default separation model, the phone app")
    (out / "data" / "models").mkdir(parents=True)
    for f in (ROOT / "data" / "models").iterdir():
        if f.name.startswith("UVR-MDX-NET-Inst_HQ_4") or f.suffix == ".json":
            shutil.copy2(f, out / "data" / "models" / f.name)
    (out / "data" / "app").mkdir(parents=True)
    shutil.copy2(ROOT / "data" / "app" / "karaoke-mic.apk", out / "data" / "app" / "karaoke-mic.apk")

    log("licences")
    if (out / "python" / "LICENSE.txt").is_file():
        shutil.copy2(out / "python" / "LICENSE.txt", licenses / "python.txt")
    shutil.copy2(US / "LICENSE", licenses / "UltraSinger.txt")
    deno_dist = next((d for d in main_dists if norm(d.metadata["Name"]) == "deno"), None)
    lines = ["Python packages that come with Cat RaOke (their licence texts are in each package's .dist-info).", ""]
    for title, ds in (("python\\Lib\\site-packages", main_dists),
                      ("tools\\UltraSinger\\runtime\\Lib\\site-packages", us_dists)):
        lines += [title, ""] + [f"  {d.metadata['Name']} {d.version}: {licence_of(d)}" for d in ds] + [""]
    lines += [f"deno ({deno_version}): {licence_of(deno_dist) if deno_dist else 'MIT'}, https://github.com/denoland/deno",
              f"ffmpeg ({ff_version}): {ff_licence}, built by https://github.com/BtbN/FFmpeg-Builds"]
    (licenses / "third-party.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")

    log("launchers")
    for exe, define in (("CatRaOke.exe", []), ("CatRaOke-start.exe", ["/define:START"])):
        r = subprocess.run([str(CSC), "/nologo", "/target:winexe", "/optimize+", f"/win32icon:{ICON}",
                            "/r:System.Windows.Forms.dll", *define, f"/out:{out / exe}",
                            str(ROOT / "tools" / "store" / "launcher.cs")], capture_output=True, text=True)
        if r.returncode:
            raise SystemExit(f"csc failed:\n{r.stdout}\n{r.stderr}")

    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True,
                            text=True).stdout.strip()
    dirty = bool(subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True).stdout)
    parts = {name: tree_size(out / name) for name in ("python", "karaoke", "tools/UltraSinger", "tools/ffmpeg",
                                                      "tools/deno", "data")}
    info = {"name": "Cat RaOke", "version": version, "built": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "commit": commit + ("+local changes" if dirty else ""), "python": py, "ultrasinger_python": us_py,
            "ffmpeg": ff_version, "ffmpeg_build": ff_name, "deno": deno_version,
            "sizes_mb": {k: round(v / 1e6) for k, v in parts.items()}}
    (out / "dist.json").write_text(json.dumps(info, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    total = tree_size(out)
    log(f"done in {time.time() - t0:.0f} s: {out}, {mb(total)} "
        f"({', '.join(f'{k} {mb(v)}' for k, v in parts.items())})")


# ------------------------------------------------------------------------------------------------ package

def sdk_tool(name: str) -> Path:
    found = sorted(SDK_BIN.glob(f"10.*/x64/{name}"), key=lambda q: tuple(map(int, q.parts[-3].split("."))))
    if not found:
        raise SystemExit(f"{name} not found in {SDK_BIN}: the Windows SDK is needed for --pack")
    return found[-1]


def make_tiles(assets: Path) -> None:
    """The Start menu, taskbar and Store images from the cat icon, at every scale Windows asks for; Square44x44 also
    by target size (taskbar, Alt+Tab, the list of apps), plated and unplated."""
    from PIL import Image

    icon = Image.open(ROOT / "branding" / "icon" / "cat-raoke-icon.png").convert("RGBA")
    bbox = icon.getbbox()
    icon = icon.crop(bbox) if bbox else icon

    def draw(w: int, h: int, pad: float) -> Image.Image:
        canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        side = max(1, round(min(w, h) * (1 - 2 * pad)))
        scale = side / max(icon.size)
        im = icon.resize((max(1, round(icon.width * scale)), max(1, round(icon.height * scale))), Image.LANCZOS)
        canvas.alpha_composite(im, ((w - im.width) // 2, (h - im.height) // 2))
        return canvas

    assets.mkdir(parents=True, exist_ok=True)
    tiles = {"Square44x44Logo": (44, 44, 0.0), "Square150x150Logo": (150, 150, 0.14), "Wide310x150Logo": (310, 150, 0.1),
             "SmallTile": (71, 71, 0.1), "LargeTile": (310, 310, 0.16), "StoreLogo": (50, 50, 0.0)}
    for name, (w, h, pad) in tiles.items():
        for scale in (100, 125, 150, 200, 400):
            draw(round(w * scale / 100), round(h * scale / 100), pad).save(assets / f"{name}.scale-{scale}.png")
    for size in (16, 20, 24, 30, 32, 36, 40, 48, 60, 64, 72, 80, 96, 256):
        im = draw(size, size, 0.0)
        for form in ("", "_altform-unplated", "_altform-lightunplated"):
            im.save(assets / f"Square44x44Logo.targetsize-{size}{form}.png")


def pack(out: Path) -> Path:
    from xml.sax.saxutils import escape

    if not (out / "dist.json").is_file():
        raise SystemExit(f"no build in {out}")
    cfg = tomllib.loads((ROOT / "tools" / "store" / "store.toml").read_text(encoding="utf-8"))
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    v4 = ".".join((version.split(".") + ["0", "0", "0"])[:3] + ["0"])      # the Store wants the 4th part 0
    fields = {**cfg["identity"], **cfg["listing"], "version": v4}
    template = (ROOT / "tools" / "store" / "AppxManifest.xml").read_text(encoding="utf-8")
    template = re.sub(r"<!--.*?-->\n", "", template, count=1, flags=re.S)      # the note about this template
    manifest = template.format(**{k: escape(str(v), {'"': "&quot;"}) for k, v in fields.items()})

    stage = ROOT / "build" / "store-pri"           # makepri indexes a whole folder: only the manifest and the tiles
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)
    (stage / "AppxManifest.xml").write_text(manifest, encoding="utf-8")
    log("tiles")
    make_tiles(stage / "Assets")
    makepri = sdk_tool("makepri.exe")
    subprocess.run([str(makepri), "createconfig", "/cf", str(stage / "priconfig.xml"), "/dq", "en-US", "/pv",
                    "10.0.0", "/o"], check=True, capture_output=True)
    r = subprocess.run([str(makepri), "new", "/pr", str(stage), "/cf", str(stage / "priconfig.xml"), "/mn",
                        str(stage / "AppxManifest.xml"), "/of", str(stage / "resources.pri"), "/o"],
                       capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"makepri failed:\n{r.stdout[-3000:]}")
    shutil.rmtree(out / "Assets", ignore_errors=True)
    shutil.copytree(stage / "Assets", out / "Assets")
    for f in ("AppxManifest.xml", "resources.pri"):
        shutil.copy2(stage / f, out / f)

    msix = out.parent / f"CatRaOke_{v4}_x64.msix"
    log(f"packing {msix.name} (makeappx; a few minutes)")
    t0 = time.time()
    r = subprocess.run([str(sdk_tool("makeappx.exe")), "pack", "/d", str(out), "/p", str(msix), "/o"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode:
        raise SystemExit("makeappx failed:\n" + "\n".join(r.stdout.splitlines()[-30:]))
    log(f"{msix}: {mb(msix.stat().st_size)} ({time.time() - t0:.0f} s), identity {fields['name']} {v4}, "
        f"publisher {fields['publisher']}")
    return msix


# ------------------------------------------------------------------------------------------------ check

def user() -> str:
    return f"{os.environ.get('USERDOMAIN', '')}\\{os.environ.get('USERNAME', '')}".lstrip("\\")


def lock(out: Path) -> None:
    """Deny this user writing anywhere in the folder: what the program gets in WindowsApps."""
    # write data / add file, append data / add subfolder, write attributes and extended attributes — not (W), whose
    # SYNCHRONIZE and READ_CONTROL would stop the programs from starting at all
    subprocess.run(["icacls", str(out), "/deny", f"{user()}:(OI)(CI)(WD,AD,WA,WEA)", "/Q"], check=True,
                   capture_output=True)


def unlock(out: Path) -> None:
    subprocess.run(["icacls", str(out), "/remove:d", user(), "/Q"], capture_output=True)


def clean_env(home: Path, reuse_caches: bool) -> dict[str, str]:
    """A machine without this checkout: no venv, no Python, ffmpeg or deno on PATH, no PYTHON* variables; the data
    folder in build\\store-check."""
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("PYTHON", "VIRTUAL_ENV", "CONDA", "HF_", "TORCH_", "CATRAOKE"))}
    keep = [p for p in env.get("PATH", "").split(os.pathsep)
            if p and not any((Path(p) / exe).is_file() for exe in ("python.exe", "ffmpeg.exe", "deno.exe"))]
    env["PATH"] = os.pathsep.join(keep)
    env["CATRAOKE_HOME"] = str(home)
    env["PYTHONIOENCODING"] = "utf-8"
    if reuse_caches:
        cache = Path.home() / ".cache"
        env["HF_HOME"] = os.environ.get("HF_HOME") or str(cache / "huggingface")
        env["TORCH_HOME"] = os.environ.get("TORCH_HOME") or str(cache / "torch")
    return env


CHECK_MAIN = r"""
import os, shutil, sys
import karaoke.paths as p
assert p.INSTALLED, "dist.json not seen"
assert os.path.samefile(p.ROOT, sys.argv[1]), p.ROOT
assert all(x.lower().startswith(sys.argv[1].lower()) for x in sys.path if x), sys.path
import numpy, torch, onnxruntime, librosa, numba, yt_dlp, yt_dlp_ejs, uvicorn, fastapi, jinja2, psutil, qrcode
from audio_separator.separator import Separator
import karaoke.web.app, karaoke.control.tray, karaoke.pipeline.prepare
from karaoke.config import load_settings
s = load_settings()
ff, deno = shutil.which("ffmpeg"), shutil.which("deno")
assert ff and ff.lower().startswith(sys.argv[1].lower()), ff
assert deno and deno.lower().startswith(sys.argv[1].lower()), deno
print("python", sys.version.split()[0], "| no site", sys.flags.no_site, "| sys.path", len(sys.path))
print("torch", torch.__version__, "numpy", numpy.__version__, "onnxruntime", onnxruntime.__version__)
print("data", p.DATA, "| songs", s.songs_dir, "| models", s.models_dir)
print("ultrasinger", s.ultrasinger_python, s.ultrasinger_python.is_file())
"""

CHECK_QT = r"""
import os
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtWidgets import QApplication
from karaoke.control import qtui, tray
app = QApplication([])
assert not qtui.QIcon(str(tray.ICON_FILE)).isNull()
w = qtui.about_label()
w.resize(400, 40)
assert not w.grab().isNull()
print("qt ok")
"""

CHECK_US = r"""
import os, sys
sys.path.insert(0, os.path.join(os.getcwd(), "src"))
import torch, whisperx, faster_whisper, transformers, librosa, music21, hyphen, swift_f0, matplotlib, pydub
from modules.Speech_Recognition import hyphenation
print("torch", torch.__version__, "whisperx", whisperx.__file__.split("site-packages")[0][-30:])
"""


def run(cmd: list[str], cwd: Path, env: dict[str, str], timeout: int = 600) -> bool:
    log("$ " + " ".join(Path(c).name if os.sep in c and "\n" not in c else c.strip().split("\n")[0][:50] + " …"
                        if "\n" in c else c for c in cmd))
    r = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=timeout)
    text = (r.stdout + r.stderr).strip()
    print("\n".join("    " + ln for ln in text.splitlines()[-25:]))
    if r.returncode:
        log(f"FAILED (exit {r.returncode})")
    return r.returncode == 0


def snapshot(out: Path) -> set[str]:
    return {str(p.relative_to(out)) for p in out.rglob("*")}


def check(out: Path, song: Path | None, readonly: bool, reuse_caches: bool) -> int:
    if not (out / "dist.json").is_file():
        raise SystemExit(f"no build in {out}")
    shutil.rmtree(CHECK_HOME, ignore_errors=True)
    songs = CHECK_HOME / "Songs"
    CHECK_HOME.mkdir(parents=True)
    (CHECK_HOME / "settings.toml").write_text(
        f'[paths]\nsongs = "{songs.as_posix()}"\ninbox = "{(CHECK_HOME / "Inbox").as_posix()}"\n', encoding="utf-8")
    env = clean_env(CHECK_HOME, reuse_caches)
    py, us_py = out / "python" / "python.exe", out / "tools" / "UltraSinger" / "runtime" / "python.exe"
    before = snapshot(out)
    if readonly:
        log(f"denying writes to {out}")
        lock(out)
    ok = True
    try:
        ok &= run([str(py), "-c", CHECK_MAIN, str(out)], CHECK_HOME, env)
        ok &= run([str(py), "-c", CHECK_QT], CHECK_HOME, env)
        ok &= run([str(us_py), "-c", CHECK_US], out / "tools" / "UltraSinger", env)
        ok &= run([str(out / "tools" / "ffmpeg" / "ffmpeg.exe"), "-hide_banner", "-version"], CHECK_HOME, env)
        enc = subprocess.run([str(out / "tools" / "ffmpeg" / "ffmpeg.exe"), "-hide_banner", "-encoders"],
                             capture_output=True, text=True).stdout
        log("ffmpeg mp3 encoder: " + ("libmp3lame" if "libmp3lame" in enc else "MISSING"))
        ok &= "libmp3lame" in enc
        if song:
            t = time.time()
            ok &= run([str(py), "-m", "karaoke", "prepare", "--file", str(song), "--notes", "auto",
                       "--artist", "Cat RaOke", "--title", "Store check"], CHECK_HOME, env, timeout=3600)
            folder = next(songs.glob("*"), None) if songs.is_dir() else None
            txt = next(folder.glob("*.txt"), None) if folder else None
            notes = sum(1 for ln in txt.read_text(encoding="utf-8").splitlines() if ln[:1] in ":*F") if txt else 0
            log(f"song: {folder.name if folder else 'none'}, {notes} notes, "
                f"files {sorted(f.name for f in folder.iterdir()) if folder else []}, {time.time() - t:.0f} s")
            ok &= notes > 0
    finally:
        if readonly:
            unlock(out)
            log("writes allowed again")
    new = snapshot(out) - before
    log("nothing was written into the program folder" if not new else f"WRITTEN into the program folder: "
        f"{sorted(new)[:20]}")
    ok &= not new
    log("CHECK PASSED" if ok else "CHECK FAILED")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--check", action="store_true", help="check the built folder instead of building")
    ap.add_argument("--pack", action="store_true", help="make the .msix (after building, unless --no-build)")
    ap.add_argument("--no-build", action="store_true", help="with --pack: pack the folder as it is")
    ap.add_argument("--song", type=Path, help="with --check: prepare this audio file with the built program")
    ap.add_argument("--readonly", action="store_true", help="with --check: deny writes to the folder meanwhile")
    ap.add_argument("--reuse-caches", action="store_true",
                    help="with --check: use this computer's Hugging Face and torch caches (no model downloads)")
    a = ap.parse_args()
    if a.check:
        return check(a.out.resolve(), a.song.resolve() if a.song else None, a.readonly, a.reuse_caches)
    if not (a.pack and a.no_build):
        build(a.out.resolve())
    if a.pack:
        pack(a.out.resolve())
    return 0


if __name__ == "__main__":
    sys.exit(main())
