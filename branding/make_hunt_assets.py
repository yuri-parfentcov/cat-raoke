"""The hunt's pictures (static/hunt.js), made from the generated originals in branding/hunt/.

    .venv/Scripts/python.exe branding/make_hunt_assets.py

Originals (gpt-image-2.6-sunburst, prompts beside them; the cats drawn with logo/cat-raoke_3.png as the reference,
the miss with cat_hit.png): cat_wait — sits through the countdown; cat_hit — pops up with the eaten fish's skeleton;
cat_miss — the same, an empty dashed fish instead; fish — a flying fish, 2×2 frames: fins up, level, down, hit;
reeds — three clumps of cattails. Writes karaoke/web/static/hunt/: the cats, fish_0…3, reeds_0…2 — cut, without the
faint glow around the drawings, scaled down."""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

HERE = Path(__file__).resolve().parent
SRC = HERE / "hunt"
OUT = HERE.parent / "karaoke" / "web" / "static" / "hunt"
GLOW = 48          # alpha below this is the glow the generator paints around a drawing, not the drawing


def clean(im: Image.Image) -> Image.Image:
    """No glow: faint pixels become fully transparent."""
    a = np.asarray(im.convert("RGBA")).copy()
    a[a[..., 3] < GLOW] = 0
    return Image.fromarray(a, "RGBA")


def box(im: Image.Image) -> tuple[int, int, int, int]:
    return im.getchannel("A").getbbox() or (0, 0, im.width, im.height)


def union(boxes) -> tuple[int, int, int, int]:
    b = list(boxes)
    return min(x[0] for x in b), min(x[1] for x in b), max(x[2] for x in b), max(x[3] for x in b)


def pad(b, n: int, w: int, h: int) -> tuple[int, int, int, int]:
    return max(0, b[0] - n), max(0, b[1] - n), min(w, b[2] + n), min(h, b[3] + n)


def body(im: Image.Image) -> tuple[float, float]:
    """Where the fish's body is: the middle of its pink and cream pixels (the fins are violet, the stars yellow)."""
    a = np.asarray(im.convert("RGBA")).astype(int)
    r, g, b_, al = a[..., 0], a[..., 1], a[..., 2], a[..., 3]
    pink = (r > 190) & (g < 140) & (b_ > 80) & (b_ < 190)
    cream = (r > 225) & (g > 200) & (b_ > 180) & (abs(r - b_) < 60)
    ys, xs = np.nonzero((pink | cream) & (al > 200))
    return float(xs.mean()), float(ys.mean())


def ghost(im: Image.Image) -> Image.Image:
    """The dashed fish the cat holds on a miss: thin dashes get lost on the grass, so the place where the fish should
    be gets a pale fill and every dash a pale rim. The dashes are the small dark specks off the cat's own outline, in
    the box under its raised paw."""
    a = np.asarray(im).copy()
    h, w = a.shape[:2]
    dark = (a[..., 3] > 128) & (a[..., :3].astype(int).sum(-1) < 200)
    lab, n = ndimage.label(dark)
    sizes = ndimage.sum(dark, lab, range(1, n + 1))
    box = np.zeros_like(dark)
    box[int(h * 0.44):int(h * 0.88), int(w * 0.76):] = True
    dashes = np.zeros_like(dark)
    for i, size in enumerate(sizes, 1):
        part = lab == i
        if size < h * 0.25 and (part & box).sum() == size:
            dashes |= part
    near = ndimage.binary_dilation(dashes, iterations=max(2, h // 120))
    inside = ndimage.binary_fill_holes(ndimage.binary_dilation(dashes, iterations=max(3, h // 80)))
    empty = a[..., 3] < 48
    for mask, alpha in ((inside & empty, 120), (near & empty, 215)):
        a[mask] = (255, 255, 255, alpha)
    return Image.fromarray(a)


def scaled(im: Image.Image, *, height: int | None = None, width: int | None = None) -> Image.Image:
    k = height / im.height if height else width / im.width
    return im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.LANCZOS)


def save(im: Image.Image, name: str) -> None:
    im.save(OUT / name, optimize=True)
    print(f"{name}: {im.width}×{im.height}, {(OUT / name).stat().st_size // 1024} КБ")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    # the cats: hit and miss share one frame (the same pose: nothing jumps when one replaces the other)
    hit, miss = clean(Image.open(SRC / "cat_hit.png")), clean(Image.open(SRC / "cat_miss.png"))
    b = pad(union([box(hit), box(miss)]), 4, hit.width, hit.height)
    save(scaled(hit.crop(b), height=480), "cat_hit.png")
    save(ghost(scaled(miss.crop(b), height=480)), "cat_miss.png")
    wait = clean(Image.open(SRC / "cat_wait.png"))
    save(scaled(wait.crop(pad(box(wait), 4, wait.width, wait.height)), height=480), "cat_wait.png")
    # the fish: four quarters, moved so the body is in one place (the generator drew it a little higher or lower in
    # each), then cut alike: only the fins move from frame to frame
    sheet = clean(Image.open(SRC / "fish.png"))
    hw, hh = sheet.width // 2, sheet.height // 2
    quads = [sheet.crop((x, y, x + hw, y + hh)) for y in (0, hh) for x in (0, hw)]
    centres = [body(q) for q in quads]
    mx, my = np.mean(centres, axis=0)
    m = hw // 4
    moved = []
    for q, (cx, cy) in zip(quads, centres):
        c = Image.new("RGBA", (hw + 2 * m, hh + 2 * m), (0, 0, 0, 0))
        c.alpha_composite(q, (m + round(mx - cx), m + round(my - cy)))
        moved.append(c)
    b = pad(union(box(q) for q in moved), 4, hw + 2 * m, hh + 2 * m)
    for i, q in enumerate(moved):
        save(scaled(q.crop(b), width=256), f"fish_{i}.png")
    # the reeds: the clumps are the runs of drawn columns; one scale for all (the heights differ on purpose)
    reeds = clean(Image.open(SRC / "reeds.png"))
    cols = np.asarray(reeds.getchannel("A")).max(axis=0) > 0
    runs, start = [], None
    for x, on in enumerate(list(cols) + [False]):
        if on and start is None:
            start = x
        elif not on and start is not None:
            if x - start > 40:
                runs.append((start, x))
            start = None
    k = 420 / max(box(reeds.crop((s, 0, e, reeds.height)))[3] - box(reeds.crop((s, 0, e, reeds.height)))[1]
                  for s, e in runs)
    for i, (s, e) in enumerate(runs):
        part = reeds.crop((s, 0, e, reeds.height))
        part = part.crop(pad(box(part), 2, part.width, part.height))
        save(part.resize((max(1, round(part.width * k)), max(1, round(part.height * k))), Image.LANCZOS),
             f"reeds_{i}.png")


if __name__ == "__main__":
    main()
