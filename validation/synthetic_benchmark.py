"""Reproducible accuracy benchmark on synthetic scans with known truth.

    python validation/synthetic_benchmark.py [--scenes 30] [--out validation/benchmark]

Draws random leaves (0.2-15 cm2, any rotation, entire or toothed margins, with or without a
petiole, JPEG quality 70-95, scanner noise) on a 2 cm grid at 300 dpi, runs LeafTrait, and
compares with the truth using validation/compare.py.
"""
import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests"), str(ROOT / "validation")]
import synth  # noqa: E402
import compare  # noqa: E402
from leaftrait.core import Settings, measure_folder  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--scenes", type=int, default=30)
ap.add_argument("--seed", type=int, default=1)
ap.add_argument("--out", default=str(ROOT / "validation" / "benchmark"))
a = ap.parse_args()

out = Path(a.out); img_dir = out / "images"; img_dir.mkdir(parents=True, exist_ok=True)
rng = np.random.default_rng(a.seed)
truth = []
for k in range(a.scenes):
    name = f"synthetic_{k:03d}.jpg"
    for i, t in enumerate(synth.random_scene(img_dir / name, rng), 1):
        truth.append({"file": name, "leaf": i, **t})
truth = pd.DataFrame(truth)
truth.to_csv(out / "truth.csv", index=False)
df = measure_folder(img_dir, Settings())
df.to_csv(out / "leaftrait.csv", index=False)

found = df[df["leaf"] > 0].groupby("file").size()
print(f"{a.scenes} scans, {len(truth)} leaves drawn, {int((df['leaf'] > 0).sum())} found; "
      f"scans with a wrong leaf count: {int((found != 6).sum())}")
print("scale px/cm: mean %.3f (true %.3f), max abs error %.3f %%" % (
    df.scale_px_per_cm.mean(), synth.PX_CM, (df.scale_px_per_cm / synth.PX_CM - 1).abs().max() * 100))
ref = truth.rename(columns={"teeth": "teeth_count", "petiole_mm": "petiole_length_mm"})
ref[["file", "leaf", "area_cm2", "blade_area_cm2", "teeth_count", "petiole_length_mm"]].to_csv(out / "reference.csv", index=False)
compare.main([str(out / "leaftrait.csv"), str(out / "reference.csv")])
m = df.merge(truth, on=["file", "leaf"], suffixes=("", "_true"))
stalked = m[m.kind == "stalked"]
print(f"petiole found on {int(stalked.petiole_found.sum())}/{len(stalked)} stalked leaves, "
      f"on {int(m[m.kind != 'stalked'].petiole_found.sum())}/{int((m.kind != 'stalked').sum())} without one")
toothed = m[m.kind == "toothed"]
print(f"teeth: exact on {int((toothed.teeth_count == toothed.teeth).sum())}/{len(toothed)} toothed leaves, "
      f"within ±1 on {int(((toothed.teeth_count - toothed.teeth).abs() <= 1).sum())}; "
      f"entire leaves with 0 teeth: {int((m[m.kind != 'toothed'].teeth_count == 0).sum())}/{int((m.kind != 'toothed').sum())}")
toothed = toothed.assign(spacing_mm=toothed.blade_perimeter_cm * 10 / toothed.teeth)
for name, g in (("spacing <= 5 mm", toothed[toothed.spacing_mm <= 5]), ("spacing > 5 mm", toothed[toothed.spacing_mm > 5])):
    if len(g):
        err = (g.teeth_count - g.teeth).abs()
        print(f"  teeth {name}: n={len(g)}, exact {int((err == 0).sum())}, within ±2 {int((err <= 2).sum())}, "
              f"mean abs error {err.mean():.2f}")
