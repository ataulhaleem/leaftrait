"""Browser interface:  leaftrait-app   (or: streamlit run leaftrait/app.py)"""
import base64
import io
import shutil
import sys
import tempfile
import time
from pathlib import Path, PurePosixPath

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from leaftrait.core import IMAGE_EXTS, Settings, list_images, measure_folder  # noqa: E402
from leaftrait.mass import add_mass, read_table  # noqa: E402
from leaftrait.picker import PickerUnavailable, pick_folder  # noqa: E402

st.set_page_config(page_title="LeafTrait", layout="wide")
st.title("LeafTrait")
st.caption("Area, shape, margin and colour of every leaf in a folder of scans. One row per leaf.")

IMG_TYPES = sorted(e.lstrip(".") for e in IMAGE_EXTS)

with st.sidebar:
    grid_cm = st.number_input("Grid square size (cm)", value=2.0, min_value=0.1, step=0.5,
                              help="Real size of one square of the background grid; used to convert pixels to cm.")
    min_leaf = st.number_input("Ignore blobs smaller than (cm²)", value=0.05, min_value=0.0, step=0.05)
    import importlib.util
    has_ocr = importlib.util.find_spec("rapidocr_onnxruntime") is not None
    ocr = st.checkbox("Read label text (slower)", value=False, disabled=not has_ocr,
                      help="Fills metadata, label_species, label_number, label_letter, label_date and leaf_key."
                      if has_ocr else "Not installed: label reading needs Python 3.11 or 3.12 and the OCR add-on "
                                      "(see README, Install).")
    COLOUR_REFS = {"auto": "Automatic: colour chart if in the scan, else the paper",
                   "card": "Colour chart only", "paper": "Paper only", "none": "None (raw scanner colours)"}
    colour_ref = st.selectbox("Colour calibration", list(COLOUR_REFS), format_func=COLOUR_REFS.get,
                              help="Colour chart: a 24-patch ColorChecker anywhere in the scan, found automatically; "
                                   "colours become comparable across scanners. Paper: the background is used as a "
                                   "white reference, removing colour casts and drift between scans. Leaf outlines "
                                   "and areas are not affected.")
    with st.expander("Advanced"):
        pet_w = st.number_input("Max petiole width (mm)", value=2.0, min_value=0.3, step=0.1,
                                help="Thinner parts at least 1.5 mm long are measured as petiole. Raise it for "
                                     "species with thick petioles.")
        tooth = st.number_input("Min tooth depth (mm)", value=0.25, min_value=0.05, step=0.05,
                                help="Smaller bumps on the margin are not counted as teeth.")
        paper_L = st.number_input("Paper reference lightness (L*)", value=90.0, min_value=50.0, max_value=100.0,
                                  step=1.0, help="With paper calibration the paper is mapped to neutral grey of "
                                                 "this lightness. Keep it the same for all runs of one study.")


def _browse():
    """Button callback: open the system folder dialog and put the result in the path box."""
    try:
        chosen = pick_folder()
    except PickerUnavailable as e:
        st.session_state.picker_msg = f"No folder window available on this system ({e}). Type or paste the path instead."
        return
    if chosen:
        st.session_state.folder_path = chosen
        st.session_state.picker_msg = ""


source = st.radio("Images", ["Folder on this computer", "Upload a folder", "Upload images"], horizontal=True,
                  label_visibility="collapsed")
uploads, folder = [], ""
if source == "Folder on this computer":
    c_path, c_btn = st.columns([6, 1], vertical_alignment="bottom")
    folder = c_path.text_input("Folder", key="folder_path", placeholder="Click Browse…, or paste a folder path",
                               help="Images are read where they are; nothing is copied. Subfolders are included.")
    c_btn.button("Browse…", on_click=_browse, width="stretch")
    if st.session_state.get("picker_msg"):
        st.warning(st.session_state.picker_msg)
    if folder.strip():
        fp = Path(folder.strip().strip('"').strip("'")).expanduser()
        st.caption(f"{len(list_images(fp))} images found" if fp.is_dir() else "This folder does not exist.")
elif source == "Upload a folder":
    # no type filter here: some browsers grey out folders when one is set; non-images are skipped later
    uploads = st.file_uploader("Drop a folder here, or click to choose one", accept_multiple_files="directory",
                               help="Use this when the app runs on another computer than your browser.")
else:
    uploads = st.file_uploader("Drop images here, or click to choose them", type=IMG_TYPES,
                               accept_multiple_files=True)
run = st.button("Run", type="primary", disabled=not (uploads or folder.strip()))


