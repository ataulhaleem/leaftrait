"""Synthetic scans with leaves of exactly known size, drawn like a 300-dpi flatbed scan:
light background, 2 cm black grid, olive-green leaves with anti-aliased edges, JPEG-compressed."""
from __future__ import annotations

import math
from pathlib import Path

import cv2
import numpy as np

DPI = 300
PX_CM = DPI / 2.54          # 118.11 px per cm
LEAF_BGR = (60, 125, 105)   # olive green, like the dried leaves
PETIOLE_BGR = (70, 80, 150)  # reddish
SS = 4                      # supersampling for smooth edges


def blank(w_cm=20.0, h_cm=30.0, grid_cm=2.0):
    W, H = int(w_cm * PX_CM), int(h_cm * PX_CM)
    img = np.full((H, W, 3), 232, np.uint8)
    step = grid_cm * PX_CM
    for k in range(1, int(W / step) + 1):
        x = int(round(k * step))
        cv2.line(img, (x, 0), (x, H - 1), (25, 25, 25), 4)
    for k in range(1, int(H / step) + 1):
        y = int(round(k * step))
        cv2.line(img, (0, y), (W - 1, y), (25, 25, 25), 4)
    # a lighter "plastic sleeve" area where leaves sit, like the real scans
    cv2.rectangle(img, (int(1.5 * PX_CM), int(1.5 * PX_CM)), (W - int(1.5 * PX_CM), H - int(1.5 * PX_CM)), (226, 226, 228), -1)
    return img


def paint(img, poly_cm: np.ndarray, colour, origin_cm, holes_cm=()):
    """Fill a polygon (cm, relative to origin) with anti-aliased edges; holes are left unpainted."""
    pts = (np.asarray(poly_cm) + origin_cm) * PX_CM
    x0, y0 = np.floor(pts.min(0)).astype(int) - 3
    x1, y1 = np.ceil(pts.max(0)).astype(int) + 3
    m = np.zeros(((y1 - y0) * SS, (x1 - x0) * SS), np.uint8)
    cv2.fillPoly(m, [np.round((pts - [x0, y0]) * SS).astype(np.int32)], 255)
    for hole in holes_cm:
        hp = (np.asarray(hole) + origin_cm) * PX_CM
        cv2.fillPoly(m, [np.round((hp - [x0, y0]) * SS).astype(np.int32)], 0)
    alpha = cv2.resize(m, (x1 - x0, y1 - y0), interpolation=cv2.INTER_AREA).astype(np.float32)[..., None] / 255
    roi = img[y0:y1, x0:x1].astype(np.float32)
    img[y0:y1, x0:x1] = (roi * (1 - alpha) + np.array(colour, np.float32) * alpha).astype(np.uint8)


def polygon_area(p):
    p = np.asarray(p)
    return 0.5 * abs(np.dot(p[:, 0], np.roll(p[:, 1], 1)) - np.dot(p[:, 1], np.roll(p[:, 0], 1)))


def circle(r, n=2000):
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    return np.column_stack([r * np.cos(t), r * np.sin(t)])


def ellipse(a, b, angle_deg=0.0, n=2000):
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    p = np.column_stack([a * np.cos(t), b * np.sin(t)])
    c, s = math.cos(math.radians(angle_deg)), math.sin(math.radians(angle_deg))
    return p @ np.array([[c, s], [-s, c]])


def toothed(r, teeth, depth, n=4000):
    """Circle-like blade with `teeth` rounded teeth of peak-to-valley `depth` (cm)."""
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    rr = r + depth / 2 * np.cos(teeth * t)
    return np.column_stack([rr * np.cos(t), rr * np.sin(t)])


def rect(w, h):
    return np.array([[-w / 2, -h / 2], [w / 2, -h / 2], [w / 2, h / 2], [-w / 2, h / 2]], float)


# --------------------------------------------------------------------------- test scenes

