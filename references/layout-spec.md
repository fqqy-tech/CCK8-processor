# CCK8 Layout JSON

Use one layout JSON per plate design. Keep well mapping outside the script so the same processor can be reused for different drugs, cell lines, and concentration orders.

## Minimal Layout

```json
{
  "metadata": {
    "experiment": "TPL liposome on B16-F10",
    "cell_line": "B16-F10",
    "drug": "TPL liposome",
    "unit": "nM"
  },
  "subtract": "background_wells",
  "background_wells": ["A1:A12"],
  "no_cck8_wells": ["H1", "H12"],
  "control_group": "Blank control",
  "groups": [
    {"name": "TPL 160 nM", "concentration": 160, "wells": ["B2:G2"]},
    {"name": "Blank control", "wells": ["B8:G8"]}
  ]
}
```

## Well Ranges

Supported well syntax:

- Single well: `B2`
- Horizontal range: `B2:G2`
- Vertical range: `B2:B7`
- Rectangular range: `B2:G8`

The script expands ranges into individual wells. Avoid overlapping group wells unless there is a deliberate reason; overlap is reported as a QC flag.

## Background Choice

Choose `subtract` carefully:

- `background_wells`: subtract medium/CCK8/no-cell blank wells. This is common for CCK8 OD450.
- `no_cck8_wells`: subtract cell-only/no-CCK8 wells when this is the intended blank for the experiment.
- `none`: do not subtract a background.

If both blank wells and no-CCK8 wells exist, record both in the layout but set `subtract` to the one used for the final calculation.

## Controls

Set `control_group` to the group representing 100% viability, usually untreated cells or blank liposome vehicle control depending on the biological question. Use blank liposome as the control when evaluating toxicity from TPL-loaded liposomes relative to carrier exposure. Use untreated cells when evaluating total formulation effect versus no treatment.

## Replicates

Pass one input file per biological replicate plate:

```bash
python scripts/process_cck8.py --layout layout.json --input rep1.csv rep2.csv rep3.csv --outdir results
```

The script first summarizes technical wells within each plate, then summarizes viability across runs.
