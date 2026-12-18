"""Охота (the hunt, static/hunt.js): the phone is a gun. Its top edge is the barrel; the phone reports how it is turned
(Android's game rotation vector: a quaternion, no compass) and the server works out the point of the TV it aims at.

The gyroscope knows how the phone is turned but not where the TV is. The TV shows four ammo crates in its corners, each
with a sticker (a black ring around 3×3 cells on a white margin). Reloading is turning the phone's back camera to the
TV: one still frame shows where the stickers are, i.e. in which directions from the phone the corners of the screen
lie. Directions from one point to a plane map onto it projectively, so a homography from those directions (projected
onto a plane across the view) to the screen is the whole calibration — it takes in the TV's size, the distance and
the player sitting off to the side. From then on: barrel direction → that plane → the homography → the screen point.

The player is taken to stand still and only turn the phone: a hand moving 10 cm moves the aim about as much on the
screen, so the TV shows a crosshair and the ducks are a little bigger to hit than to see. Each reload recalibrates, so
the gyroscope's slow drift never builds up."""
from __future__ import annotations

import io
import math
from dataclasses import dataclass

import numpy as np
from scipy import ndimage
from scipy.spatial import ConvexHull, QhullError

# The stickers: 1 = black, row by row. No two alike however turned (4+ cells differ), nor one like itself turned:
# the camera tells which crate it sees and which way up, so one misread cell is still read right.
CODES = ((0, 0, 1, 1, 1, 1, 0, 1, 0), (1, 1, 1, 0, 1, 0, 0, 0, 1), (0, 1, 1, 0, 0, 1, 0, 1, 1), (0, 1, 1, 1, 0, 0, 1, 0, 1))
GRID = 5                 # cells across the black ring (the 3×3 code inside); a white margin of one cell around it
MAX_ERR = 0.03           # a calibration whose corners miss their places by more (of the screen) is a misreading
MIN_MARKERS = 2
BARREL = np.array([0.0, 1.0, 0.0])   # the phone's top edge (Android's device axes: x right, y up, z out of the screen)


def sticker(i: int) -> list[list[int]]:
    """Sticker i as GRID×GRID cells (1 = black): the ring and the code inside, for the page to draw."""
    code = CODES[i]
    return [[1 if r in (0, GRID - 1) or c in (0, GRID - 1) else code[(r - 1) * 3 + c - 1] for c in range(GRID)]
            for r in range(GRID)]


# --- geometry -------------------------------------------------------------------------------------------------------

def homography(src: np.ndarray, dst: np.ndarray) -> np.ndarray:
    """The 3×3 H with dst ~ H·src, least squares over 4+ point pairs (normalized DLT)."""
    def norm(p):
        c = p.mean(0)
        s = math.sqrt(2) / max(np.sqrt(((p - c) ** 2).sum(1)).mean(), 1e-12)
        return np.array([[s, 0, -s * c[0]], [0, s, -s * c[1]], [0, 0, 1]])
    src, dst = np.asarray(src, float), np.asarray(dst, float)
    ts, td = norm(src), norm(dst)
    s = (ts @ np.column_stack([src, np.ones(len(src))]).T).T
    d = (td @ np.column_stack([dst, np.ones(len(dst))]).T).T
    rows = []
    for (x, y, _), (u, v, _) in zip(s, d):
        rows.append([-x, -y, -1, 0, 0, 0, u * x, u * y, u])
        rows.append([0, 0, 0, -x, -y, -1, v * x, v * y, v])
    h = np.linalg.svd(np.array(rows))[2][-1].reshape(3, 3)
    h = np.linalg.inv(td) @ h @ ts
    return h / h[2, 2]


def project(h: np.ndarray, pts: np.ndarray) -> np.ndarray:
    p = np.column_stack([pts, np.ones(len(pts))]) @ h.T
    return p[:, :2] / p[:, 2:3]


def rotation(q) -> np.ndarray:
    """The rotation matrix (device → world) of a quaternion [w, x, y, z]."""
    w, x, y, z = np.asarray(q, float) / max(np.linalg.norm(q), 1e-12)
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def _area(q: np.ndarray) -> float:
    x, y = q[:, 0], q[:, 1]
    return 0.5 * float((x * np.roll(y, -1) - np.roll(x, -1) * y).sum())


@dataclass
class Camera:
    """The phone's back camera for one frame: size, intrinsics (pixels of that frame) and how its sensor is turned
    in the phone (Android's SENSOR_ORIENTATION: the clockwise turn that makes the picture upright)."""
    w: int
    h: int
    fx: float
    fy: float
    cx: float
    cy: float
    rot: int = 90

    def directions(self, pts: np.ndarray) -> np.ndarray:
        """Frame points → unit directions in the phone's axes (the back camera looks along −z)."""
        x = (pts[:, 0] - self.cx) / self.fx
        y = (pts[:, 1] - self.cy) / self.fy
        r = self.rot % 360
        if r == 90:
            x, y = -y, x
        elif r == 180:
            x, y = -x, -y
        elif r == 270:
            x, y = y, -x
        d = np.column_stack([x, -y, -np.ones(len(x))])        # upright picture: right = +x, down = −y
        return d / np.linalg.norm(d, axis=1, keepdims=True)


