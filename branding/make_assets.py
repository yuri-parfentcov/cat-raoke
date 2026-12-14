"""Cat RaOke: every brand image the project uses, made from the two generated originals.

    .venv/Scripts/python.exe branding/make_assets.py

Originals (gpt-image-2.6-sunburst, prompts beside them): logo/cat-raoke_3.png — the cat with the wordmark,
icon/cat-raoke-icon_3.png — the head with the microphone (made with the logo as the reference, same cat).
Writes: the web site's favicon / icons / logo / manifest (karaoke/web/static/brand), the tray app's icon (control/static),
the Android launcher icon and the in-app picture (android/app/src/main/res)."""
from __future__ import annotations

import base64
import io
import json
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
LOGO_SRC = HERE / "logo" / "cat-raoke_3.png"
ICON_SRC = HERE / "icon" / "cat-raoke-icon_3.png"
WEB = ROOT / "karaoke" / "web" / "static" / "brand"
CONTROL = ROOT / "karaoke" / "control" / "static"
RES = ROOT / "android" / "app" / "src" / "main" / "res"

DARK = (18, 20, 26)          # --bg of the site, the Android app's background
NAME = "Cat RaOke"


def trimmed(path: Path, margin: float, square: bool) -> Image.Image:
    """The artwork cut to its visible part, with an even transparent margin (share of the longer side)."""
    im = Image.open(path).convert("RGBA")
    box = im.getchannel("A").point(lambda v: 255 if v > 24 else 0).getbbox()
    im = im.crop(box)
    w, h = im.size
    pad = round(max(w, h) * margin)
    W, H = (max(w, h) + 2 * pad,) * 2 if square else (w + 2 * pad, h + 2 * pad)
    out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    out.alpha_composite(im, ((W - w) // 2, (H - h) // 2))
    return out


def fit(im: Image.Image, size: int) -> Image.Image:
    return im.resize((size, size), Image.LANCZOS)


def on_square(icon: Image.Image, size: int, share: float, bg=None, circle=False) -> Image.Image:
    """The icon centered on a square canvas, taking `share` of it; optional background (a circle for Android)."""
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    if bg:
        d = ImageDraw.Draw(out)
        (d.ellipse if circle else d.rectangle)((0, 0, size - 1, size - 1), fill=bg + (255,))
    s = round(size * share)
    out.alpha_composite(fit(icon, s), ((size - s) // 2, (size - s) // 2))
    return out


def outline_mask(icon: Image.Image) -> Image.Image:
    """Android 13 themed icon: only the dark outlines, white on transparent (the system tints it)."""
    r, g, b, a = icon.split()
    lum = Image.merge("RGB", (r, g, b)).convert("L")
    dark = lum.point(lambda v: 255 if v < 70 else 0)
    alpha = ImageChops.multiply(dark, a.point(lambda v: 255 if v > 128 else 0))
    return Image.merge("RGBA", (*(Image.new("L", icon.size, 255),) * 3, alpha))


def main() -> int:
    icon = trimmed(ICON_SRC, 0.03, square=True)          # master icon: the head, square
    logo = trimmed(LOGO_SRC, 0.02, square=False)         # master logo: cat + wordmark
    icon.save(HERE / "icon" / "cat-raoke-icon.png")
    logo.save(HERE / "logo" / "cat-raoke-logo.png")

    # --- web site ---------------------------------------------------------------------------------
    WEB.mkdir(parents=True, exist_ok=True)
    for s in (64, 128, 192, 512):
        fit(icon, s).save(WEB / f"icon-{s}.png", optimize=True)
    on_square(icon, 180, 0.84, DARK).convert("RGB").save(WEB / "apple-touch-icon.png", optimize=True)  # iOS: no alpha
    lw = 640
    logo.resize((lw, round(logo.height * lw / logo.width)), Image.LANCZOS).save(WEB / "logo-640.png", optimize=True)
    fit(icon, 256).save(WEB / "favicon.ico", format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64)])
    buf = io.BytesIO()
    fit(icon, 64).save(buf, format="PNG", optimize=True)
    (WEB.parent / "favicon.svg").write_text(      # old address: browsers remember the old 301 /favicon.ico → it
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><image width="64" height="64" href="data:image/png;base64,'
        + base64.b64encode(buf.getvalue()).decode() + '"/></svg>\n', encoding="utf-8")
    (WEB / "site.webmanifest").write_text(json.dumps({
        "name": NAME, "short_name": NAME, "start_url": "/", "display": "standalone",
        "background_color": "#12141a", "theme_color": "#12141a",
        "icons": [{"src": "/static/brand/icon-192.png", "sizes": "192x192", "type": "image/png"},
                  {"src": "/static/brand/icon-512.png", "sizes": "512x512", "type": "image/png"}],
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # --- tray app: make_icon() draws the state dot over this; karaoke.ico for the window and the shortcuts ----------
    fit(icon, 256).save(CONTROL / "cat-raoke.png", optimize=True)
    sys.path.insert(0, str(ROOT))
    from karaoke.control.tray import write_ico
    write_ico()

    # --- Android: adaptive icon (dark background + the cat in the safe zone), themed mono, legacy, in-app picture ---
    xxx = RES / "drawable-xxxhdpi"
    xxx.mkdir(parents=True, exist_ok=True)
    fg = on_square(icon, 432, 0.62)                      # 108 dp at xxxhdpi; the visible circle is 66 dp
    fg.save(xxx / "ic_launcher_fg.png", optimize=True)
    outline_mask(fg).save(xxx / "ic_launcher_mono.png", optimize=True)
    on_square(icon, 192, 0.80, DARK, circle=True).save(xxx / "ic_launcher.png", optimize=True)   # before Android 8
    nodpi = RES / "drawable-nodpi"
    nodpi.mkdir(parents=True, exist_ok=True)
    fit(icon, 256).save(nodpi / "cat_raoke.png", optimize=True)
    for p in sorted([*WEB.iterdir(), CONTROL / "cat-raoke.png", CONTROL / "karaoke.ico", *xxx.iterdir(), *nodpi.iterdir()]):
        print(f"{p.relative_to(ROOT)}  {p.stat().st_size // 1024} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