def _safe_rel(name: str) -> Path:
    """Relative path of an uploaded file, without drive letters or '..' parts."""
    parts = [p for p in PurePosixPath(name.replace("\\", "/")).parts if p not in ("", "/", ".", "..") and not p.endswith(":")]
    return Path(*parts) if parts else Path("image")


def _clear_previous():
    for k in ("overlay_dir", "upload_dir"):
        d = st.session_state.get(k)
        if d and Path(d).exists():
            shutil.rmtree(d, ignore_errors=True)
    for k in ("df", "shapes", "mass_df", "mass_report", "included"):
        st.session_state.pop(k, None)


if run:
    _clear_previous()
    upload_dir = None
    if uploads:
        upload_dir = Path(tempfile.mkdtemp(prefix="leaftrait_up_"))
        for f in uploads:
            dst = upload_dir / _safe_rel(f.name)
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(f.getbuffer())
        p = upload_dir
    else:
        p = Path(folder.strip().strip('"').strip("'")).expanduser()
        if not p.is_dir():
            st.error(f"Not a folder: {p}")
            st.stop()
    n = len(list_images(p))
    if n == 0:
        st.error("No images found.")
        st.stop()
    overlay_dir = Path(tempfile.mkdtemp(prefix="leaftrait_"))
    bar = st.progress(0.0, text=f"0 / {n} images")
    t0 = time.time()
    settings = Settings(grid_cm=grid_cm, min_leaf_cm2=min_leaf, ocr=ocr, petiole_max_width_mm=pet_w,
                        tooth_min_depth_mm=tooth, colour_ref=colour_ref, paper_L=paper_L)
    df, shapes = measure_folder(p, settings, overlay_dir=overlay_dir, with_shapes=True,
                                progress=lambda i, k: bar.progress(i / k, text=f"{i} / {k} images"))
    bar.empty()
    df["thumb"] = [str(overlay_dir / "thumbs" / f"{Path(f).stem}_{int(l)}.jpg") for f, l in zip(df["file"], df["leaf"])]
    if upload_dir is not None and len(df):  # show the uploaded names, not the temporary copy
        rel = lambda s: Path(s).relative_to(upload_dir).as_posix() if str(s).startswith(str(upload_dir)) else s  # noqa: E731
        df["path"] = df["path"].map(rel)
        for t in shapes.values():
            if "path" in t:
                t["path"] = t["path"].map(rel)
    st.session_state.update(df=df, shapes=shapes, overlay_dir=overlay_dir, upload_dir=upload_dir,
                            secs=time.time() - t0, included={})


def _thumb_uri(path: str) -> str | None:
    try:
        return "data:image/jpeg;base64," + base64.b64encode(Path(path).read_bytes()).decode()
    except OSError:
        return None


def _table() -> pd.DataFrame:
    """Results with SLA (if a mass table was added) and the reviewer's include/exclude choices."""
    df = st.session_state.get("mass_df", st.session_state.df).copy()
    inc = st.session_state.included
    df.insert(df.columns.get_loc("leaf") + 1, "included",
              [inc.get((p, int(l)), True) for p, l in zip(df["path"], df["leaf"])])
    return df.drop(columns=["thumb"], errors="ignore")


def _downloads(df: pd.DataFrame, key: str):
    c1, c2, _ = st.columns([1, 1, 4])
    c1.download_button("Download CSV", df.to_csv(index=False).encode(), "leaftrait_results.csv", "text/csv",
                       key=f"csv_{key}")
    buf = io.BytesIO()
    df.to_excel(buf, index=False)
    c2.download_button("Download Excel", buf.getvalue(), "leaftrait_results.xlsx", key=f"xlsx_{key}")