# --- the stickers in a camera frame ----------------------------------------------------------------------------------

def gray_of(jpeg: bytes, max_side: int = 2600) -> np.ndarray:
    """A JPEG (the phone's frame) → grey levels; refuses absurd sizes."""
    from PIL import Image

    im = Image.open(io.BytesIO(jpeg))
    if max(im.size) > max_side:
        raise ValueError("frame too large")
    return np.asarray(im.convert("L"), dtype=np.float32)


def _quad(pts: np.ndarray) -> np.ndarray | None:
    """The four corners of a dark blob that is a quadrilateral, clockwise on the frame (y down), or None."""
    try:
        hull = ConvexHull(pts)
    except (QhullError, ValueError):
        return None
    v = pts[hull.vertices]
    p1 = v[np.argmax(((v - v.mean(0)) ** 2).sum(1))]
    p3 = v[np.argmax(((v - p1) ** 2).sum(1))]
    d = p3 - p1
    side = d[0] * (v[:, 1] - p1[1]) - d[1] * (v[:, 0] - p1[0])
    if side.max() <= 0 or side.min() >= 0:
        return None
    q = np.array([p1, v[np.argmax(side)], p3, v[np.argmin(side)]])
    if _area(q) < 0:
        q = q[::-1]
    return q if _area(q) >= 0.85 * hull.volume else None          # 2-D hull "volume" is its area


_CELLS = np.array([[c + 0.5, r + 0.5] for r in range(GRID) for c in range(GRID)])
_RING = np.array([r in (0, GRID - 1) or c in (0, GRID - 1) for r in range(GRID) for c in range(GRID)])
_MARGIN = np.array([p for j in range(GRID) for p in ((j + 0.5, -0.45), (j + 0.5, GRID + 0.45),
                                                     (-0.45, j + 0.5), (GRID + 0.45, j + 0.5))])
_SUB = np.array([[dx, dy] for dx in (-0.22, 0, 0.22) for dy in (-0.22, 0, 0.22)])
_SQUARE = np.array([[0, 0], [GRID, 0], [GRID, GRID], [0, GRID]], float)


def _sample(g: np.ndarray, h: np.ndarray, pts: np.ndarray) -> np.ndarray:
    p = project(h, pts)
    return ndimage.map_coordinates(g, [p[:, 1], p[:, 0]], order=1, mode="nearest")


def _read(g: np.ndarray, quad: np.ndarray) -> tuple[int, np.ndarray, float] | None:
    """Which sticker the quadrilateral is (its corners from the sticker's own top left) and how clear, or None."""
    h = homography(_SQUARE, quad)
    cells = _sample(g, h, (_CELLS[:, None, :] + _SUB[None, :, :]).reshape(-1, 2)).reshape(len(_CELLS), -1).mean(1)
    white = float(np.median(_sample(g, h, _MARGIN)))
    black = float(np.median(cells[_RING]))
    if white - black < 25:
        return None
    thr = (white + black) / 2
    if (cells[_RING] >= thr).sum() > 1 or (_sample(g, h, _MARGIN) < thr).mean() > 0.25:
        return None
    seen = (cells.reshape(GRID, GRID)[1:-1, 1:-1] < thr).astype(int)
    best = []
    for i, code in enumerate(CODES):
        c = np.array(code).reshape(3, 3)
        for r in range(4):
            best.append((int((np.rot90(c, -r) != seen).sum()), i, r))
    best.sort()
    dist, i, r = best[0]
    if dist > 1 or best[1][0] <= dist:
        return None
    # the code seen turned r quarters clockwise: the sticker's own top left is corner r
    return i, np.roll(quad, -r, axis=0), white - black


