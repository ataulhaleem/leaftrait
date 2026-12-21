"""Compare LeafTrait with reference measurements (e.g. ImageJ by hand, or objects of known size).

    python validation/compare.py leaftrait_results.xlsx manual.csv [--plot agreement.png]

The manual table needs `file` and `leaf` columns (leaf numbers as in LeafTrait's overlays) and
one or more of: area_cm2, length_cm, width_cm, perimeter_cm, petiole_length_mm, teeth_count.
Reports, per trait: n, mean bias, mean absolute % error, R², Lin's concordance (CCC) and
Bland-Altman 95 % limits of agreement.
"""
import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

TRAITS = ["area_cm2", "blade_area_cm2", "length_cm", "width_cm", "perimeter_cm", "petiole_length_mm",
          "teeth_count", "tooth_depth_mm"]


def _read(p):
    p = str(p)
    return pd.read_excel(p) if p.lower().endswith((".xlsx", ".xls")) else pd.read_csv(p, sep=None, engine="python")


def agreement(auto: np.ndarray, ref: np.ndarray) -> dict:
    d = auto - ref
    r = np.corrcoef(auto, ref)[0, 1] if len(auto) > 2 else np.nan
    ccc = (2 * np.cov(auto, ref, bias=True)[0, 1]
           / (auto.var() + ref.var() + (auto.mean() - ref.mean()) ** 2)) if len(auto) > 2 else np.nan
    with np.errstate(divide="ignore", invalid="ignore"):
        ape = np.abs(d) / np.abs(ref) * 100
    return {"n": len(d), "ref_mean": ref.mean(), "bias": d.mean(),
            "bias_%": (d.mean() / ref.mean() * 100) if ref.mean() else np.nan,
            "MAPE_%": np.nanmean(ape[np.isfinite(ape)]) if np.isfinite(ape).any() else np.nan,
            "R2": r ** 2, "CCC": ccc,
            "LoA_low": d.mean() - 1.96 * d.std(ddof=1), "LoA_high": d.mean() + 1.96 * d.std(ddof=1)}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("leaftrait_table")
    ap.add_argument("reference_table")
    ap.add_argument("--plot", help="save scatter + Bland-Altman plots (needs matplotlib)")
    a = ap.parse_args(argv)

    lt, ref = _read(a.leaftrait_table), _read(a.reference_table)
    for t in (lt, ref):
        t["file"] = t["file"].astype(str).str.strip().str.upper()
        t["leaf"] = pd.to_numeric(t["leaf"], errors="coerce")
    m = lt.merge(ref, on=["file", "leaf"], suffixes=("", "_ref"))
    if m.empty:
        sys.exit("no rows matched on file + leaf")
    rows, pairs = [], []
    for tr in TRAITS:
        rcol = tr + "_ref" if tr + "_ref" in m else None
        if rcol is None or tr not in m:
            continue
        ok = m[[tr, rcol]].apply(pd.to_numeric, errors="coerce").dropna()
        if len(ok) < 2:
            continue
        rows.append({"trait": tr, **agreement(ok[tr].to_numpy(float), ok[rcol].to_numpy(float))})
        pairs.append((tr, ok[tr].to_numpy(float), ok[rcol].to_numpy(float)))
    if not rows:
        sys.exit("no trait columns in common (name them like LeafTrait's, e.g. area_cm2)")
    res = pd.DataFrame(rows)
    with pd.option_context("display.width", 200, "display.float_format", "{:.4g}".format):
        print(res.to_string(index=False))

    if a.plot:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, axes = plt.subplots(len(pairs), 2, figsize=(9, 3.6 * len(pairs)), squeeze=False)
        for (tr, x, y), (ax1, ax2) in zip(pairs, axes):
            lo, hi = min(x.min(), y.min()), max(x.max(), y.max())
            ax1.plot([lo, hi], [lo, hi], color="0.6", lw=1)
            ax1.scatter(y, x, s=14, color="#1f6f4a")
            ax1.set(xlabel=f"reference {tr}", ylabel=f"LeafTrait {tr}", title=f"{tr}: agreement")
            mean, diff = (x + y) / 2, x - y
            md, sd = diff.mean(), diff.std(ddof=1)
            ax2.scatter(mean, diff, s=14, color="#1f6f4a")
            for v, ls in ((md, "-"), (md - 1.96 * sd, "--"), (md + 1.96 * sd, "--")):
                ax2.axhline(v, color="0.4", ls=ls, lw=1)
            ax2.set(xlabel="mean of both", ylabel="LeafTrait − reference", title=f"{tr}: Bland–Altman")
        fig.tight_layout()
        fig.savefig(a.plot, dpi=150)
        print(f"plot -> {Path(a.plot).resolve()}")


if __name__ == "__main__":
    main()