def chart_srgb() -> np.ndarray:
    """The 24 reference colours of the ColorChecker Classic as 8-bit sRGB (from OpenCV's table)."""
    m = cv2.ccm.ColorCorrectionModel(np.full((24, 1, 3), 0.5), cv2.ccm.COLORCHECKER_MACBETH)
    m.setColorSpace(cv2.ccm.COLOR_SPACE_SRGB)
    m.compute()
    lin = np.asarray(m.getRefLinearRGB()).reshape(24, 3)
    return np.clip(255 * np.where(lin <= 0.0031308, 12.92 * lin, 1.055 * np.clip(lin, 0, None) ** (1 / 2.4) - 0.055), 0, 255)


def draw_chart(img, origin_cm, patch_cm=0.9, gap_cm=0.2):
    """A 6 x 4 colour chart on a black card, top-left patch at origin_cm."""
    ps, gap = patch_cm * PX_CM, gap_cm * PX_CM
    x0, y0 = origin_cm[0] * PX_CM, origin_cm[1] * PX_CM
    cv2.rectangle(img, (int(x0 - 1.5 * gap), int(y0 - 1.5 * gap)),
                  (int(x0 + 6 * (ps + gap) + 0.5 * gap), int(y0 + 4 * (ps + gap) + 0.5 * gap)), (20, 20, 20), -1)
    for i, rgb in enumerate(chart_srgb()):
        r, k = divmod(i, 6)
        x, y = int(x0 + k * (ps + gap)), int(y0 + r * (ps + gap))
        cv2.rectangle(img, (x, y), (int(x + ps), int(y + ps)), tuple(int(round(v)) for v in rgb[::-1]), -1)


def colour_cast(img, gains_bgr=(1.0, 1.0, 1.0), brightness=1.0):
    """Scanner colour cast: a gain per channel in linear RGB."""
    x = img.astype(np.float32) / 255
    lin = np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4) * np.array(gains_bgr, np.float32) * brightness
    lin = np.clip(lin, 0, 1)
    return np.round(255 * np.where(lin <= 0.0031308, 12.92 * lin, 1.055 * lin ** (1 / 2.4) - 0.055)).astype(np.uint8)


def scene(path: Path, jpeg_quality=90, chart=False, cast=None) -> list[dict]:
    """Write one synthetic scan and return the true values of its leaves, in reading order.
    chart: add a colour chart between the leaves; cast: (gains_bgr, brightness) applied to the whole scan."""
    img = blank()
    truth = []

    # 1: circle r = 1 cm
    p = circle(1.0); paint(img, p, LEAF_BGR, (5, 5))
    truth.append({"name": "circle", "area_cm2": polygon_area(p), "teeth": 0, "petiole_mm": 0})
    # 2: ellipse 3 x 1.5 cm, rotated 30 deg
    p = ellipse(1.5, 0.75, 30); paint(img, p, LEAF_BGR, (14, 5))
    truth.append({"name": "ellipse", "area_cm2": polygon_area(p), "teeth": 0, "petiole_mm": 0,
                  "length_cm": 3.0, "width_cm": 1.5})
    # 3: rectangle blade 1 x 3 cm with a 0.8 mm x 6 mm petiole below it
    blade = rect(1.0, 3.0); pet = rect(0.08, 0.6) + [0, 1.5 + 0.3]
    paint(img, blade, LEAF_BGR, (5, 14)); paint(img, pet, PETIOLE_BGR, (5, 14))
    truth.append({"name": "blade+petiole", "area_cm2": polygon_area(blade) + polygon_area(pet),
                  "blade_area_cm2": polygon_area(blade), "petiole_mm": 6.0, "teeth": 0})
    # 4: toothed blade, 14 teeth of 0.6 mm depth
    p = toothed(1.2, 14, 0.06); paint(img, p, LEAF_BGR, (14, 14))
    truth.append({"name": "toothed", "area_cm2": polygon_area(p), "teeth": 14, "petiole_mm": 0})
    # 5: disc r = 1.4 cm with a hole r = 0.3 cm
    p, hole = circle(1.4), circle(0.3) + [0.4, 0.2]
    paint(img, p, LEAF_BGR, (5, 24), holes_cm=[hole])
    truth.append({"name": "holed", "area_cm2": polygon_area(p), "hole_cm2": polygon_area(hole), "teeth": 0,
                  "petiole_mm": 0})
    # 6: small leaf, 0.5 x 0.25 cm ellipse (about 0.1 cm2)
    p = ellipse(0.25, 0.125); paint(img, p, LEAF_BGR, (14, 24))
    truth.append({"name": "small", "area_cm2": polygon_area(p), "teeth": 0, "petiole_mm": 0})

    if chart:
        draw_chart(img, (6.9, 17.4))
    if cast is not None:
        img = colour_cast(img, *cast)
    noise = np.random.default_rng(0).normal(0, 2.0, img.shape)  # mild scanner noise
    img = np.clip(img + noise, 0, 255).astype(np.uint8)
    cv2.imwrite(str(path), img, [cv2.IMWRITE_JPEG_QUALITY, jpeg_quality])
    return truth