def detect(g: np.ndarray) -> dict[int, np.ndarray]:
    """The stickers in a grey frame: {sticker: its ring's 4 outer corners (frame pixels, x y), from its top left,
    clockwise}."""
    h, w = g.shape
    win = max(15, min(h, w) // 10) | 1
    mean = ndimage.uniform_filter(g, win)
    dark = g < mean - np.maximum(10.0, 0.12 * mean)
    lab, _n = ndimage.label(dark, structure=np.ones((3, 3)))
    least, most = max(10, min(h, w) // 70), 0.6 * min(h, w)
    found: dict[int, tuple[np.ndarray, float]] = {}
    for k, sl in enumerate(ndimage.find_objects(lab), 1):
        if sl is None:
            continue
        bh, bw = sl[0].stop - sl[0].start, sl[1].stop - sl[1].start
        if min(bh, bw) < least or max(bh, bw) > most or max(bh, bw) > 3 * min(bh, bw):
            continue
        m = lab[sl] == k
        ys, xs = np.nonzero(m & ~ndimage.binary_erosion(m))
        if len(xs) < 12:
            continue
        cx, cy = xs + sl[1].start, ys + sl[0].start
        pts = np.concatenate([np.column_stack([cx + dx, cy + dy]) for dx in (-0.5, 0.5) for dy in (-0.5, 0.5)])
        quad = _quad(pts.astype(float))
        if quad is None:
            continue
        hit = _read(g, quad)
        if hit and (hit[0] not in found or hit[2] > found[hit[0]][1]):
            found[hit[0]] = (hit[1], hit[2])
    return {i: c for i, (c, _s) in found.items()}


# --- the calibration and the aim ------------------------------------------------------------------------------------

def _basis(c: np.ndarray) -> np.ndarray:
    a = np.array([0.0, 0.0, 1.0]) if abs(c[2]) < 0.9 else np.array([1.0, 0.0, 0.0])
    e1 = np.cross(a, c)
    e1 /= np.linalg.norm(e1)
    return np.array([e1, np.cross(c, e1), c])


@dataclass
class Gun:
    """One phone's calibration: barrel direction (world) → screen point (0…1 of the game's width and height)."""
    basis: np.ndarray            # rows: two axes across the view and the view's centre (the screen's direction)
    h: np.ndarray                # that plane → the screen
    sign: float                  # which side of the plane's horizon the screen is on (for directions far off)
    err: float                   # how far the corners missed their places (of the screen)
    seen: int                    # stickers it was made from

    @property
    def center(self) -> list[float]:
        return [round(float(v), 4) for v in self.basis[2]]

    def aim(self, q, axis: np.ndarray = BARREL) -> tuple[float, float] | None:
        """The screen point the barrel points at with the phone turned so (None: nowhere near the screen)."""
        p = self.basis @ (rotation(q) @ axis)
        if p[2] < 0.3:                                       # 70°+ off the screen's direction
            return None
        s = self.h @ np.array([p[0] / p[2], p[1] / p[2], 1.0])
        if s[2] * self.sign <= 1e-9:
            return None
        x, y = s[0] / s[2], s[1] / s[2]
        if not (-0.6 <= x <= 1.6 and -0.6 <= y <= 1.6):
            return None
        return float(x), float(y)


def calibrate(found: dict[int, np.ndarray], marks: dict[int, list], cam: Camera, q) -> tuple[Gun | None, int]:
    """A gun from one frame: the stickers found in it, where the page drew them ({sticker: 4 corners, 0…1 of the
    screen, from its top left clockwise}) and how the phone was turned. (None, n) when it cannot be trusted."""
    ids = [i for i in sorted(found) if i in marks]
    if len(ids) < MIN_MARKERS:
        return None, len(ids)
    world = {i: (rotation(q) @ cam.directions(np.asarray(found[i], float)).T).T for i in ids}
    screen = {i: np.asarray(marks[i], float).reshape(4, 2) for i in ids}

    def fit(use: list[int]) -> Gun | None:
        dirs = np.concatenate([world[i] for i in use])
        dst = np.concatenate([screen[i] for i in use])
        c = dirs.mean(0)
        b = _basis(c / np.linalg.norm(c))
        p = dirs @ b.T
        if (p[:, 2] <= 0.2).any():
            return None
        uv = p[:, :2] / p[:, 2:3]
        h = homography(uv, dst)
        s = np.column_stack([uv, np.ones(len(uv))]) @ h.T
        if not ((s[:, 2] > 0).all() or (s[:, 2] < 0).all()):
            return None
        m = uv.mean(0)
        e = 1e-3 * max(np.ptp(uv[:, 0]), np.ptp(uv[:, 1]), 1e-6)
        j = project(h, np.array([m, m + [e, 0], m + [0, e]]))
        du, dv = j[1] - j[0], j[2] - j[0]
        if du[0] * dv[1] - du[1] * dv[0] <= 0:                    # mirrored: no camera sees the screen so
            return None
        err = float(np.abs(s[:, :2] / s[:, 2:3] - dst).max())
        return Gun(b, h, float(np.sign(s[0, 2])), err, len(use))

    tries = [ids] + ([[j for j in ids if j != i] for i in ids] if len(ids) >= 3 else [])
    guns = [g for g in (fit(u) for u in tries) if g is not None]
    if not guns:
        return None, len(ids)
    best = min(guns, key=lambda g: (g.err > MAX_ERR, -g.seen, g.err))
    return (best if best.err <= MAX_ERR else None), len(ids)
