"""Accuracy tests on synthetic scans with known truth, plus unit tests.   Run:  pytest -q"""
import math
import sys
from pathlib import Path

import cv2
import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import synth  # noqa: E402
from leaftrait.core import Settings, measure_folder, measure_image  # noqa: E402
from leaftrait.labels import parse, add_label_columns  # noqa: E402
from leaftrait.mass import add_mass  # noqa: E402
from leaftrait import traits  # noqa: E402


@pytest.fixture(scope="module")
def scan(tmp_path_factory):
    d = tmp_path_factory.mktemp("synth")
    truth = synth.scene(d / "scene.jpg")
    rows = measure_image(d / "scene.jpg", Settings())
    return d, truth, rows


def test_finds_every_leaf(scan):
    _, truth, rows = scan
    assert len(rows) == len(truth)


def test_scale_from_grid(scan):
    _, _, rows = scan
    assert rows[0]["scale_source"] == "grid"
    assert rows[0]["scale_px_per_cm"] == pytest.approx(synth.PX_CM, rel=0.003)


def test_areas_within_1_percent(scan):
    _, truth, rows = scan
    for t, r in zip(truth, rows):
        tol = 0.03 if t["name"] == "small" else 0.01
        assert r["area_cm2"] == pytest.approx(t["area_cm2"], rel=tol), t["name"]


def test_length_width_of_ellipse(scan):
    _, truth, rows = scan
    r = rows[1]
    assert r["length_cm"] == pytest.approx(3.0, rel=0.01)
    assert r["width_cm"] == pytest.approx(1.5, rel=0.02)


def test_petiole_split(scan):
    _, truth, rows = scan
    t, r = truth[2], rows[2]
    assert r["petiole_found"]
    assert r["petiole_length_mm"] == pytest.approx(t["petiole_mm"], abs=0.6)
    assert r["blade_area_cm2"] == pytest.approx(t["blade_area_cm2"], rel=0.015)
    for t, r in zip(truth, rows):
        if t["petiole_mm"] == 0:
            assert not r["petiole_found"], t["name"]


def test_teeth(scan):
    _, truth, rows = scan
    assert rows[3]["teeth_count"] == pytest.approx(14, abs=1)
    # tip-to-sinus-chord depth of the drawn teeth: (r + d/2) - (r - d/2) cos(pi/14) = 0.893 mm
    assert rows[3]["tooth_depth_mm"] == pytest.approx(0.893, rel=0.15)
    for t, r in zip(truth, rows):
        if t["name"] in ("circle", "ellipse", "holed", "small"):
            assert r["teeth_count"] == 0, t["name"]


def test_hole(scan):
    _, truth, rows = scan
    t, r = truth[4], rows[4]
    assert r["hole_area_cm2"] == pytest.approx(t["hole_cm2"], rel=0.15)
    assert r["tissue_area_cm2"] == pytest.approx(t["area_cm2"] - t["hole_cm2"], rel=0.015)
    for t, r in zip(truth, rows):
        if "hole_cm2" not in t:
            assert r["hole_area_cm2"] < 0.005, t["name"]


def test_rotation_and_jpeg_do_not_change_area(scan, tmp_path):
    d, truth, rows = scan
    img = cv2.imread(str(d / "scene.jpg"))
    cv2.imwrite(str(tmp_path / "rot.jpg"), cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE), [cv2.IMWRITE_JPEG_QUALITY, 75])
    rot = measure_image(tmp_path / "rot.jpg", Settings())
    assert sorted(round(r["area_cm2"], 1) for r in rot) == sorted(round(r["area_cm2"], 1) for r in rows)
    a = sorted(r["area_cm2"] for r in rows)
    b = sorted(r["area_cm2"] for r in rot)
    for x, y in zip(a, b):
        assert y == pytest.approx(x, rel=0.01 if x > 0.5 else 0.03)


def test_fixed_scale_matches_grid(scan):
    d, _, rows = scan
    fixed = measure_image(d / "scene.jpg", Settings(px_per_cm=synth.PX_CM))
    for x, y in zip(rows, fixed):
        assert y["area_cm2"] == pytest.approx(x["area_cm2"], rel=0.006)


def test_folder_run_and_shapes(scan):
    d, truth, _ = scan
    df, shapes = measure_folder(d, Settings(), with_shapes=True, workers=2)
    assert len(df) == len(truth) and (df["error"] == "").all()
    assert set(shapes["efd"]["file"]) == {"scene.jpg"} and len(shapes["efd"]) == len(truth)
    assert {"x_cm", "y_cm", "point"} <= set(shapes["outlines"].columns)


def test_efd_invariant_to_size_rotation_start():
    e = synth.ellipse(1.5, 0.75) * synth.PX_CM
    e2 = np.roll(synth.ellipse(3.0, 1.5, 40), 333, axis=0) * synth.PX_CM
    a = traits.efd(e.astype(np.float32), 10)
    b = traits.efd(e2.astype(np.float32), 10)
    assert np.allclose(np.abs(a), np.abs(b), atol=1e-3)


