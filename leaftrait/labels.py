"""Turn raw label text (OCR) into columns, and check that A/B pairs are complete.

The patterns below match labels like:
    INDIVIDUAL LEAF ID: SITE A1 - __ .14B   Species: BN   Date: 7/7-2019
Edit PATTERNS for other label layouts. Text is only extracted, never corrected: a misread
character stays misread, and a missing match leaves the cell empty.
"""
from __future__ import annotations

import re

import pandas as pd

PATTERNS = {
    # ".14B" -> number 14, letter B
    "id": re.compile(r"\.\s*(\d{1,3})\s*([A-Za-z])\b"),
    # "Species: BN" (the code must follow on the same text line)
    "species": re.compile(r"Species\s*:?\s*([A-Za-z0-9]{2,6})\b"),
    # "7/7-2019", "11/7_-2019" -> kept as written: day/month order is not interpreted
    "date": re.compile(r"(\d{1,2}\s*/\s*\d{1,2})\D{0,3}((?:19|20)\d\d)"),
}


def parse(text: str) -> dict:
    text = text or ""
    out = {"label_number": None, "label_letter": None, "label_species": None, "label_date": None}
    if m := PATTERNS["id"].search(text):
        out["label_number"] = int(m.group(1))
        out["label_letter"] = m.group(2).upper()
    if m := PATTERNS["species"].search(text):
        out["label_species"] = m.group(1).upper()
    if m := PATTERNS["date"].search(text):
        out["label_date"] = f"{m.group(1).replace(' ', '')}-{m.group(2)}"
    return out


def add_label_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Add label_* columns and leaf_key (folder.species.numberLetter), and flag pair problems."""
    if "metadata" not in df.columns or not df["metadata"].fillna("").str.strip().any():
        return df
    parsed = pd.DataFrame([parse(t) for t in df["metadata"].fillna("")], index=df.index)
    df = pd.concat([df, parsed], axis=1)
    flags = {i: [] for i in df.index}
    notes = {i: [] for i in df.index}
    df = _resolve_species(df, flags, notes)
    df["label_note"] = ["; ".join(notes[i]) for i in df.index]

    def key(r):
        if r.label_number is None or pd.isna(r.label_number) or not r.label_letter or not r.label_species:
            return None
        return f"{r.folder}.{r.label_species}.{int(r.label_number):02d}{r.label_letter}"

    df["leaf_key"] = df.apply(key, axis=1)
    has = df["leaf_key"].notna()
    for i in df.index[~has & (df.get("leaf", 0) > 0)]:
        flags[i].append("label not fully read")
    dup = df["leaf_key"].duplicated(keep=False) & has
    for i in df.index[dup]:
        flags[i].append("same leaf_key on another scan (re-sampled on another date, or a misread number?)")
    # pairs: every (folder, species, number) should have each letter used in that folder
    ok = df[has]
    letters = ok.groupby("folder")["label_letter"].agg(lambda s: set(s))
    for (fol, spc, num), g in ok.groupby(["folder", "label_species", "label_number"]):
        missing = letters[fol] - set(g["label_letter"])
        if missing:
            for i in g.index:
                flags[i].append(f"pair incomplete: no {'/'.join(sorted(missing))} for {spc} {int(num):02d}")
    df["qc_flag"] = [
        "; ".join(x for x in [q if isinstance(q, str) else ""] + flags[i] if x)
        for i, q in zip(df.index, df["qc_flag"])
    ]
    return df


def _edit_distance(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _resolve_species(df: pd.DataFrame, flags: dict, notes: dict) -> pd.DataFrame:
    """Handwritten codes are often misread (SG -> S6, BN -> 8N). Two safe repairs, both flagged:
    1. vocabulary: codes read at least 3 times are real, unless one character away from a code
       read 5x more often; any other read one character away from exactly one real code is
       taken as that code;
    2. pairs: leaves with the same number on the same scan share a species; when one read is a
       real code and the other is missing or unclear, both get the real code.
    The original read stays in label_species_raw."""
    df["label_species_raw"] = df["label_species"]
    reads = df["label_species"].dropna()
    if reads.empty:
        return df
    counts = reads.value_counts()  # most frequent first
    vocab = set()
    for code, n in counts.items():
        lookalike = any(_edit_distance(code, v) <= 1 and counts[v] >= 5 * n for v in vocab)
        if n >= 3 and not lookalike:
            vocab.add(code)
    if not vocab:
        return df
    sp = {}
    for i, v in df["label_species"].items():
        if isinstance(v, str) and v not in vocab:
            near = [c for c in vocab if _edit_distance(v, c) <= 1]
            sp[i] = near[0] if len(near) == 1 else None
        else:
            sp[i] = v if isinstance(v, str) else None
    has_num = df["label_number"].notna()
    for _, g in df[has_num].groupby(["path", "label_number"]):
        codes = {sp[i] for i in g.index if sp[i] in vocab}
        if len(codes) == 1:
            code = codes.pop()
            for i in g.index:
                sp[i] = code
        elif len(codes) > 1:
            for i in g.index:
                flags[i].append("species differs between the two leaves of this pair")
    for i in df.index:
        raw = df.at[i, "label_species_raw"]
        if sp[i] and sp[i] != raw:
            notes[i].append(f"species read as {raw if isinstance(raw, str) else 'nothing'}, taken as {sp[i]}")
        df.at[i, "label_species"] = sp[i]
    return df
