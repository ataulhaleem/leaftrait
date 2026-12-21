"""Extra per-leaf traits: blade vs petiole, margin teeth, holes, colour classes, outline shape.

All functions work on a crop around one leaf so they stay fast on 300-dpi scans.
"""
from __future__ import annotations

import math

import cv2
import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.signal import find_peaks

NAN = float("nan")


def _disk(d: int) -> np.ndarray:
    d = max(3, int(d) | 1)
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (d, d))


def feret(points: np.ndarray) -> tuple[float, float]:
    """Max Feret length and the width at right angles to it (px) of a point set."""
    pts = cv2.convexHull(points.reshape(-1, 1, 2).astype(np.float32)).reshape(-1, 2).astype(np.float64)
    if len(pts) < 2:
        return 0.0, 0.0
    d2 = ((pts[:, None, :] - pts[None, :, :]) ** 2).sum(-1)
    i, j = np.unravel_index(np.argmax(d2), d2.shape)
    length = math.sqrt(d2[i, j])
    if length == 0:
        return 0.0, 0.0
    u = (pts[j] - pts[i]) / length
    proj = pts @ np.array([-u[1], u[0]])
    return length, float(proj.max() - proj.min())


# --------------------------------------------------------------------------- edge

def refine_edge(filled: np.ndarray, L: np.ndarray, band_px: int = 3, S: np.ndarray | None = None,
                exclude: np.ndarray | None = None, min_sat: int = 12) -> np.ndarray:
    """Move the outline to where brightness is halfway between leaf and background.

    The first mask comes from colour, which JPEG stores at half resolution, so it sits about half
    a pixel too far out. Brightness (L) is stored at full resolution: thresholding it at the
    midpoint between the leaf interior and the surrounding background puts the edge at 50 %
    coverage. Only a thin band around the first outline can change; the interior is kept as is.
    Band pixels must also show a little colour (saturation `S` >= `min_sat`) and not lie on a grid
    line (`exclude`): grey grid lines next to a leaf are dark but are not leaf."""
    k = _disk(2 * band_px + 1)
    core = cv2.erode(filled, k)
    outer = cv2.dilate(filled, k)
    interior = cv2.erode(filled, _disk(11)) > 0
    ring = (cv2.dilate(filled, _disk(31)) > 0) & ~(cv2.dilate(filled, _disk(13)) > 0)
    if interior.sum() < 30 or ring.sum() < 30:
        return filled
    l_leaf = float(np.median(L[interior]))
    bg = L[ring]
    l_bg = float(np.percentile(bg, 75))  # bright paper; ignores dark grid lines in the ring
    if l_bg - l_leaf < 10:  # leaf barely darker than background: keep the colour outline
        return filled
    mid = (l_leaf + l_bg) / 2
    band = (outer > 0) & (core == 0)
    grow = band & (L < mid)
    if S is not None:
        grow &= S >= min_sat
    if exclude is not None:
        grow &= exclude == 0
    refined = (core > 0) | grow
    refined = refined.astype(np.uint8) * 255
    # remove pixel-level jaggedness (e.g. hairy margins) without shifting the edge: a symmetric
    # blur thresholded at 50 % keeps the area but rounds off single-pixel spikes and notches
    refined = cv2.GaussianBlur(refined, (0, 0), 1.5)
    refined = (refined >= 128).astype(np.uint8) * 255
    # keep the main piece and fill holes inside it (holes are measured separately)
    cs, _ = cv2.findContours(refined, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not cs:
        return filled
    out = np.zeros_like(filled)
    cv2.drawContours(out, [max(cs, key=cv2.contourArea)], -1, 255, thickness=cv2.FILLED)
    return out


# --------------------------------------------------------------------------- blade / petiole

def split_petiole(mask: np.ndarray, px_per_mm: float, max_width_mm: float = 2.0,
                  min_length_mm: float = 1.5, min_elongation: float = 2.5) -> tuple[np.ndarray, np.ndarray]:
    """Split a filled leaf mask into (blade, petiole) masks.

    Thin parts are what a disk of `max_width_mm` cannot reach (morphological opening). The longest
    thin part, if at least `min_length_mm` long, is the petiole. Other thin parts, such as tooth
    tips, stay with the blade. A petiole wider than `max_width_mm` is not separated."""
    opened = cv2.morphologyEx(mask, cv2.MORPH_OPEN, _disk(max_width_mm * px_per_mm))
    thin = cv2.bitwise_and(mask, cv2.bitwise_not(opened))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(thin, connectivity=8)
    best, best_len = 0, 0.0
    for k in range(1, n):
        area = stats[k, cv2.CC_STAT_AREA]
        if area < 10:
            continue
        ys, xs = np.nonzero(lab == k)
        length, _ = feret(np.column_stack([xs, ys]))
        mean_width = area / length if length else 1e9
        if length / mean_width >= min_elongation and length > best_len:  # long and thin, not a tooth tip
            best, best_len = k, length
    petiole = np.zeros_like(mask)
    if best and best_len >= min_length_mm * px_per_mm:
        petiole[lab == best] = 255
    blade = cv2.bitwise_and(mask, cv2.bitwise_not(petiole))
    # keep the main blade piece (the cut can leave crumbs)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(blade, connectivity=8)
    if n > 2:
        keep = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        crumbs = (lab > 0) & (lab != keep)
        blade[crumbs] = 0
    return blade, petiole


# --------------------------------------------------------------------------- margin

def length_axis_ends(points: np.ndarray) -> np.ndarray:
    """The two outline points furthest apart (apex and base of the leaf, in either order)."""
    pts = cv2.convexHull(points.reshape(-1, 1, 2).astype(np.float32)).reshape(-1, 2).astype(np.float64)
    d2 = ((pts[:, None, :] - pts[None, :, :]) ** 2).sum(-1)
    i, j = np.unravel_index(np.argmax(d2), d2.shape)
    return np.array([pts[i], pts[j]])


def margin_teeth(contour: np.ndarray, px_per_mm: float, smooth_mm: float = 1.0,
                 min_depth_mm: float = 0.25, min_spacing_mm: float = 0.6, ends_mm: float = 1.5) -> dict:
    """Teeth along a closed outline.

    The outline is resampled at 0.1 mm, smoothed with a Gaussian of `smooth_mm`, and the outward
    distance of the real outline from the smooth one is measured. Each peak at least
    `min_depth_mm` above its neighbouring valleys is one tooth, except peaks within `ends_mm`
    of the apex or base (the ends of the length axis) of leaves at least 1.3x longer than wide:
    there they are the leaf's tip and base, not teeth."""
    pts = contour.reshape(-1, 2).astype(np.float64)
    if len(pts) < 20:
        return {"teeth_count": 0, "teeth_per_cm": NAN, "tooth_depth_mm": NAN, "margin_roughness": NAN,
                "_tooth_points": np.empty((0, 2))}
    seg = np.diff(np.vstack([pts, pts[:1]]), axis=0)
    s = np.concatenate([[0], np.cumsum(np.hypot(seg[:, 0], seg[:, 1]))])
    total = s[-1]
    step = 0.1 * px_per_mm
    t = np.arange(0, total, step)
    closed = np.vstack([pts, pts[:1]])
    p = np.column_stack([np.interp(t, s, closed[:, 0]), np.interp(t, s, closed[:, 1])])
    sig = smooth_mm / 0.1
    sm = np.column_stack([gaussian_filter1d(p[:, k], sig, mode="wrap") for k in range(2)])
    tan = np.gradient(sm, axis=0)
    tan /= np.linalg.norm(tan, axis=1, keepdims=True) + 1e-12
    nrm = np.column_stack([tan[:, 1], -tan[:, 0]])
    c = sm.mean(axis=0)
    if np.mean(((sm - c) * nrm).sum(1)) < 0:  # make normals point outwards
        nrm = -nrm
    dev = ((p - sm) * nrm).sum(1) / px_per_mm  # mm, + = outside the smooth outline
    # circular peak finding: pad with a wrapped copy, keep peaks that fall in the middle copy
    n = len(dev)
    ext = np.concatenate([dev, dev, dev])
    pk, props = find_peaks(ext, prominence=min_depth_mm, distance=max(1, int(min_spacing_mm / 0.1)))
    mid = (pk >= n) & (pk < 2 * n)
    length, width = feret(pts)
    if width and length / width >= 1.3:  # apex and base only exist for elongated leaves
        ends = length_axis_ends(pts)
        near_end = np.array([np.min(np.hypot(*(ends - p[k % n]).T)) < ends_mm * px_per_mm for k in pk], dtype=bool)
        mid &= ~near_end
    # tooth depth (botanical): distance from the tip to the line joining the sinuses either side
    depths = []
    for j in np.nonzero(mid)[0]:
        if j == 0 or j == len(pk) - 1:
            continue
        lb = pk[j - 1] + int(np.argmin(ext[pk[j - 1]:pk[j]]))      # sinus before this tooth
        rb = pk[j] + int(np.argmin(ext[pk[j]:pk[j + 1]]))          # sinus after it
        tip, a, b = p[pk[j] % n], p[lb % n], p[rb % n]
        ab = b - a
        L = np.hypot(*ab)
        if L > 0:
            depths.append(abs(ab[0] * (tip[1] - a[1]) - ab[1] * (tip[0] - a[0])) / L / px_per_mm)
    seg_sm = np.diff(np.vstack([sm, sm[:1]]), axis=0)
    smooth_len = np.hypot(seg_sm[:, 0], seg_sm[:, 1]).sum()
    count = int(mid.sum())
    return {
        "teeth_count": count,
        "teeth_per_cm": count / (total / px_per_mm / 10) if total else NAN,
        "tooth_depth_mm": float(np.median(depths)) if depths else 0.0,
        "margin_roughness": float(total / smooth_len) if smooth_len else NAN,  # 1 = smooth outline
        "_tooth_points": p[pk[mid] % n],  # tooth tips (px), for drawing; removed from the table
    }


# --------------------------------------------------------------------------- colour

def colour_classes(hsv_pixels: np.ndarray, pale_sat: float = 0.12, red_below: float = 35,
                   yellow_below: float = 55, other_from: float = 180, red_from: float = 300) -> dict:
    """Fractions of pixels in broad colour classes (thresholds in HSV degrees / 0-1 saturation).
    Defaults suit dried, pressed leaves; fresh leaves are greener (raise `yellow_below`)."""
    if len(hsv_pixels) == 0:
        return {k: NAN for k in ("frac_green", "frac_yellow", "frac_red_brown", "frac_pale", "frac_other")}
    h = hsv_pixels[:, 0].astype(np.float64) * 2
    sat = hsv_pixels[:, 1].astype(np.float64) / 255
    pale = sat < pale_sat
    red = ~pale & ((h < red_below) | (h >= red_from))
    yellow = ~pale & (h >= red_below) & (h < yellow_below)
    green = ~pale & (h >= yellow_below) & (h < other_from)
    other = ~pale & (h >= other_from) & (h < red_from)
    n = len(h)
    return {"frac_green": green.sum() / n, "frac_yellow": yellow.sum() / n, "frac_red_brown": red.sum() / n,
            "frac_pale": pale.sum() / n, "frac_other": other.sum() / n}


def background_pixels(hsv: np.ndarray, leaf_mask: np.ndarray, lines: np.ndarray) -> np.ndarray:
    """Bright, neutral background (paper / sheet), away from leaves and grid lines (boolean mask)."""
    near_leaf = cv2.dilate(leaf_mask, _disk(31)) > 0
    return (hsv[..., 2] > 180) & (hsv[..., 1] < 40) & ~near_leaf & (lines == 0)


def background_lab(lab: np.ndarray, sel: np.ndarray) -> tuple[float, float, float]:
    """Median CIELAB of the background pixels `sel` (see background_pixels)."""
    if sel.sum() < 1000:
        return NAN, NAN, NAN
    sub = lab[sel][:: max(1, int(sel.sum() // 200000))]  # subsample for speed
    L, a, b = np.median(sub, axis=0)
    return float(L * 100 / 255), float(a - 128), float(b - 128)


def holes(filled: np.ndarray, lab_crop: np.ndarray, bg: tuple[float, float, float], px_per_mm: float,
          max_delta_e: float = 12.0) -> np.ndarray:
    """Mask of holes: pixels inside the leaf outline whose colour matches the background."""
    if not all(map(math.isfinite, bg)):
        return np.zeros_like(filled)
    inner = cv2.erode(filled, _disk(0.25 * px_per_mm))
    L = lab_crop[..., 0].astype(np.float32) * (100 / 255)
    a = lab_crop[..., 1].astype(np.float32) - 128
    b = lab_crop[..., 2].astype(np.float32) - 128
    de = np.sqrt((L - bg[0]) ** 2 + (a - bg[1]) ** 2 + (b - bg[2]) ** 2)
    m = ((de < max_delta_e) & (inner > 0)).astype(np.uint8) * 255
    return cv2.morphologyEx(m, cv2.MORPH_OPEN, _disk(3))


# --------------------------------------------------------------------------- outline shape

def efd(contour: np.ndarray, order: int = 20) -> np.ndarray:
    """Normalised elliptic Fourier descriptors (Kuhl & Giardina 1982), invariant to size, rotation
    and starting point. Returns an (order, 4) array [a, b, c, d] per harmonic."""
    pts = contour.reshape(-1, 2).astype(np.float64)
    dxy = np.diff(np.vstack([pts, pts[:1]]), axis=0)
    dt = np.hypot(dxy[:, 0], dxy[:, 1])
    keep = dt > 0
    dxy, dt = dxy[keep], dt[keep]
    t = np.concatenate([[0], np.cumsum(dt)])
    T = t[-1]
    phi = 2 * np.pi * t / T
    coeffs = np.zeros((order, 4))
    for n in range(1, order + 1):
        const = T / (2 * n * n * np.pi * np.pi)
        dcos = np.cos(n * phi[1:]) - np.cos(n * phi[:-1])
        dsin = np.sin(n * phi[1:]) - np.sin(n * phi[:-1])
        coeffs[n - 1] = const * np.array([
            np.sum(dxy[:, 0] / dt * dcos), np.sum(dxy[:, 0] / dt * dsin),
            np.sum(dxy[:, 1] / dt * dcos), np.sum(dxy[:, 1] / dt * dsin)])
    # normalise: starting point, rotation, size (first harmonic -> unit ellipse along x)
    a1, b1, c1, d1 = coeffs[0]
    theta1 = 0.5 * np.arctan2(2 * (a1 * b1 + c1 * d1), a1 ** 2 - b1 ** 2 + c1 ** 2 - d1 ** 2)
    out = coeffs.copy()
    for n in range(1, order + 1):
        rot = np.array([[np.cos(n * theta1), -np.sin(n * theta1)], [np.sin(n * theta1), np.cos(n * theta1)]])
        out[n - 1] = (np.array([[coeffs[n - 1, 0], coeffs[n - 1, 1]], [coeffs[n - 1, 2], coeffs[n - 1, 3]]]) @ rot).ravel()
    psi1 = np.arctan2(out[0, 2], out[0, 0])
    rot = np.array([[np.cos(psi1), np.sin(psi1)], [-np.sin(psi1), np.cos(psi1)]])
    for n in range(order):
        out[n] = (rot @ np.array([[out[n, 0], out[n, 1]], [out[n, 2], out[n, 3]]])).ravel()
    return out / abs(out[0, 0])
