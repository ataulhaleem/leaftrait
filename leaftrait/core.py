"""LeafTrait core: find leaves in flatbed scans and measure their geometry and colour.

Pixel work is done by OpenCV (C++), so Python only orchestrates.
One row is produced per leaf.
"""
from __future__ import annotations

import math
import os
import threading
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from . import colour as col
from . import traits as tr

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp"}


@dataclass
class Settings:
    grid_cm: float | None = 2.0     # real size of one grid square; None = do not use the grid
    px_per_cm: float | None = None  # fixed scale; overrides grid detection when given
    min_leaf_cm2: float = 0.05      # smaller blobs are ignored (dust, ink specks)
    min_core_mm: float = 1.5        # a leaf must contain a solid patch at least this wide
    min_solidity: float = 0.75      # below this a leaf gets a qc_flag (folded / torn / merged)
    sat_min: int = 30               # minimum HSV saturation (0-255) for a pixel to count as leaf
    val_max: int = 235              # brighter pixels are background / paper
    val_min: int = 25               # darker pixels are grid lines / ink
    ocr: bool = False               # read label text into the metadata column
    petiole_max_width_mm: float = 2.0  # thinner parts at least 1.5 mm long count as petiole
    tooth_min_depth_mm: float = 0.25   # smaller bumps on the margin are not counted as teeth
    margin_smooth_mm: float = 1.0      # scale of the smooth reference outline for teeth
    efd_harmonics: int = 20            # elliptic Fourier harmonics for the shape export
    thumbs: bool = True                # with overlay_dir: also save one small picture per leaf
    colour_ref: str = "auto"           # colour calibration: auto (card, else paper), card, paper or none
    paper_L: float = 90.0              # paper reference: the paper is mapped to neutral grey of this L*


def list_images(folder: str | Path) -> list[Path]:
    folder = Path(folder)
    return sorted(p for p in folder.rglob("*") if p.suffix.lower() in IMAGE_EXTS and p.is_file())


# --------------------------------------------------------------------------- scale

