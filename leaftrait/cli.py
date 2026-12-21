"""Command line: measure every leaf in a folder of scans and write a table.

    leaftrait <folder> [-o results.xlsx] [--grid-cm 2] [--overlays DIR] [--ocr] [--mass masses.csv]
    (or: python -m leaftrait ..., or: python leaftrait/cli.py ...)
"""
import argparse
import sys
import time
from pathlib import Path

if __package__ in (None, ""):  # run as a plain script: make the package importable
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "leaftrait"

from leaftrait.core import Settings, measure_folder  # noqa: E402
from leaftrait.mass import add_mass, read_table, write_mass_template  # noqa: E402


def _write(df, path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix.lower() in (".xlsx", ".xls"):
        df.to_excel(path, index=False)
    else:
        df.to_csv(path, index=False)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="leaftrait",
                                 description="Measure leaf area, shape, margin and colour in a folder of scans.")
    ap.add_argument("folder", help="folder with images (searched recursively)")
    ap.add_argument("-o", "--out", default="leaftrait_results.csv", help="output table, .csv or .xlsx")
    ap.add_argument("--grid-cm", type=float, default=2.0, help="real size of one grid square in cm (default 2)")
    ap.add_argument("--px-per-cm", type=float, help="fixed scale; skips grid detection")
    ap.add_argument("--min-leaf-cm2", type=float, default=0.05, help="ignore blobs smaller than this")
    ap.add_argument("--petiole-width-mm", type=float, default=2.0, help="max petiole width (default 2)")
    ap.add_argument("--tooth-depth-mm", type=float, default=0.25, help="min depth of a margin tooth (default 0.25)")
    ap.add_argument("--colour", choices=["auto", "card", "paper", "none"], default="auto",
                    help="colour calibration: auto = 24-patch colour chart if found in the scan, else the paper "
                         "(default); card; paper; none")
    ap.add_argument("--paper-L", type=float, default=90.0,
                    help="paper calibration maps the paper to neutral grey of this L* (default 90)")
    ap.add_argument("--overlays", help="folder for preview images with detected outlines")
    ap.add_argument("--ocr", action="store_true", help="read label text into metadata and label_* columns (slower)")
    ap.add_argument("--mass", help="table of dry masses (csv/xlsx) to compute SLA and LMA")
    ap.add_argument("--mass-template", help="write an empty mass table to fill in (csv/xlsx)")
    ap.add_argument("--outlines", help="write blade outline points (csv/xlsx), e.g. for Momocs in R")
    ap.add_argument("--efd", help="write elliptic Fourier coefficients of the blade outline (csv/xlsx)")
    ap.add_argument("--workers", type=int, help="images processed in parallel (default: number of CPU cores)")
    a = ap.parse_args(argv)

    st = Settings(grid_cm=a.grid_cm, px_per_cm=a.px_per_cm, min_leaf_cm2=a.min_leaf_cm2, ocr=a.ocr,
                  petiole_max_width_mm=a.petiole_width_mm, tooth_min_depth_mm=a.tooth_depth_mm,
                  colour_ref=a.colour, paper_L=a.paper_L)
    t0 = time.time()

    def progress(i, n):
        print(f"\r{i}/{n} images", end="", file=sys.stderr, flush=True)

    df, shapes = measure_folder(a.folder, st, overlay_dir=a.overlays, workers=a.workers, progress=progress,
                                with_shapes=True)
    print(file=sys.stderr)
    if a.mass:
        df, report = add_mass(df, read_table(a.mass))
        print(report)
    _write(df, Path(a.out))
    if a.outlines:
        _write(shapes["outlines"], Path(a.outlines))
    if a.efd:
        _write(shapes["efd"], Path(a.efd))
    if a.mass_template:
        write_mass_template(df, a.mass_template)
    n_img = df["path"].nunique() if len(df) else 0
    n_leaf = int((df.get("leaf", 0) > 0).sum()) if len(df) else 0
    n_err = int((df["error"] != "").sum()) if len(df) else 0
    n_flag = int((df["qc_flag"] != "").sum()) if len(df) else 0
    print(f"{n_img} images, {n_leaf} leaves, {n_err} errors, {n_flag} flagged for a look -> {a.out}"
          f"  ({time.time() - t0:.1f} s)")


if __name__ == "__main__":
    main()
