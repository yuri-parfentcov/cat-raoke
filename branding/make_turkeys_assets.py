"""The turkey race's pictures (static/turkeys.js), made from the generated originals in branding/turkeys/.

    .venv/Scripts/python.exe branding/make_turkeys_assets.py

Originals (gpt-image-2.6-sunburst, prompts beside them, the logo cat as the style reference): turkeys — one turkey,
3×2 frames: walking (two steps), pecking, gobbling, jumping, confused; cat_judge — the cat waving the start flag;
props — a hay bale and a grain sack. Writes karaoke/web/static/turkeys/: walk_0, walk_1, peck, gobble, jump, confused
(one frame for all: the body in the same place, so nothing jumps when they change), bale, sack, cat_judge — cut,
without the faint glow around the drawings, scaled down."""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
SRC = HERE / "turkeys"
OUT = HERE.parent / "karaoke" / "web" / "static" / "turkeys"
GLOW = 48          # alpha below this is the glow the generator paints around a drawing, not the drawing
FRAMES = ["walk_0", "walk_1", "peck", "gobble", "jump", "confused"]


def clean(im: Image.Image) -> Image.Image:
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
    """Where the turkey's body is: the middle of its chestnut-brown pixels (the tail is pink and cream, the head
    bluish white)."""
    a = np.asarray(im.convert("RGBA")).astype(int)
    r, g, b_, al = a[..., 0], a[..., 1], a[..., 2], a[..., 3]
    brown = (r > 90) & (r < 200) & (g > 30) & (g < 110) & (b_ > 15) & (b_ < 90) & (r - g > 45)
    ys, xs = np.nonzero(brown & (al > 200))
    return float(xs.mean()), float(ys.mean())


def scaled(im: Image.Image, *, height: int) -> Image.Image:
    k = height / im.height
    return im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.LANCZOS)


def save(im: Image.Image, name: str) -> None:
    im.save(OUT / f"{name}.png", optimize=True)
    print(f"{name}.png: {im.width}×{im.height}, {(OUT / f'{name}.png').stat().st_size // 1024} КБ")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    sheet = clean(Image.open(SRC / "turkeys.png"))
    cw, ch = sheet.width // 3, sheet.height // 2
    cells = [sheet.crop((x, y, x + cw, y + ch)) for y in (0, ch) for x in (0, cw, 2 * cw)]
    centres = [body(c) for c in cells]
    feet = [box(c)[3] for c in cells]
    # across: the body in one place; up and down: the feet on one line (the jump: its body where the others' is,
    # a little higher — it is in the air)
    mx = np.mean([c[0] for c in centres])
    line = np.mean(feet[:2])
    body_y = np.mean([centres[i][1] + line - feet[i] for i in (0, 1)])
    m = cw // 4
    moved = []
    for i, (c, (cx, cy)) in enumerate(zip(cells, centres)):
        canvas = Image.new("RGBA", (cw + 2 * m, ch + 2 * m), (0, 0, 0, 0))
        dy = line - feet[i] if FRAMES[i] != "jump" else body_y - cy - ch * 0.05
        canvas.alpha_composite(c, (m + round(mx - cx), m + round(dy)))
        moved.append(canvas)
    # one frame for all, its bottom on the walking feet (the jump's tucked legs are above it)
    walk = union(box(q) for q in moved[:2])
    b = pad(union(box(q) for q in moved), 4, cw + 2 * m, ch + 2 * m)
    b = (b[0], b[1], b[2], walk[3] + 2)
    for name, q in zip(FRAMES, moved):
        save(scaled(q.crop(b), height=300), name)
    props = clean(Image.open(SRC / "props.png"))
    half = props.width // 2
    for name, part in (("bale", props.crop((0, 0, half, props.height))), ("sack", props.crop((half, 0, props.width, props.height)))):
        save(scaled(part.crop(pad(box(part), 2, part.width, part.height)), height=256), name)
    cat = clean(Image.open(SRC / "cat_judge.png"))
    save(scaled(cat.crop(pad(box(cat), 4, cat.width, cat.height)), height=480), "cat_judge")


if __name__ == "__main__":
    main()
