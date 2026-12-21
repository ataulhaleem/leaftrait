# Validating LeafTrait on your own leaves

The synthetic benchmark (`python validation/synthetic_benchmark.py`) shows the method measures
shapes of known size accurately. A paper also needs agreement with **real leaves measured another
way**. About one day of work covers the three checks below.

## 1. Objects of known size (scale and area)

1. Cut 10 shapes from stiff coloured card: squares and discs from about 0.5 to 20 cm².
   Measure each with calipers (squares: both sides; discs: two diameters) and compute the area.
2. Scan them on the grid sheet with your usual scanner settings, several per scan, in different
   positions and orientations.
3. Run LeafTrait and write `known.csv` with `file, leaf, area_cm2` (leaf numbers from the
   overlay previews).
4. `python validation/compare.py results.xlsx known.csv --plot known.png`

Expect a bias under ±1 %. A larger, constant bias points to the grid size or the scanner
resolution; a bias that grows with size points to scanner distortion.

## 2. Hand measurements of real leaves (all traits)

1. Choose 30–50 leaves across species and sizes, including a few awkward ones (hairy, pale,
   damaged, long petiole).
2. In **ImageJ / Fiji**, for each scan:
   - *Analyze ▸ Set Scale*: draw a straight line along 5 grid squares and enter the real length (10 cm).
   - Trace each leaf with the freehand tool (or *Image ▸ Adjust ▸ Threshold* and the wand tool),
     then *Analyze ▸ Measure* with *Area*, *Perimeter* and *Feret's diameter* switched on in
     *Set Measurements*.
   - Petiole length: segmented-line tool from the base of the blade to the end of the petiole.
   - Teeth: count by eye under zoom.
3. Put the values in `manual.csv` with LeafTrait's column names:
   `file, leaf, area_cm2, perimeter_cm, length_cm, petiole_length_mm, teeth_count`
   (ImageJ's *Feret* is `length_cm`). Leave cells empty where you did not measure.
4. `python validation/compare.py results.xlsx manual.csv --plot manual.png`

If two people trace the same 20 leaves, the spread between them shows how good "by hand" is;
LeafTrait only needs to agree with each person as well as they agree with each other.

## 3. Repeatability

Rescan 10 leaves three times, moving and rotating them between scans. For each leaf, the
coefficient of variation (sd / mean) of `area_cm2` across the three scans is the repeatability.
Expect well under 1 % for flat leaves.

## What `compare.py` reports

| Column | Meaning |
|---|---|
| `bias`, `bias_%` | Mean of LeafTrait − reference (absolute and relative). |
| `MAPE_%` | Mean absolute percentage error. |
| `R2` | Squared correlation. |
| `CCC` | Lin's concordance correlation: agreement with the 1:1 line (1 = perfect). |
| `LoA_low`, `LoA_high` | Bland–Altman 95 % limits of agreement: 95 % of differences fall in this range. |

`--plot` (needs `pip install matplotlib`) draws a 1:1 scatter and a Bland–Altman plot per trait.
