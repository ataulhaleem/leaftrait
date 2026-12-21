# LeafTrait

[![tests](https://github.com/ataulhaleem/leaftrait/actions/workflows/tests.yml/badge.svg)](https://github.com/ataulhaleem/leaftrait/actions/workflows/tests.yml)

Measures **area, shape, margin and colour** of every leaf in a folder of flatbed scans and writes
one table row per leaf. It separates blade from petiole, counts margin teeth, finds holes, reads
the label next to each leaf, joins dry masses for SLA/LMA, and exports outlines for shape analysis.

Works on Windows, macOS and Linux. Image processing runs in OpenCV (C++), so 50 scans take about
1 second on a laptop; reading labels (optional) adds about 1.5 s per scan.

**Scans it expects:** leaves laid flat on a light background with a printed grid of known square
size (used as the scale in every image), scanned in colour. Labels next to the leaves are fine.
Without a grid, give the scale yourself (`--px-per-cm`; 300 dpi = 118.11).

## Install

Download LeafTrait (on GitHub: **Code → Download ZIP**) and unzip it somewhere permanent, for
example in *Documents*. Then run the installer for your system. It needs an internet connection
once and takes 2–5 minutes. Everything goes into a `.venv` folder inside the LeafTrait folder;
nothing else on the computer is changed except the start icon. To uninstall, delete the folder
and the icon.

**Windows 10/11**
1. Double-click `install-windows.bat`. If Windows says *"Windows protected your PC"*, click
   **More info → Run anyway**.
2. If Python 3.12 is missing, the installer installs it (with `winget`). If that is not possible,
   it opens the Python download page: install Python 3.12, then double-click the installer again.
3. Start LeafTrait with the **LeafTrait** icon on the desktop.

**macOS**
1. Right-click `install-mac.command` → **Open** → **Open** (a plain double-click is blocked the
   first time because the file came from the internet). On macOS 15 or newer, if there is no
   *Open* button: **System Settings → Privacy & Security → Open Anyway**.
2. If Python 3.12 is missing, the installer uses Homebrew if you have it, or opens the Python
   download page: install the *macOS 64-bit universal2 installer* of Python 3.12, then run the
   installer again.
3. Start LeafTrait with **LeafTrait.command** on the desktop.

**Linux**
1. In a terminal, in the LeafTrait folder: `bash install-linux.sh`. If Python 3.12 is missing,
   install it first, e.g. `sudo apt install python3.12 python3.12-venv` (Ubuntu/Debian) or
   `sudo dnf install python3.12` (Fedora).
2. Start LeafTrait from the application menu, or with `./LeafTrait.sh`.

LeafTrait opens in your web browser; it runs only on your computer and does not upload anything.
Closing the black terminal window stops it.

**Python version.** Label reading (OCR) needs Python 3.11 or 3.12; the installers look for these.
Without label reading, Python 3.10 and 3.13 are tested automatically on GitHub (see the *tests* badge).

**Manual install** (any system, for the command line or your own Python environment):

```bash
python3.12 -m venv .venv
source .venv/bin/activate           # Windows: .venv\Scripts\activate
pip install ".[ocr]"                # leave out [ocr] if you do not need label reading
```

This adds two commands: `leaftrait` (command line) and `leaftrait-app` (browser page).

## Browser page

```bash
leaftrait-app
```

1. Choose the images. **Folder on this computer** (default) has a **Browse…** button that opens
   your system's folder window. **Upload a folder** / **Upload images** are for when LeafTrait runs
   on another computer, such as a lab server.
2. Set the grid square size (default 2 cm) and the colour calibration (see *Colour calibration*), and click **Run**.
3. Tabs:
   - **Table**: all measurements, download as CSV or Excel.
   - **Review leaves**: every leaf as a thumbnail, with its outline (magenta), petiole (red) and
     tooth tips (yellow). Untick a leaf to exclude it; it stays in the table with `included = False`.
   - **Check an image**: one scan with all outlines and its rows.
   - **Dry mass → SLA**: download an empty mass table, fill it in, upload it, get SLA and LMA.
   - **Shape files**: outline points and elliptic Fourier coefficients.

## Command line

```bash
leaftrait scans/ -o results.xlsx --overlays previews/
leaftrait scans/ -o results.xlsx --ocr --mass masses.csv --outlines outlines.csv --efd efd.csv
```

| Option | Default | Meaning |
|---|---|---|
| `--grid-cm` | 2 | Real size of one grid square. |
| `--px-per-cm` | – | Fixed scale instead of the grid (300 dpi = 118.11). |
| `--min-leaf-cm2` | 0.05 | Ignore smaller blobs. |
| `--petiole-width-mm` | 2 | Thinner parts ≥ 1.5 mm long count as petiole. Raise it for thick petioles. |
| `--tooth-depth-mm` | 0.25 | Smaller bumps on the margin are not teeth. |
| `--colour` | auto | Colour calibration: `auto`, `card`, `paper` or `none` (see *Colour calibration*). |
| `--paper-L` | 90 | Lightness the paper is mapped to in paper calibration. |
| `--overlays DIR` | – | Preview of each scan with outlines, plus one thumbnail per leaf. |
| `--ocr` | off | Read label text (see *Labels*). |
| `--mass FILE` | – | Dry-mass table → SLA and LMA (see *Dry mass*). |
| `--mass-template FILE` | – | Write an empty mass table to fill in at the balance. |
| `--outlines FILE` | – | Blade outline points, 0.1 mm apart, in cm (e.g. for *Momocs* in R). |
| `--efd FILE` | – | Normalised elliptic Fourier coefficients of the blade (20 harmonics). |
| `--workers` | CPU cores | Images processed in parallel. |

`python -m leaftrait …` works too.

## Columns

**Identity and scale**

| Column | Meaning |
|---|---|
| `file`, `path`, `folder`, `leaf` | Image, its folder, and the leaf number in it (top→bottom, left→right). |
| `scale_px_per_cm`, `scale_source` | Scale; `grid` = measured in this image, `folder median` = grid not found here. |

**Whole leaf** (outline including petiole)

| Column | Meaning |
|---|---|
| `area_cm2` | Area inside the outline (holes not subtracted). |
| `tissue_area_cm2` | `area_cm2` minus holes: use this for SLA. |
| `perimeter_cm`, `length_cm`, `width_cm` | Outline length; longest extent (max Feret) and the width at right angles to it. |
| `aspect_ratio`, `circularity`, `solidity`, `convexity`, `rectangularity` | length/width; 4π·area/perimeter²; area/convex hull; hull perimeter/perimeter; area/enclosing rectangle. |
| `eccentricity`, `ellipse_major_cm`, `ellipse_minor_cm`, `orientation_deg` | Best-fit ellipse; angle of the length axis. |

**Blade and petiole**

| Column | Meaning |
|---|---|
| `blade_area_cm2`, `blade_length_cm`, `blade_width_cm`, `blade_perimeter_cm` | Leaf without petiole. |
| `petiole_found`, `petiole_length_mm`, `petiole_area_cm2` | Petiole, if one was separated (see *Limits*). |

**Margin** (blade outline)

| Column | Meaning |
|---|---|
| `teeth_count`, `teeth_per_cm` | Teeth at least `--tooth-depth-mm` deep; apex and base of elongated leaves are not counted. |
| `tooth_depth_mm` | Median distance from a tooth tip to the line joining the sinuses either side. |
| `margin_roughness` | Perimeter / perimeter of a smoothed outline (1 = smooth). |

**Damage and colour** (blade; petiole, holes and edge pixels excluded; colours after calibration)

| Column | Meaning |
|---|---|
| `hole_area_cm2`, `hole_frac` | Holes: background showing through inside the outline. |
| `R/G/B_mean`, `R/G/B_sd` | 8-bit colour, mean and spread. |
| `L_mean`, `a_mean`, `b_mean` | CIELAB: lightness; a < 0 greener / > 0 redder; b > 0 yellower. |
| `hue_mean_deg`, `sat_mean`, `val_mean` | HSV hue (circular mean), saturation, value (0–1). |
| `GCC`, `ExG` | Green chromatic coordinate; excess-green index. |
| `frac_green`, `frac_yellow`, `frac_red_brown`, `frac_pale`, `frac_other` | Share of blade pixels per colour class. Defaults suit dried leaves (olive-green counts as green from hue 55°). |
| `colour_ref` | How this scan's colours were calibrated: `card`, `paper` or `none`. |
| `card_error_dE` | With a colour chart: mean CIEDE2000 error of the chart after correction (below 2 is good). |
| `bg_L`, `bg_a`, `bg_b` | Colour of the paper in this scan as scanned (before calibration), to see scanner drift. |

**Labels** (with `--ocr`), **quality**, **mass**

| Column | Meaning |
|---|---|
| `metadata` | Raw text of the label next to the leaf. |
| `label_number`, `label_letter`, `label_species`, `label_date` | Parsed from the text (patterns in `leaftrait/labels.py`; edit them for other label layouts). |
| `label_species_raw`, `label_note` | The code as read, and any repair (e.g. `S6` read, taken as `SG`). |
| `leaf_key` | `folder.species.numberLetter`, e.g. `site_A.BN.14A`. |
| `qc_flag` | Why a leaf deserves a look: low solidity (folded/torn), label not fully read, incomplete A/B pair, a `leaf_key` used twice. |
| `error` | Image unreadable, or no leaf found. |
| `dry_mass_mg`, `SLA_cm2_g`, `SLA_blade_cm2_g`, `LMA_g_m2` | With a mass table. SLA = `tissue_area_cm2` / mass; `SLA_blade` uses the blade only. |

## Colour calibration

Scanners differ, and drift over time. LeafTrait corrects the colour columns automatically; leaf
outlines, areas and shapes never depend on it.

- **Colour chart (best).** Put a 24-patch colour chart (X-Rite / Calibrite ColorChecker Classic,
  Mini or Passport, or a compatible chart) anywhere on the scanner bed, next to the leaves. It is
  found automatically, a colour correction is fitted to its known colours, and leaf colours become
  comparable across scanners, settings and years. The chart is outlined in cyan on the previews and
  is never measured as a leaf. One chart per scan is best; at least scan one at every session.
- **Paper (when there is no chart).** The paper or sleeve behind the leaves is used as a white
  reference: it is set to neutral grey of lightness `--paper-L`. This removes colour casts and
  brightness drift between scans, so colours are comparable within a study that used one kind of
  paper. It cannot correct how differently two scanners render strong colours.

`auto` (default) uses the chart when one is in the scan and the paper otherwise; if some scans of a
folder have a chart and others do not, the others get a `qc_flag`. `none` gives the raw scanner
colours.

## Labels

The label text is read in all four orientations, and each piece of text goes to the nearest
leaf. Text is only extracted, never invented. One repair is made to handwritten species codes,
and it is always noted in `label_note`. Codes read often are real; a rare read one character away
from exactly one real code is taken as that code (`S6` → `SG`), and the two leaves of a pair
(same number, same scan) share the code that was read clearly.

## Dry mass

The mass table needs `file` + `leaf` columns (as in the template), or a `leaf_key` column, plus
one column with *mass* or *weight* in its name (`_mg` or `_g` sets the unit; mg by default).
Leaves whose `leaf_key` is not unique are never matched by key; use `file` + `leaf` for those.

## Accuracy

`python validation/synthetic_benchmark.py` draws 180 leaves of known size (0.2–15 cm², any
rotation, toothed or entire, with or without petiole, JPEG quality 70–95, scanner noise) on a
2 cm grid at 300 dpi and compares. Result (`validation/benchmark_result.txt`):

| Trait | Result |
|---|---|
| Leaves found | 180 / 180, no false detections |
| Scale from grid | within 0.03 % |
| Area | bias +0.15 %, mean absolute error 0.27 %, R² = 1.000 |
| Blade area | bias +0.22 %, mean absolute error 0.40 % |
| Petiole | found on 59/59 stalked leaves, wrongly on 1/121; length error 1.6 % |
| Teeth, spaced ≤ 5 mm | 18/28 exact, 25/28 within ±2 |
| Teeth, spaced > 5 mm | not reliable (see *Limits*) |

Colour (`pytest`; the same leaves scanned with four different colour casts, ΔE = CIELAB distance;
1 is about the smallest visible difference):

| Calibration | Error against the true colour | Same leaf, largest difference between scans |
|---|---|---|
| none | 5.1 (up to 8.8) | 12.8 |
| paper | 0.9 | 1.0 |
| colour chart | 1.0 (chart fit 0.8–0.9 CIEDE2000) | 1.4 |

`pytest` runs the same kind of checks as unit tests. To validate on your own leaves (hand
measurements in ImageJ, objects of known size), see [validation/VALIDATION.md](validation/VALIDATION.md).

## Limits

- **Folded, overlapping or torn leaves** give the outline of what is visible; folded leaves get a `qc_flag`.
- **Pale or hairy margins** (e.g. glaucous willows) can be partly missed where they are nearly
  paper-coloured. This makes small notches that may be counted as teeth: check the yellow dots in *Review leaves*.
- **Teeth** are counted reliably when spaced up to about 5 mm apart. Wide, shallow undulations
  are not counted.
- **Petioles wider than `--petiole-width-mm`** are not separated (`petiole_found = False`), and
  their area stays in the blade.
- **Colour without a chart** is referenced to the paper only: comparable within a study that used
  one kind of paper, not across scanners. Scan a colour chart for absolute colours.
- **Installers** were tested on macOS; the Windows and Linux installers follow the same steps but
  have not yet been run on those systems.

## Licence and citation

LeafTrait is free software under the [MIT licence](LICENSE). If you use it in a publication,
please cite it as given in [CITATION.cff](CITATION.cff) (GitHub shows a *Cite this repository*
button).

## Use of AI

The code was written with the help of Claude Code (Anthropic's AI coding assistant, model Claude Opus 5.5).