def _period(profile: np.ndarray, lo: int = 40, hi: int = 600) -> tuple[float, float]:
    """Dominant spacing (px) of repeating dark lines in a 1-D profile, via autocorrelation.
    Returns (period_px, strength 0-1)."""
    x = profile.astype(np.float64)
    x = x - x.mean()
    if not x.any():
        return float("nan"), 0.0
    n = len(x)
    f = np.fft.rfft(x, 2 * n)
    ac = np.fft.irfft(f * np.conj(f))[:n]
    ac /= ac[0]
    hi = min(hi, n // 3)
    seg = ac[lo:hi]
    if seg.size < 3:
        return float("nan"), 0.0
    # first local maximum that is nearly as strong as the best one (avoids 2x, 3x the period)
    peaks = [i for i in range(1, len(seg) - 1) if seg[i] >= seg[i - 1] and seg[i] > seg[i + 1]]
    strong = [i for i in peaks if seg[i] >= 0.8 * seg.max()]
    k = (strong[0] if strong else int(np.argmax(seg))) + lo
    # parabolic refinement for sub-pixel period
    if 0 < k < n - 1:
        a, b, c = ac[k - 1], ac[k], ac[k + 1]
        d = a - 2 * b + c
        k = k + (float(np.clip(0.5 * (a - c) / d, -0.5, 0.5)) if d < 0 else 0.0)
    return float(k), float(seg.max())


def grid_lines(hsv: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Masks (0/1) of long, thin, dark vertical and horizontal lines: the printed grid.
    Leaves (large dark areas) and label text (short strokes) are not included."""
    v = hsv[..., 2]
    H, W = v.shape
    # thin dark features: black-hat = closing - image (large dark leaves give ~0 inside)
    bh = cv2.morphologyEx(v, cv2.MORPH_BLACKHAT, cv2.getStructuringElement(cv2.MORPH_RECT, (15, 15)))
    thin = (bh > 60).astype(np.uint8)
    L = max(31, min(H, W) // 12)
    vert = cv2.morphologyEx(thin, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, L)))
    horz = cv2.morphologyEx(thin, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (L, 1)))
    return vert, horz


def grid_period_px(vert: np.ndarray, horz: np.ndarray) -> tuple[float, float]:
    """Spacing of the grid in pixels, averaged over x and y. Returns (period, strength)."""
    px, sx = _period(vert.sum(axis=0))
    py, sy = _period(horz.sum(axis=1))
    vals = [(p, st) for p, st in ((px, sx), (py, sy)) if st > 0.2 and math.isfinite(p)]
    if not vals:
        return float("nan"), 0.0
    if len(vals) == 2 and abs(vals[0][0] - vals[1][0]) / max(vals[0][0], vals[1][0]) > 0.05:
        vals = [max(vals, key=lambda t: t[1])]  # disagree: trust the stronger axis
    return float(np.mean([p for p, _ in vals])), float(np.mean([st for _, st in vals]))


# --------------------------------------------------------------------------- segmentation

def leaf_mask(bgr: np.ndarray, hsv: np.ndarray, st: Settings, core_px: float = 17,
              exclude: np.ndarray | None = None) -> np.ndarray:
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    m = (s >= st.sat_min) & (v <= st.val_max) & (v >= st.val_min)
    m &= ~((h >= 95) & (h <= 135))          # blue ink / printed links
    m &= ~((h >= 20) & (h <= 34) & (v > 200))  # yellow highlighter
    if exclude is not None:
        m &= exclude == 0                        # grid lines and their colour fringes
    m = m.astype(np.uint8) * 255
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    # smooth the outline so the perimeter is not inflated by pixel staircase
    m = cv2.GaussianBlur(m, (5, 5), 0)
    _, m = cv2.threshold(m, 127, 255, cv2.THRESH_BINARY)
    # keep only blobs with a solid core: drops thin colour fringes along grid lines
    # (scanner artefact) while keeping thin petioles attached to a leaf blade
    k = max(3, int(core_px) | 1)
    seed = cv2.erode(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    n, lab = cv2.connectedComponents(m, connectivity=8)
    keep = np.zeros(n, bool)
    keep[np.unique(lab[seed > 0])] = True
    keep[0] = False
    return np.where(keep[lab], 255, 0).astype(np.uint8)


def _feret(hull: np.ndarray) -> tuple[float, float, float]:
    """Max Feret length, width perpendicular to it, and its angle (deg) from a convex hull."""
    pts = hull.reshape(-1, 2).astype(np.float64)
    if len(pts) < 2:
        return 0.0, 0.0, 0.0
    d = pts[:, None, :] - pts[None, :, :]
    dist2 = (d ** 2).sum(-1)
    i, j = np.unravel_index(np.argmax(dist2), dist2.shape)
    axis = pts[j] - pts[i]
    length = math.sqrt(dist2[i, j])
    u = axis / length
    nrm = np.array([-u[1], u[0]])
    proj = pts @ nrm
    width = float(proj.max() - proj.min())
    angle = math.degrees(math.atan2(u[1], u[0])) % 180
    return length, width, angle


# --------------------------------------------------------------------------- measurement

def measure_image(path: str | Path, st: Settings | None = None, overlay_dir: str | Path | None = None) -> list[dict]:
    st = st or Settings()
    path = Path(path)
    bgr = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if bgr is None:
        return [{"file": path.name, "path": str(path), "error": "could not read image"}]
    H, W = bgr.shape[:2]
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)

    # scale
    vert, horz = grid_lines(hsv)
    lines = cv2.dilate(vert | horz, np.ones((9, 9), np.uint8))  # line + fringe either side
    period, strength = grid_period_px(vert, horz) if st.grid_cm else (float("nan"), 0.0)
    if st.px_per_cm:
        px_cm, scale_src = st.px_per_cm, "fixed"
    elif st.grid_cm and math.isfinite(period):
        px_cm, scale_src = period / st.grid_cm, "grid"
    else:
        px_cm, scale_src = float("nan"), "none"
    cm = (lambda p: p / px_cm) if math.isfinite(px_cm) else (lambda p: float("nan"))
    cm2 = (lambda a: a / px_cm ** 2) if math.isfinite(px_cm) else (lambda a: float("nan"))

    # colour chart (if any): always looked for, so that its patches are never taken for leaves
    card = col.find_card(bgr)
    excl = lines
    if card is not None:
        excl = lines | col.card_mask(bgr.shape, card.box, int(0.4 * px_cm) if math.isfinite(px_cm) else 50)

    core_px = st.min_core_mm / 10 * px_cm if math.isfinite(px_cm) else 17
    mask = leaf_mask(bgr, hsv, st, core_px, exclude=excl)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    min_px = st.min_leaf_cm2 * px_cm ** 2 if math.isfinite(px_cm) else 2000
    leaves = []
    for c in contours:
        a = cv2.contourArea(c)
        if a < min_px:
            continue
        x, y, w, h = cv2.boundingRect(c)
        if x <= 1 or y <= 1 or x + w >= W - 1 or y + h >= H - 1:
            continue  # touches scan edge: usually scanner artefact
        leaves.append(c)
    # reading order: top-to-bottom, then left-to-right (rows of ~1/6 image height)
    leaves.sort(key=lambda c: (int(cv2.boundingRect(c)[1] // (H / 6)), cv2.boundingRect(c)[0]))

    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)
    text_boxes = read_text(bgr) if st.ocr else []
    all_leaves = np.zeros((H, W), np.uint8)
    cv2.drawContours(all_leaves, leaves, -1, 255, thickness=cv2.FILLED)
    bg_sel = tr.background_pixels(hsv, all_leaves, excl)
    bg = tr.background_lab(lab, bg_sel)
    card_ok = card is not None and card.method == "card"
    cal_flag = ""
    if card_ok and st.colour_ref in ("auto", "card"):
        cal = card
    elif st.colour_ref == "auto" or (st.colour_ref == "paper"):
        cal = col.paper_calibration(bgr, bg_sel, st.paper_L)
    else:
        cal = col.NONE
    if card is not None and not card_ok and st.colour_ref in ("auto", "card"):
        cal_flag = f"colour chart found but unusable (fit error {card.error:.1f}): " + (
            "colours referenced to paper" if cal.method == "paper" else "colours not calibrated")
    elif st.colour_ref == "card" and card is None:
        cal_flag = "no colour chart found: colours not calibrated"
    px_mm = px_cm / 10 if math.isfinite(px_cm) else 11.811  # 300 dpi if no scale (shape-only results)
    thumb_dir = Path(overlay_dir) / "thumbs" if (overlay_dir is not None and st.thumbs) else None

    rows = []
    for idx, c in enumerate(leaves, 1):
        # work on a crop around this leaf
        x, y, w, h = cv2.boundingRect(c)
        pad = int(2 * px_mm) + 5
        x0, y0, x1, y1 = max(0, x - pad), max(0, y - pad), min(W, x + w + pad), min(H, y + h + pad)
        filled = np.zeros((y1 - y0, x1 - x0), np.uint8)
        cv2.drawContours(filled, [c - [x0, y0]], -1, 255, thickness=cv2.FILLED)
        bgr_c, hsv_c, lab_c = bgr[y0:y1, x0:x1], hsv[y0:y1, x0:x1], lab[y0:y1, x0:x1]
        # sub-pixel-accurate outline from brightness (see traits.refine_edge)
        filled = tr.refine_edge(filled, lab_c[..., 0], S=hsv_c[..., 1], exclude=lines[y0:y1, x0:x1])
        cs_, _ = cv2.findContours(filled, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        if cs_:
            c = max(cs_, key=cv2.contourArea) + [x0, y0]
            leaves[idx - 1] = c  # the overlay shows the refined outline

        # areas are pixel counts of masks, so blade + petiole = leaf exactly
        area = float(cv2.countNonZero(filled))
        perim = cv2.arcLength(c, True)
        hull = cv2.convexHull(c)
        hull_m = np.zeros_like(filled)
        cv2.drawContours(hull_m, [hull - [x0, y0]], -1, 255, thickness=cv2.FILLED)
        hull_area = float(cv2.countNonZero(hull_m))
        hull_perim = cv2.arcLength(hull, True)
        length, width, angle = _feret(hull)
        (rcx, rcy), (rw, rh), _ = cv2.minAreaRect(c)
        mom = cv2.moments(c)
        cx, cy = mom["m10"] / mom["m00"], mom["m01"] / mom["m00"]
        if len(c) >= 5:
            (_, _), (e1, e2), _ = cv2.fitEllipse(c)
            major, minor = max(e1, e2), min(e1, e2)
            ecc = math.sqrt(1 - (minor / major) ** 2) if major > 0 else float("nan")
        else:
            major = minor = ecc = float("nan")

        blade, petiole = tr.split_petiole(filled, px_mm, st.petiole_max_width_mm)
        bcs, _ = cv2.findContours(blade, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        bc = max(bcs, key=cv2.contourArea) if bcs else c - [x0, y0]
        blade_area = float(cv2.countNonZero(blade))
        blade_len, blade_wid = tr.feret(bc)
        pet_area = float(cv2.countNonZero(petiole))
        if pet_area:
            ys, xs = np.nonzero(petiole)
            pet_len = tr.feret(np.column_stack([xs, ys]))[0]
        else:
            pet_len = 0.0
        teeth = tr.margin_teeth(bc, px_mm, st.margin_smooth_mm, st.tooth_min_depth_mm)
        tooth_pts = teeth.pop("_tooth_points")
        hole_m = tr.holes(filled, lab_c, bg, px_mm)
        hole_area = float(cv2.countNonZero(hole_m))

        # colour over the blade interior: petiole, holes and edge pixels (mixed with background) excluded.
        # Measured on the colour-calibrated crop (leaf finding above used the raw image).
        bgr_k = cal.apply(bgr_c)
        hsv_k = cv2.cvtColor(bgr_k, cv2.COLOR_BGR2HSV)
        lab_k = cv2.cvtColor(bgr_k, cv2.COLOR_BGR2LAB)
        inner = cv2.erode(blade, np.ones((5, 5), np.uint8))
        inner[hole_m > 0] = 0
        if cv2.countNonZero(inner) < 50:
            inner = filled
        sel = inner > 0
        b_, g_, r_ = (bgr_k[..., k][sel].astype(np.float64) for k in range(3))
        L = lab_k[..., 0][sel] * (100 / 255)
        A = lab_k[..., 1][sel].astype(np.float64) - 128
        B = lab_k[..., 2][sel].astype(np.float64) - 128
        hh = hsv_k[..., 0][sel].astype(np.float64) * 2  # degrees
        hue_mean = math.degrees(math.atan2(np.sin(np.radians(hh)).mean(), np.cos(np.radians(hh)).mean())) % 360
        tot = r_ + g_ + b_ + 1e-9
        rn, gn, bn = r_ / tot, g_ / tot, b_ / tot

        flags = []
        if hull_area and area / hull_area < st.min_solidity:
            flags.append("low solidity: folded, torn or touching something? check outline")
        if cal_flag:
            flags.append(cal_flag)

        row = {
            "file": path.name,
            "path": str(path),
            "folder": path.parent.name,
            "leaf": idx,
            "centroid_x_px": round(cx, 1),
            "centroid_y_px": round(cy, 1),
            "scale_px_per_cm": round(px_cm, 2) if math.isfinite(px_cm) else None,
            "scale_source": scale_src,
            # whole leaf (outline incl. petiole; holes not subtracted)
            "area_cm2": cm2(area),
            "perimeter_cm": cm(perim),
            "length_cm": cm(length),
            "width_cm": cm(width),
            "aspect_ratio": length / width if width else float("nan"),
            "circularity": 4 * math.pi * area / perim ** 2 if perim else float("nan"),
            "solidity": area / hull_area if hull_area else float("nan"),
            "convexity": hull_perim / perim if perim else float("nan"),
            "rectangularity": area / (rw * rh) if rw * rh else float("nan"),
            "eccentricity": ecc,
            "ellipse_major_cm": cm(major),
            "ellipse_minor_cm": cm(minor),
            "orientation_deg": angle,
            "area_px": area,
            # blade and petiole
            "blade_area_cm2": cm2(blade_area),
            "blade_length_cm": cm(blade_len),
            "blade_width_cm": cm(blade_wid),
            "blade_perimeter_cm": cm(cv2.arcLength(bc, True)),
            "petiole_found": bool(pet_area),
            "petiole_length_mm": cm(pet_len) * 10 if pet_area else 0.0,
            "petiole_area_cm2": cm2(pet_area),
            # margin (blade outline)
            **teeth,
            # damage
            "hole_area_cm2": cm2(hole_area),
            "hole_frac": hole_area / area if area else float("nan"),
            "tissue_area_cm2": cm2(area - hole_area),
            # colour (blade)
            "R_mean": r_.mean(), "G_mean": g_.mean(), "B_mean": b_.mean(),
            "R_sd": r_.std(), "G_sd": g_.std(), "B_sd": b_.std(),
            "L_mean": float(L.mean()), "a_mean": float(A.mean()), "b_mean": float(B.mean()),
            "hue_mean_deg": hue_mean,
            "sat_mean": float(hsv_k[..., 1][sel].mean() / 255),
            "val_mean": float(hsv_k[..., 2][sel].mean() / 255),
            "GCC": float(gn.mean()),                 # green chromatic coordinate
            "ExG": float((2 * gn - rn - bn).mean()),  # excess green index
            **tr.colour_classes(hsv_k[sel]),
            # how colours were calibrated; card_error = mean CIEDE2000 of the chart fit
            "colour_ref": cal.method,
            "card_error_dE": cal.error,
            # scan background (paper) as scanned, before calibration: shows scanner drift between scans
            "bg_L": bg[0], "bg_a": bg[1], "bg_b": bg[2],
            "metadata": "",
            "qc_flag": "; ".join(flags),
            # shape exports (removed from the table by measure_folder)
            "_outline_cm": _resample(bc + [x0, y0], 0.1 * px_mm) / px_cm if math.isfinite(px_cm) else None,
            "_efd": tr.efd(bc, st.efd_harmonics),
        }
        rows.append(row)
        if thumb_dir is not None:
            save_thumb(bgr_c, filled, petiole, thumb_dir / f"{path.stem}_{idx}.jpg", tooth_pts)

    if text_boxes and rows:
        _assign_text(rows, text_boxes)

    for row in rows:
        for k, v in row.items():
            if isinstance(v, float) and math.isfinite(v):
                row[k] = round(v, 4)

    if overlay_dir is not None:
        save_overlay(bgr, leaves, rows, path, Path(overlay_dir), px_cm, card_box=card.box if card is not None else None)

    if not rows:
        rows.append({"file": path.name, "path": str(path), "folder": path.parent.name, "leaf": 0,
                     "error": "no leaf found",
                     "scale_px_per_cm": round(px_cm, 2) if math.isfinite(px_cm) else None,
                     "scale_source": scale_src})
    return rows


def _resample(contour: np.ndarray, step: float) -> np.ndarray:
    """Points along a closed outline every `step` pixels."""
    pts = contour.reshape(-1, 2).astype(np.float64)
    closed = np.vstack([pts, pts[:1]])
    seg = np.hypot(*np.diff(closed, axis=0).T)
    s = np.concatenate([[0], np.cumsum(seg)])
    t = np.arange(0, s[-1], max(step, 0.5))
    return np.column_stack([np.interp(t, s, closed[:, 0]), np.interp(t, s, closed[:, 1])])


def save_thumb(bgr_crop, filled, petiole, out: Path, tooth_pts=None, size: int = 160) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    vis = bgr_crop.copy()
    cs, _ = cv2.findContours(filled, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    t = max(2, int(max(vis.shape[:2]) / size * 1.5))
    cv2.drawContours(vis, cs, -1, (255, 0, 255), t)
    if petiole.any():
        ps, _ = cv2.findContours(petiole, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        cv2.drawContours(vis, ps, -1, (0, 0, 255), t)
    if tooth_pts is not None:
        for x, y in np.asarray(tooth_pts).reshape(-1, 2):
            cv2.circle(vis, (int(x), int(y)), 2 * t, (0, 230, 255), -1)  # tooth tips in yellow
    s = size / max(vis.shape[:2])
    vis = cv2.resize(vis, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    cv2.imwrite(str(out), vis, [cv2.IMWRITE_JPEG_QUALITY, 80])


def save_overlay(bgr, leaves, rows, path: Path, out_dir: Path, px_cm: float, max_side: int = 1400,
                 card_box=None) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    vis = bgr.copy()
    cv2.drawContours(vis, leaves, -1, (255, 0, 255), 6)
    if card_box is not None:  # colour chart used for calibration
        cv2.polylines(vis, [np.round(card_box).astype(np.int32)], True, (255, 255, 0), 8)
        x, y = np.round(card_box.min(0)).astype(int)
        cv2.putText(vis, "colour chart", (x, max(40, y - 20)), cv2.FONT_HERSHEY_SIMPLEX, 2.0, (255, 255, 0), 5)
    for c, row in zip(leaves, rows):
        x, y, w, h = cv2.boundingRect(c)
        label = f"#{row['leaf']}"
        if isinstance(row.get("area_cm2"), float):
            label += f"  {row['area_cm2']:.2f} cm2"
        cv2.putText(vis, label, (x, max(40, y - 20)), cv2.FONT_HERSHEY_SIMPLEX, 2.0, (255, 0, 255), 5)
    s = max_side / max(vis.shape[:2])
    vis = cv2.resize(vis, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    out = out_dir / (path.stem + "_overlay.jpg")
    cv2.imwrite(str(out), vis, [cv2.IMWRITE_JPEG_QUALITY, 85])
    return out


# --------------------------------------------------------------------------- OCR (optional)

_local = threading.local()


def _engine():
    """One OCR engine per thread (created on first use)."""
    if getattr(_local, "ocr", None) is None:
        try:
            from rapidocr_onnxruntime import RapidOCR  # imported lazily: only needed with --ocr
        except ImportError as e:
            raise RuntimeError("Label reading needs the OCR add-on, which runs on Python 3.11 or 3.12: "
                               "install with  pip install \".[ocr]\"  (see README, Install).") from e
        _local.ocr = RapidOCR()
    return _local.ocr


def read_text(bgr: np.ndarray, max_side: int = 2000) -> list[tuple[float, float, str, float]]:
    """OCR in the orientation that yields the most confident text.
    Returns [(x, y, text, order)] with x, y in original-image pixels."""
    H, W = bgr.shape[:2]
    s = min(1.0, max_side / max(H, W))
    small = cv2.resize(bgr, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1 else bgr
    best, best_score = [], -1.0
    # per-word flip correction is off, so upside-down text scores low and the true orientation wins
    for rot in (None, cv2.ROTATE_90_COUNTERCLOCKWISE, cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_180):
        img = small if rot is None else cv2.rotate(small, rot)
        res, _ = _engine()(img, use_cls=False)
        res = res or []
        score = sum(float(conf) * len(txt) for _, txt, conf in res)
        if score > best_score:
            best, best_score, best_rot = res, score, rot
    out = []
    for box, txt, conf in best:
        bx = float(np.mean([p[0] for p in box]))
        by = float(np.mean([p[1] for p in box]))
        order = by * 10000 + bx  # reading order in the upright frame
        # map back to the un-rotated small image, then to full size
        if best_rot == cv2.ROTATE_90_COUNTERCLOCKWISE:
            x0, y0 = small.shape[1] - 1 - by, bx
        elif best_rot == cv2.ROTATE_90_CLOCKWISE:
            x0, y0 = by, small.shape[0] - 1 - bx
        elif best_rot == cv2.ROTATE_180:
            x0, y0 = small.shape[1] - 1 - bx, small.shape[0] - 1 - by
        else:
            x0, y0 = bx, by
        out.append((x0 / s, y0 / s, txt, order))
    return out


def _assign_text(rows: list[dict], boxes) -> None:
    """Give each text box to the nearest leaf; join each leaf's boxes in reading order."""
    cents = np.array([[r["centroid_x_px"], r["centroid_y_px"]] for r in rows])
    per = {i: [] for i in range(len(rows))}
    for x, y, txt, order in boxes:
        i = int(np.argmin(((cents - [x, y]) ** 2).sum(1)))
        per[i].append((order, txt))
    for i, items in per.items():
        rows[i]["metadata"] = " | ".join(t for _, t in sorted(items))


# --------------------------------------------------------------------------- batch

def _worker(args):
    path, st, overlay_dir = args
    try:
        return measure_image(path, st, overlay_dir)
    except Exception as e:  # keep the batch going
        return [{"file": Path(path).name, "path": str(path), "error": f"{type(e).__name__}: {e}"}]


def measure_folder(folder, st: Settings | None = None, overlay_dir=None, workers: int | None = None, progress=None,
                   with_shapes: bool = False):
    """Measure every image in a folder (recursively), in parallel.
    Returns a DataFrame (one row per leaf); with `with_shapes`, returns (DataFrame, shapes) where
    shapes = {"outlines": blade outline points, "efd": elliptic Fourier coefficients}."""
    import pandas as pd
    from concurrent.futures import ThreadPoolExecutor

    st = st or Settings()
    paths = list_images(folder)
    workers = workers or os.cpu_count() or 4
    rows = []
    jobs = [(p, st, overlay_dir) for p in paths]
    if workers == 1:
        for i, j in enumerate(jobs, 1):
            rows += _worker(j)
            if progress:
                progress(i, len(jobs))
    else:
        # Threads, not processes: OpenCV releases the GIL, so threads run in parallel, start
        # instantly and work the same inside Streamlit and on Windows. One OpenCV thread each.
        prev = cv2.getNumThreads()
        cv2.setNumThreads(1)
        try:
            with ThreadPoolExecutor(max_workers=workers) as ex:
                for i, r in enumerate(ex.map(_worker, jobs), 1):
                    rows += r
                    if progress:
                        progress(i, len(jobs))
        finally:
            cv2.setNumThreads(prev)
    # Scale check: all scans of one folder normally share a scanner resolution. Images whose
    # grid-based scale is missing or >3 % off the folder median are re-measured at the median.
    if st.px_per_cm is None and st.grid_cm:
        per_img = {}
        for r in rows:
            if r.get("scale_source") == "grid" and r.get("scale_px_per_cm"):
                per_img[r["path"]] = r["scale_px_per_cm"]
        if per_img:
            med = float(np.median(list(per_img.values())))
            bad = [p for p in paths if abs(per_img.get(str(p), -1) - med) > 0.03 * med]
            if bad:
                from dataclasses import replace
                st2 = replace(st, px_per_cm=med)
                redo = {}
                for p in bad:
                    rr = _worker((p, st2, overlay_dir))
                    for r in rr:
                        r["scale_source"] = "folder median (grid not found)"
                        r["qc_flag"] = "; ".join(x for x in (r.get("qc_flag"), "scale from folder median") if x)
                    redo[str(p)] = rr
                rows = [r for r in rows if r["path"] not in redo] + [r for rr in redo.values() for r in rr]
                order = {str(p): i for i, p in enumerate(paths)}
                rows.sort(key=lambda r: (order.get(r["path"], 0), r.get("leaf", 0)))

    outlines = [r.pop("_outline_cm", None) for r in rows]
    efds = [r.pop("_efd", None) for r in rows]
    df = pd.DataFrame(rows)
    if "error" not in df.columns:
        df["error"] = ""
    df["error"] = df["error"].fillna("")
    if "qc_flag" not in df.columns:
        df["qc_flag"] = ""
    df["qc_flag"] = df["qc_flag"].fillna("")
    # a card in some scans but not in others: those others are only paper-referenced
    if "colour_ref" in df.columns and (df["colour_ref"] == "card").any():
        m = df["colour_ref"] == "paper"
        df.loc[m, "qc_flag"] = [
            "; ".join(x for x in (q, "colour chart not found in this scan: colours referenced to paper only") if x)
            for q in df.loc[m, "qc_flag"]]
    if st.ocr:
        from .labels import add_label_columns
        df = add_label_columns(df)
    if not with_shapes:
        return df
    return df, shape_tables(df, outlines, efds)


def shape_tables(df, outlines, efds) -> dict:
    """Outline points (blade, cm, 0.1 mm apart) in long format, and normalised EFD coefficients."""
    import pandas as pd

    id_cols = [c for c in ("file", "path", "leaf", "leaf_key") if c in df.columns]
    parts, erows = [], []
    for i, (o, e) in enumerate(zip(outlines, efds)):
        ids = df.iloc[i][id_cols].to_dict()
        if o is not None and len(o):
            part = pd.DataFrame({"point": np.arange(len(o)), "x_cm": o[:, 0].round(4), "y_cm": o[:, 1].round(4)})
            for k, v in reversed(list(ids.items())):
                part.insert(0, k, v)
            parts.append(part)
        if e is not None:
            erows.append({**ids, **{f"{n}{h + 1}": round(float(e[h, j]), 6)
                                    for h in range(e.shape[0]) for j, n in enumerate("abcd")}})
    return {"outlines": pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(),
            "efd": pd.DataFrame(erows)}
