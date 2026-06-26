---
name: cck8-data-processor
description: Process CCK8/CCK-8 cell viability absorbance data from 96-well plate reader exports. Use when analyzing OD450 data, mapping wells to treatment groups, subtracting blank/no-CCK8 background, calculating viability/inhibition, summarizing n=3 replicates, checking QC/CV outliers, plotting dose response, or estimating IC50 for drug concentration experiments.
---

# CCK8 Data Processor

## Workflow

Use this skill for CCK8/CCK-8 OD450 experiments, especially 96-well plate assays with drug concentration gradients and control wells.

1. Ask for or locate the raw plate-reader data files. Prefer `.csv`, `.tsv`, or `.xlsx` exports containing an 8 x 12 absorbance matrix. If the user only has photos, extract the table manually or with OCR first, then save it as CSV/XLSX before running the script.
2. Ask for or create a layout JSON file that maps wells to treatment groups, blank/no-CCK8 wells, units, and control group.
3. Run `scripts/process_cck8.py` with all replicate plate files and the layout.
4. Review QC flags before interpreting the final viability/IC50 results.
5. Report the calculation method explicitly: background wells used, control group used for 100% viability, replicate level, and any excluded or flagged wells.

## Quick Commands

Create starter files:

```bash
python scripts/process_cck8.py --make-layout-template layout.json
python scripts/process_cck8.py --make-plate-template plate-template.csv
```

Ready-to-copy templates also live at `references/layout-template.json` and `references/plate-template.csv`.

Analyze one or more plate files:

```bash
python scripts/process_cck8.py --layout layout.json --input run1.csv run2.csv run3.csv --outdir results
```

For this user's TPL liposome/B16-F10 experiment, start from `references/tpl-liposome-b16f10.layout.json` and edit the two no-CCK8 wells to match the actual plate.

## Data Rules

- Accept plate matrices with rows A-H and columns 1-12, with or without row/column headers.
- Use background-corrected OD: `corrected_od = raw_od - mean(background wells)`.
- Use viability: `group corrected mean / control corrected mean * 100`.
- Use inhibition when useful: `100 - viability`.
- Treat biological replicate plates as independent runs when multiple input files are passed.
- Flag high technical replicate CV by default at 15%, low/negative corrected OD, missing wells, and control problems.
- Estimate IC50 only from numeric concentration groups. If SciPy is installed, use a 4-parameter logistic fit; otherwise use log-linear interpolation around 50% viability.

## Layout Reference

Read `references/layout-spec.md` when creating or troubleshooting a layout. The important fields are:

- `metadata`: experiment, cell line, drug, date, unit.
- `subtract`: `background_wells`, `no_cck8_wells`, or `none`.
- `background_wells`: wells used for plate/media/CCK8 blank subtraction.
- `no_cck8_wells`: cell wells without CCK8, if measured.
- `control_group`: treatment group used as 100% viability.
- `groups`: treatment groups with `name`, optional numeric `concentration`, and `wells`.

## Output

The script writes:

- `normalized_wells.csv`: every well with raw OD, corrected OD, group, concentration, and run.
- `per_run_summary.csv`: technical replicate mean/SD/CV and run-level viability.
- `overall_summary.csv`: n-run mean viability, SD, SEM, and inhibition.
- `qc_flags.csv`: warnings to inspect before using the result.
- `dose_response.csv`: numeric concentration groups used for IC50/plots.
- `dose_response.png`: generated when matplotlib is available.
- `cck8_report.xlsx`: generated when openpyxl is available.