if "df" in st.session_state:
    base = st.session_state.df
    leaves = base[base["leaf"] > 0]
    problems = base[base["error"] != ""]
    flagged = leaves[leaves["qc_flag"] != ""]
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Images", base["path"].nunique())
    c2.metric("Leaves", len(leaves))
    c3.metric("Flagged for a look", len(flagged))
    c4.metric("Errors", len(problems))
    c5.metric("Time", f"{st.session_state.secs:.1f} s")

    t_table, t_review, t_image, t_mass, t_shape = st.tabs(
        ["Table", "Review leaves", "Check an image", "Dry mass → SLA", "Shape files"])

    with t_table:
        table = _table()
        if not table["included"].all():
            n_ex = int((~table["included"]).sum())
            st.caption(f"{n_ex} {'leaf' if n_ex == 1 else 'leaves'} excluded in *Review leaves*: "
                       "they stay in the table with included = False.")
        st.dataframe(table, width="stretch", height=460)
        _downloads(table, "table")
        if len(problems):
            with st.expander(f"{len(problems)} error(s)"):
                st.dataframe(problems[["file", "error"]], width="stretch")

    with t_review:
        st.caption("Each leaf with its outline (magenta) and petiole (red). Untick a leaf to exclude it.")
        only_flagged = st.toggle("Only leaves flagged for a look", value=len(flagged) > 0)
        view = (flagged if only_flagged else leaves).copy()
        inc = st.session_state.included
        cols = [c for c in ("file", "leaf", "leaf_key", "label_species", "area_cm2", "blade_area_cm2",
                            "petiole_length_mm", "teeth_count", "solidity", "qc_flag") if c in view.columns]
        ed = pd.DataFrame({
            "include": [inc.get((p, int(l)), True) for p, l in zip(view["path"], view["leaf"])],
            "leaf_image": [_thumb_uri(t) for t in view["thumb"]],
            **{c: view[c].values for c in cols},
        })
        out = st.data_editor(
            ed, hide_index=True, width="stretch", height=560, row_height=90, disabled=cols + ["leaf_image"],
            column_config={"leaf_image": st.column_config.ImageColumn("image", width="small"),
                           "include": st.column_config.CheckboxColumn("include")},
            key="review_editor")
        changed = False
        for p, l, keep in zip(view["path"], view["leaf"], out["include"]):
            if inc.get((p, int(l)), True) != bool(keep):
                inc[(p, int(l))] = bool(keep)
                changed = True
        if changed:
            st.rerun()

    with t_image:
        files = sorted(base["file"].unique())
        pick = st.selectbox("Image", files)
        ov = st.session_state.overlay_dir / (Path(pick).stem + "_overlay.jpg")
        left, right = st.columns([3, 2])
        if ov.exists():
            left.image(str(ov), width="stretch")
        else:
            left.info("No outline preview for this image.")
        right.dataframe(base[base["file"] == pick].drop(columns=["thumb"], errors="ignore").T.astype(str),
                        width="stretch", height=600)

    with t_mass:
        st.markdown(
            "Add a table of dry masses to get **SLA** (cm²/g) and **LMA** (g/m²). It needs `file` and `leaf` "
            "columns, or a `leaf_key` column (with label reading on), plus a column whose name contains "
            "*mass* or *weight* (`_mg` or `_g` in the name sets the unit; mg by default).")
        tmpl = base[base["leaf"] > 0][[c for c in ("leaf_key", "file", "leaf", "folder", "label_species")
                                       if c in base.columns]].assign(dry_mass_mg="")
        st.download_button("Download an empty mass table to fill in", tmpl.to_csv(index=False).encode(),
                           "leaftrait_mass_template.csv", "text/csv")
        mfile = st.file_uploader("Mass table (csv or xlsx)", type=["csv", "xlsx", "xls", "tsv", "txt"])
        if mfile is not None:
            try:
                mdf, report = add_mass(st.session_state.df.drop(columns=["thumb"], errors="ignore"),
                                       read_table(mfile, mfile.name))
                mdf["thumb"] = st.session_state.df["thumb"].values
                st.session_state.mass_df, st.session_state.mass_report = mdf, report
            except Exception as e:
                st.error(f"Could not use this table: {e}")
        if "mass_report" in st.session_state:
            st.success(st.session_state.mass_report)
            show = _table()
            st.dataframe(show[[c for c in ("file", "leaf", "leaf_key", "included", "tissue_area_cm2", "dry_mass_mg",
                                           "SLA_cm2_g", "SLA_blade_cm2_g", "LMA_g_m2") if c in show]],
                         width="stretch", height=380)
            _downloads(show, "mass")

    with t_shape:
        sh = st.session_state.shapes
        st.markdown(
            "- **Outlines**: blade outline points every 0.1 mm, in cm, one row per point (e.g. for *Momocs* in R).\n"
            "- **EFD**: normalised elliptic Fourier coefficients of the blade outline, invariant to size, "
            "rotation and starting point (a1…d20), one row per leaf, ready for PCA.")
        c1, c2, _ = st.columns([1, 1, 4])
        c1.download_button("Download outlines (CSV)", sh["outlines"].to_csv(index=False).encode(),
                           "leaftrait_outlines.csv", "text/csv")
        c2.download_button("Download EFD (CSV)", sh["efd"].to_csv(index=False).encode(), "leaftrait_efd.csv",
                           "text/csv")
