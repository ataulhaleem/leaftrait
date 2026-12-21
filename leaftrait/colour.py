"""Colour calibration.

Two references, used in this order when ``colour_ref="auto"``:

* **card**: a 24-patch ColorChecker (Classic / Passport layout) anywhere in the scan. It is found
  automatically, a 3x3 colour-correction matrix is fitted in linear RGB to the chart's published
  values (CIEDE2000 loss), and the leaf colours are corrected with it. Colours are then comparable
  across scanners and over time. The chart area is never measured as a leaf.
* **paper**: the scan background (paper or sleeve) is used as a white reference: the colour of the
  paper is mapped to a neutral grey of lightness ``paper_L`` by a gain per channel in linear RGB
  (von Kries). This removes colour casts and brightness drift between scans of the same paper, so
  colours are comparable within a study that used one kind of paper. It cannot fix differences in
  how two scanners render saturated colours; for that, scan a card.

Leaves are always found on the raw image; only the colour columns use the corrected pixels.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np

MAX_CARD_LOSS = 6.0  # mean CIEDE2000 of the fitted chart; above this the "card" is not trusted


def to_linear(u8: np.ndarray) -> np.ndarray:
    x = u8.astype(np.float32) / 255
    return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)


def to_srgb8(lin: np.ndarray) -> np.ndarray:
    lin = np.clip(lin, 0, 1)
    x = np.where(lin <= 0.0031308, 12.92 * lin, 1.055 * np.power(lin, 1 / 2.4) - 0.055)
    return np.clip(np.round(x * 255), 0, 255).astype(np.uint8)


def L_to_Y(L: float) -> float:
    """CIE lightness L* (0-100) to relative luminance Y (0-1)."""
    f = (L + 16) / 116
    return f ** 3 if f > 6 / 29 else 3 * (6 / 29) ** 2 * (f - 4 / 29)


@dataclass
class Calibration:
    method: str                      # "card", "paper" or "none"
    error: float = float("nan")      # card: mean CIEDE2000 of the fit
    gains: np.ndarray | None = None  # paper: per-channel gain (B, G, R) in linear RGB
    model: object | None = None      # card: cv2.ccm.ColorCorrectionModel
    box: np.ndarray | None = None    # card: 4 corner points (x, y) of the chart, full-resolution pixels

    def apply(self, bgr: np.ndarray) -> np.ndarray:
        """Corrected 8-bit BGR copy of an image or crop."""
        if self.method == "card":
            out = self.model.correctImage(bgr.astype(np.float32) / 255)
            return np.clip(np.round(out * 255), 0, 255).astype(np.uint8)
        if self.method == "paper":
            return to_srgb8(to_linear(bgr) * self.gains.astype(np.float32))
        return bgr


NONE = Calibration("none")


# --------------------------------------------------------------------------- colour chart

def find_card(bgr: np.ndarray, max_side: int = 1600) -> Calibration | None:
    """Find a 24-patch colour chart and fit a correction to it. None if there is no chart; a chart
    whose fit is poor comes back with method "none" (its box is still used to mask it out)."""
    if not (hasattr(cv2, "mcc") and hasattr(cv2, "ccm")):
        return None
    H, W = bgr.shape[:2]
    f = min(1.0, max_side / max(H, W))
    small = cv2.resize(bgr, None, fx=f, fy=f, interpolation=cv2.INTER_AREA) if f < 1 else bgr
    det = cv2.mcc.CCheckerDetector_create()
    det.setColorChartType(cv2.mcc.MCC24)
    try:
        if not det.process(small, 1):
            return None
        chk = det.getBestColorChecker()
        src = np.asarray(chk.getChartsRGB())[:, 1].reshape(24, 1, 3).astype(np.float64) / 255  # RGB
        box = np.asarray(chk.getBox(), np.float64) / f
    except cv2.error:
        return None
    if not _plausible_chart(src.reshape(24, 3)):
        return None
    bad = Calibration("none", box=box)
    try:
        model = cv2.ccm.ColorCorrectionModel(src, cv2.ccm.COLORCHECKER_MACBETH)
        model.setColorSpace(cv2.ccm.COLOR_SPACE_SRGB)
        model.setCcmType(cv2.ccm.CCM_LINEAR)
        model.setDistance(cv2.ccm.DISTANCE_CIE2000)
        model.setLinearization(cv2.ccm.LINEARIZATION_GAMMA)
        model.setLinearizationGamma(2.2)
        model.compute()
        loss = float(model.getLoss())
    except cv2.error:
        return bad
    if not math.isfinite(loss) or loss > MAX_CARD_LOSS:
        bad.error = loss
        return bad
    return Calibration("card", error=loss, model=model, box=box)


def _plausible_chart(rgb: np.ndarray) -> bool:
    """Reject look-alikes (e.g. a printed grid): the last row must be a grey ramp from light to dark,
    and the first 18 patches must include clearly coloured ones."""
    grey = rgb[18:24].mean(1)
    if not (np.all(np.diff(grey) < 0.02) and grey[0] - grey[-1] > 0.4):
        return False
    chroma = rgb[:18].max(1) - rgb[:18].min(1)
    return int((chroma > 0.15).sum()) >= 10


def card_mask(shape, box: np.ndarray, margin_px: int) -> np.ndarray:
    """Mask of the chart (its 4 corners plus a margin), excluded from leaf finding."""
    m = np.zeros(shape[:2], np.uint8)
    hull = cv2.convexHull(np.round(box).astype(np.int32))
    cv2.fillConvexPoly(m, hull, 255)
    if margin_px > 0:
        m = cv2.dilate(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * margin_px + 1,) * 2))
    return m


# --------------------------------------------------------------------------- paper

def paper_calibration(bgr: np.ndarray, background: np.ndarray, paper_L: float = 90.0) -> Calibration:
    """White-balance on the paper: its median colour (linear RGB) is mapped to neutral grey of lightness paper_L."""
    n = int(background.sum())
    if n < 1000:
        return NONE
    px = bgr[background][:: max(1, n // 200000)]
    med = np.median(to_linear(px), axis=0)
    if np.any(med <= 0.02):
        return NONE
    gains = L_to_Y(paper_L) / med
    return Calibration("paper", gains=gains)
