"""Join a dry-mass table to the leaf table and compute SLA and LMA.

The mass table needs either
  - a key column (leaf_key, leaf_id, id or key) matching LeafTrait's `leaf_key`, or
  - `file` and `leaf` columns matching LeafTrait's,
plus one mass column whose name contains "mass" or "weight". The unit is read from the column
name (`_mg` or `_g`, default mg).

SLA uses `tissue_area_cm2` (whole outline incl. petiole, minus holes), the usual choice when the
petiole was weighed with the leaf. `SLA_blade_cm2_g` uses the blade only, for when it was not.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

KEY_NAMES = ("leaf_key", "leaf_id", "id", "key")


def read_table(path_or_buffer, name: str | None = None) -> pd.DataFrame:
    name = str(name or path_or_buffer).lower()
    if name.endswith((".xlsx", ".xls")):
        return pd.read_excel(path_or_buffer)
    return pd.read_csv(path_or_buffer, sep=None, engine="python")  # , ; or tab


def _norm(s: pd.Series) -> pd.Series:
    return s.astype(str).str.strip().str.upper()


def add_mass(df: pd.DataFrame, mass: pd.DataFrame) -> tuple[pd.DataFrame, str]:
    """Return (table with dry_mass_mg, SLA_cm2_g, SLA_blade_cm2_g, LMA_g_m2) and a short report."""
    cols = {c.lower(): c for c in mass.columns}
    mcol = next((c for c in mass.columns if "mass" in c.lower() or "weight" in c.lower()), None)
    if mcol is None:
        raise ValueError("no column with 'mass' or 'weight' in its name")
    lc = mcol.lower()
    factor = 1000.0 if (lc.endswith("_g") or "(g)" in lc or lc.endswith(" g")) and "mg" not in lc else 1.0
    m = pd.DataFrame({"_mass_mg": pd.to_numeric(mass[mcol], errors="coerce") * factor})

    out = df.copy()
    if "file" in cols and "leaf" in cols:
        m["_k"] = _norm(mass[cols["file"]]) + "#" + mass[cols["leaf"]].astype(str).str.strip()
        out["_k"] = _norm(out["file"]) + "#" + out["leaf"].astype(str)
        how = "file + leaf"
    else:
        kcol = next((cols[k] for k in KEY_NAMES if k in cols), None)
        if kcol is None or "leaf_key" not in out.columns:
            raise ValueError("mass table needs a leaf_key/leaf_id column (and label reading on), "
                             "or 'file' and 'leaf' columns")
        m["_k"] = _norm(mass[kcol])
        out["_k"] = _norm(out["leaf_key"].fillna(""))
        dup = out["_k"].duplicated(keep=False) & (out["_k"] != "")
        out.loc[dup | (out["_k"] == ""), "_k"] = None  # never give one mass to two leaves
        how = f"{kcol} = leaf_key" + (f"; {int(dup.sum())} leaves skipped: their leaf_key is not unique" if dup.any() else "")
    m = m.dropna(subset=["_mass_mg"]).drop_duplicates("_k")
    out = out.drop(columns=[c for c in ("dry_mass_mg", "SLA_cm2_g", "SLA_blade_cm2_g", "LMA_g_m2") if c in out])
    out = out.merge(m, on="_k", how="left").rename(columns={"_mass_mg": "dry_mass_mg"}).drop(columns="_k")
    g = out["dry_mass_mg"] / 1000
    with np.errstate(divide="ignore", invalid="ignore"):
        out["SLA_cm2_g"] = out["tissue_area_cm2"] / g
        out["SLA_blade_cm2_g"] = out["blade_area_cm2"] / g
        out["LMA_g_m2"] = g / (out["tissue_area_cm2"] / 1e4)
    n_leaf = int((out.get("leaf", 0) > 0).sum())
    n_match = int(out["dry_mass_mg"].notna().sum())
    report = f"mass matched for {n_match} of {n_leaf} leaves (by {how}); {len(m) - n_match} mass rows unmatched"
    return out, report


def write_mass_template(df: pd.DataFrame, path: str | Path) -> None:
    """A table to fill in at the balance: one row per leaf, mass column empty."""
    keep = [c for c in ("leaf_key", "file", "leaf", "folder", "label_species") if c in df.columns]
    t = df[df.get("leaf", 0) > 0][keep].copy()
    t["dry_mass_mg"] = ""
    t.to_csv(path, index=False) if str(path).lower().endswith(".csv") else t.to_excel(path, index=False)