def random_scene(path: Path, rng: np.random.Generator, n_leaves: int = 6) -> list[dict]:
    """A scan with randomly sized, rotated, toothed and stalked leaves; returns the truth per leaf
    in LeafTrait's reading order (rows of 5 cm, then left to right). Leaf sizes 0.2 - 15 cm2."""
    img = blank()
    truth = []
    slots = [(5.0, 5.0 + 9.0 * k) for k in range(3)] + [(14.0, 5.0 + 9.0 * k) for k in range(3)]
    slots = sorted(slots[:n_leaves], key=lambda s: (s[1], s[0]))
    for cx, cy in slots:
        kind = rng.choice(["ellipse", "toothed", "stalked"])
        area_target = float(np.exp(rng.uniform(np.log(0.2), np.log(15))))
        aspect = float(rng.uniform(1.0, 3.0)) if kind != "toothed" else float(rng.uniform(1.0, 1.4))
        b = math.sqrt(area_target / (math.pi * aspect)); a = aspect * b
        ang = float(rng.uniform(0, 180))
        t = {"kind": kind, "teeth": 0, "petiole_mm": 0.0}
        if kind == "toothed":
            n_t = int(rng.integers(8, 22)); depth = float(rng.uniform(0.03, 0.08))
            tt = np.linspace(0, 2 * np.pi, 4000, endpoint=False)
            rr = 1 + depth / (2 * b) * np.cos(n_t * tt)
            p = np.column_stack([a * rr * np.cos(tt), b * rr * np.sin(tt)])
            c, s = math.cos(math.radians(ang)), math.sin(math.radians(ang))
            p = p @ np.array([[c, s], [-s, c]])
            t["teeth"] = n_t
        else:
            p = ellipse(a, b, ang)
        paint(img, p, LEAF_BGR, (cx, cy))
        t["area_cm2"] = polygon_area(p)
        t["blade_area_cm2"] = t["area_cm2"]
        if kind == "stalked":
            L = float(rng.uniform(0.3, 1.0)); w = float(rng.uniform(0.05, 0.12))
            c, s = math.cos(math.radians(ang)), math.sin(math.radians(ang))
            stalk = rect(L, w) + [a + L / 2 - 0.02, 0]  # overlaps the blade by 0.2 mm
            stalk = stalk @ np.array([[c, s], [-s, c]])
            paint(img, stalk, PETIOLE_BGR, (cx, cy))
            # area of the stalk outside the blade, from a fine raster of both shapes
            t["area_cm2"] = _union_area([p, stalk])
            t["petiole_mm"] = L * 10 - 0.2
        truth.append(t)
    noise = rng.normal(0, rng.uniform(1, 3), img.shape)
    img = np.clip(img + noise, 0, 255).astype(np.uint8)
    cv2.imwrite(str(path), img, [cv2.IMWRITE_JPEG_QUALITY, int(rng.integers(70, 96))])
    return truth


def _union_area(polys, res=400) -> float:
    """Area (cm2) of the union of polygons, rasterised at `res` px per cm."""
    allp = np.vstack(polys)
    lo = allp.min(0) - 0.1
    size = np.ceil((allp.max(0) + 0.1 - lo) * res).astype(int)
    m = np.zeros((size[1], size[0]), np.uint8)
    for p in polys:
        cv2.fillPoly(m, [np.round((p - lo) * res * 16).astype(np.int32)], 255, shift=4)
    return cv2.countNonZero(m) / res ** 2