# --------------------------------------------------------------------------- labels and mass

def test_label_parse():
    t = "INDIVIDUALLEAFID: | SITEA1- | .14B | Species:BN | Date:7/7_-2019 | Field site"
    assert parse(t) == {"label_number": 14, "label_letter": "B", "label_species": "BN", "label_date": "7/7-2019"}
    assert parse("nothing here")["label_number"] is None


def test_label_pairs_and_mass():
    df = pd.DataFrame({
        "file": ["a.jpg", "a.jpg", "b.jpg"], "path": ["x"] * 3, "folder": ["F"] * 3, "leaf": [1, 2, 1],
        "metadata": [".01A | Species: BN", ".01B | Species: BN", ".02A | Species: BN"],
        "qc_flag": ["", "", ""], "tissue_area_cm2": [2.0, 4.0, 1.0], "blade_area_cm2": [1.9, 3.8, 1.0]})
    df = add_label_columns(df)
    assert list(df["leaf_key"]) == ["F.BN.01A", "F.BN.01B", "F.BN.02A"]
    assert df["qc_flag"].iloc[2].startswith("pair incomplete") and df["qc_flag"].iloc[0] == ""
    mass = pd.DataFrame({"leaf_key": ["F.BN.01A", "f.bn.01b "], "dry_mass_mg": [10.0, 20.0]})
    out, report = add_mass(df, mass)
    assert out["SLA_cm2_g"].iloc[0] == pytest.approx(200.0)       # 2 cm2 / 0.010 g
    assert out["LMA_g_m2"].iloc[1] == pytest.approx(50.0)         # 0.020 g / 4e-4 m2
    assert math.isnan(out["SLA_cm2_g"].iloc[2])
    assert "2 of 3" in report
    out2, _ = add_mass(df, pd.DataFrame({"file": ["a.jpg"], "leaf": [2], "mass_g": [0.02]}))
    assert out2["dry_mass_mg"].iloc[1] == pytest.approx(20.0)


# --------------------------------------------------------------------------- colour calibration

def _leaf_lab(row):
    return np.array([row["L_mean"], row["a_mean"], row["b_mean"]])


def _true_leaf_lab():
    lab = cv2.cvtColor(np.uint8([[synth.LEAF_BGR]]), cv2.COLOR_BGR2LAB)[0, 0].astype(float)
    return np.array([lab[0] * 100 / 255, lab[1] - 128, lab[2] - 128])


CASTS = [((0.80, 1.00, 1.15), 1.00), ((1.15, 0.95, 0.80), 0.85)]  # cool-bright and warm-dark scanner


def test_colour_chart_found_and_corrects(tmp_path):
    truth = _true_leaf_lab()
    for k, cast in enumerate(CASTS):
        p = tmp_path / f"chart{k}.jpg"
        synth.scene(p, chart=True, cast=cast)
        rows = measure_image(p, Settings(colour_ref="auto"))
        assert len(rows) == 6, "chart patches must not be taken for leaves"
        assert all(r["colour_ref"] == "card" for r in rows)
        assert rows[0]["card_error_dE"] < 3
        raw = measure_image(p, Settings(colour_ref="none"))[0]
        de_raw = np.linalg.norm(_leaf_lab(raw) - truth)
        de_cal = np.linalg.norm(_leaf_lab(rows[0]) - truth)
        assert de_raw > 3 and de_cal < 2.5, (de_raw, de_cal)


def test_paper_reference_removes_cast_between_scans(tmp_path):
    raw, cal = [], []
    for k, cast in enumerate([None] + CASTS):
        p = tmp_path / f"paper{k}.jpg"
        synth.scene(p, cast=cast)
        rows = measure_image(p, Settings(colour_ref="auto"))
        assert rows[0]["colour_ref"] == "paper"
        cal.append(_leaf_lab(rows[0]))
        raw.append(_leaf_lab(measure_image(p, Settings(colour_ref="none"))[0]))
    spread = lambda v: max(np.linalg.norm(a - b) for a in v for b in v)
    assert spread(raw) > 8 and spread(cal) < 2, (spread(raw), spread(cal))


def test_card_mode_without_card_flags(tmp_path):
    p = tmp_path / "nocard.jpg"
    synth.scene(p)
    rows = measure_image(p, Settings(colour_ref="card"))
    assert rows[0]["colour_ref"] == "none" and "no colour chart" in rows[0]["qc_flag"]


def test_chart_never_measured_as_leaves(tmp_path):
    p = tmp_path / "chart.jpg"
    synth.scene(p, chart=True)
    for mode in ("none", "paper"):
        rows = measure_image(p, Settings(colour_ref=mode))
        assert len(rows) == 6 and rows[0]["colour_ref"] == mode
