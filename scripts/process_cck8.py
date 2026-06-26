#!/usr/bin/env python3
"""Process CCK8/CCK-8 96-well plate absorbance data."""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import statistics
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple


ROWS = "ABCDEFGH"
COLS = [str(i) for i in range(1, 13)]


def well_to_rc(well: str) -> Tuple[int, int]:
    well = well.strip().upper()
    if len(well) < 2 or well[0] not in ROWS:
        raise ValueError(f"Invalid well: {well}")
    col = int(well[1:])
    if col < 1 or col > 12:
        raise ValueError(f"Invalid well column: {well}")
    return ROWS.index(well[0]), col - 1


def rc_to_well(row: int, col: int) -> str:
    return f"{ROWS[row]}{col + 1}"


def expand_wells(items: Sequence[str]) -> List[str]:
    wells: List[str] = []
    for item in items:
        item = item.strip().upper()
        if not item:
            continue
        if ":" not in item:
            well_to_rc(item)
            wells.append(item)
            continue
        start, end = item.split(":", 1)
        r1, c1 = well_to_rc(start)
        r2, c2 = well_to_rc(end)
        for r in range(min(r1, r2), max(r1, r2) + 1):
            for c in range(min(c1, c2), max(c1, c2) + 1):
                wells.append(rc_to_well(r, c))
    return wells


def parse_float(value: Any) -> Optional[float]:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def read_csv_like(path: Path) -> List[List[Any]]:
    delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    with path.open("r", newline="", encoding="utf-8-sig") as handle:
        return [row for row in csv.reader(handle, delimiter=delimiter)]


def read_xlsx(path: Path) -> List[List[Any]]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise SystemExit("Reading .xlsx requires openpyxl. Install it or export as CSV.") from exc
    wb = load_workbook(path, data_only=True, read_only=True)
    ws = wb.active
    rows = [[cell for cell in row] for row in ws.iter_rows(values_only=True)]
    wb.close()
    return rows


def read_plate(path: Path) -> Dict[str, float]:
    rows = read_xlsx(path) if path.suffix.lower() in {".xlsx", ".xlsm"} else read_csv_like(path)
    rows = [row for row in rows if any(str(cell).strip() for cell in row if cell is not None)]

    candidates: List[List[Optional[float]]] = []
    for raw in rows:
        values = [parse_float(cell) for cell in raw]
        candidates.append(values)

    # Headered format: first row has column numbers and each data row starts with A-H.
    for start in range(0, max(1, len(rows) - 7)):
        block = rows[start : start + 9]
        if len(block) >= 9:
            possible = []
            ok = True
            for idx, expected_row in enumerate(ROWS, start=1):
                row = block[idx]
                if not row or str(row[0]).strip().upper() != expected_row:
                    ok = False
                    break
                nums = [parse_float(cell) for cell in row[1:13]]
                if len(nums) < 12 or any(v is None for v in nums):
                    ok = False
                    break
                possible.append([float(v) for v in nums if v is not None])
            if ok:
                return matrix_to_plate(possible)

    # Unheadered format: find first 8 consecutive rows with at least 12 numeric cells.
    for start in range(0, max(1, len(candidates) - 7)):
        matrix: List[List[float]] = []
        ok = True
        for row in candidates[start : start + 8]:
            nums = [v for v in row if v is not None]
            if len(nums) < 12:
                ok = False
                break
            matrix.append([float(v) for v in nums[:12]])
        if ok and len(matrix) == 8:
            return matrix_to_plate(matrix)

    raise SystemExit(f"Could not find an 8 x 12 plate matrix in {path}")


def matrix_to_plate(matrix: Sequence[Sequence[float]]) -> Dict[str, float]:
    if len(matrix) != 8 or any(len(row) < 12 for row in matrix):
        raise ValueError("Plate matrix must be 8 rows x 12 columns.")
    return {rc_to_well(r, c): float(matrix[r][c]) for r in range(8) for c in range(12)}


def mean(values: Sequence[float]) -> float:
    return statistics.fmean(values) if values else float("nan")


def sd(values: Sequence[float]) -> float:
    return statistics.stdev(values) if len(values) > 1 else 0.0


def sem(values: Sequence[float]) -> float:
    return sd(values) / math.sqrt(len(values)) if len(values) > 1 else 0.0


def cv_percent(values: Sequence[float]) -> float:
    m = mean(values)
    if not values or abs(m) < 1e-12:
        return float("nan")
    return sd(values) / abs(m) * 100.0


def load_layout(path: Path) -> Dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        layout = json.load(handle)
    if "groups" not in layout or not isinstance(layout["groups"], list):
        raise SystemExit("Layout must contain a groups list.")
    return layout


def build_well_map(layout: Dict[str, Any]) -> Tuple[Dict[str, Dict[str, Any]], List[Dict[str, str]]]:
    mapping: Dict[str, Dict[str, Any]] = {}
    flags: List[Dict[str, str]] = []
    for group in layout["groups"]:
        for well in expand_wells(group.get("wells", [])):
            if well in mapping:
                flags.append({"scope": "layout", "item": well, "flag": "overlapping_group_well"})
            mapping[well] = group
    return mapping, flags


def selected_background(layout: Dict[str, Any], plate: Dict[str, float]) -> Tuple[str, List[str], float]:
    subtract = layout.get("subtract", "background_wells")
    if subtract == "none":
        return "none", [], 0.0
    key = "no_cck8_wells" if subtract == "no_cck8_wells" else "background_wells"
    wells = expand_wells(layout.get(key, []))
    values = [plate[w] for w in wells if w in plate]
    if not values:
        raise SystemExit(f"No usable wells found for background key: {key}")
    return key, wells, mean(values)


def summarize_run(
    run_name: str,
    plate: Dict[str, float],
    layout: Dict[str, Any],
    well_map: Dict[str, Dict[str, Any]],
    cv_limit: float,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, str]], float, str]:
    bg_key, bg_wells, bg_mean = selected_background(layout, plate)
    flags: List[Dict[str, str]] = []
    normalized: List[Dict[str, Any]] = []

    for well, raw in plate.items():
        group = well_map.get(well)
        normalized.append(
            {
                "run": run_name,
                "well": well,
                "raw_od": raw,
                "background_key": bg_key,
                "background_mean": bg_mean,
                "corrected_od": raw - bg_mean,
                "group": group.get("name") if group else "",
                "concentration": group.get("concentration", "") if group else "",
            }
        )

    summaries: List[Dict[str, Any]] = []
    control_name = layout.get("control_group")
    control_mean: Optional[float] = None
    by_group: Dict[str, List[float]] = {}
    group_meta: Dict[str, Dict[str, Any]] = {}

    for group in layout["groups"]:
        name = group["name"]
        wells = expand_wells(group.get("wells", []))
        missing = [w for w in wells if w not in plate]
        if missing:
            flags.append({"scope": run_name, "item": name, "flag": "missing_wells:" + ",".join(missing)})
        values = [plate[w] - bg_mean for w in wells if w in plate]
        by_group[name] = values
        group_meta[name] = group
        if name == control_name:
            control_mean = mean(values)

    if control_mean is None or math.isnan(control_mean) or abs(control_mean) < 1e-12:
        flags.append({"scope": run_name, "item": str(control_name), "flag": "invalid_control_mean"})

    for name, values in by_group.items():
        group = group_meta[name]
        group_mean = mean(values)
        group_sd = sd(values)
        group_cv = cv_percent(values)
        viability = float("nan")
        if control_mean is not None and abs(control_mean) >= 1e-12:
            viability = group_mean / control_mean * 100.0
        if values and any(v < 0 for v in values):
            flags.append({"scope": run_name, "item": name, "flag": "negative_corrected_od"})
        if len(values) > 1 and not math.isnan(group_cv) and group_cv > cv_limit:
            flags.append({"scope": run_name, "item": name, "flag": f"high_cv:{group_cv:.1f}%"})
        summaries.append(
            {
                "run": run_name,
                "group": name,
                "concentration": group.get("concentration", ""),
                "n_wells": len(values),
                "mean_corrected_od": group_mean,
                "sd_corrected_od": group_sd,
                "cv_percent": group_cv,
                "viability_percent": viability,
                "inhibition_percent": 100.0 - viability if not math.isnan(viability) else float("nan"),
            }
        )

    return normalized, summaries, flags, bg_mean, bg_key


def summarize_overall(per_run: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for row in per_run:
        grouped.setdefault(row["group"], []).append(row)
    out: List[Dict[str, Any]] = []
    for group, rows in grouped.items():
        viabilities = [float(r["viability_percent"]) for r in rows if not math.isnan(float(r["viability_percent"]))]
        ods = [float(r["mean_corrected_od"]) for r in rows if not math.isnan(float(r["mean_corrected_od"]))]
        concentration = rows[0].get("concentration", "")
        vmean = mean(viabilities)
        out.append(
            {
                "group": group,
                "concentration": concentration,
                "n_runs": len(viabilities),
                "mean_corrected_od": mean(ods),
                "sd_corrected_od": sd(ods),
                "mean_viability_percent": vmean,
                "sd_viability_percent": sd(viabilities),
                "sem_viability_percent": sem(viabilities),
                "mean_inhibition_percent": 100.0 - vmean if not math.isnan(vmean) else float("nan"),
            }
        )
    return out


def numeric_dose_rows(overall: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    rows = []
    for row in overall:
        try:
            conc = float(row["concentration"])
        except (TypeError, ValueError):
            continue
        rows.append({**row, "concentration": conc})
    return sorted(rows, key=lambda r: r["concentration"])


def estimate_ic50(dose_rows: Sequence[Dict[str, Any]]) -> Tuple[str, Optional[float]]:
    points = [(float(r["concentration"]), float(r["mean_viability_percent"])) for r in dose_rows]
    points = [(c, v) for c, v in points if c > 0 and not math.isnan(v)]
    if len(points) < 2:
        return "not_enough_numeric_doses", None

    try:
        import numpy as np
        from scipy.optimize import curve_fit

        x = np.array([p[0] for p in points], dtype=float)
        y = np.array([p[1] for p in points], dtype=float)

        def four_pl(xv, bottom, top, ic50, hill):
            return bottom + (top - bottom) / (1.0 + (xv / ic50) ** hill)

        guess = [min(y), max(y), float(np.median(x)), 1.0]
        bounds = ([0.0, 0.0, min(x) / 100.0, -10.0], [200.0, 200.0, max(x) * 100.0, 10.0])
        popt, _ = curve_fit(four_pl, x, y, p0=guess, bounds=bounds, maxfev=20000)
        return "four_parameter_logistic", float(popt[2])
    except Exception:
        ordered = sorted(points)
        for (c1, v1), (c2, v2) in zip(ordered, ordered[1:]):
            if (v1 - 50.0) == 0:
                return "exact_point", c1
            if (v1 - 50.0) * (v2 - 50.0) <= 0 and c1 != c2 and v1 != v2:
                log_c1 = math.log10(c1)
                log_c2 = math.log10(c2)
                frac = (50.0 - v1) / (v2 - v1)
                return "log_linear_interpolation", 10 ** (log_c1 + frac * (log_c2 - log_c1))
        return "no_50_percent_crossing", None


def write_csv(path: Path, rows: Sequence[Dict[str, Any]]) -> None:
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    fields: List[str] = []
    for row in rows:
        for key in row:
            if key not in fields:
                fields.append(key)
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: format_value(row.get(field, "")) for field in fields})


def format_value(value: Any) -> Any:
    if isinstance(value, float):
        if math.isnan(value):
            return ""
        return f"{value:.6g}"
    return value


def write_xlsx(path: Path, sheets: Dict[str, Sequence[Dict[str, Any]]]) -> bool:
    try:
        from openpyxl import Workbook
    except ImportError:
        return False
    wb = Workbook()
    default = wb.active
    wb.remove(default)
    for sheet_name, rows in sheets.items():
        ws = wb.create_sheet(sheet_name[:31])
        if not rows:
            continue
        fields: List[str] = []
        for row in rows:
            for key in row:
                if key not in fields:
                    fields.append(key)
        ws.append(fields)
        for row in rows:
            ws.append([format_value(row.get(field, "")) for field in fields])
    wb.save(path)
    return True


def write_plot(path: Path, dose_rows: Sequence[Dict[str, Any]], ic50: Optional[float]) -> bool:
    cache_dir = path.parent / ".matplotlib"
    cache_dir.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("MPLCONFIGDIR", str(cache_dir))
    try:
        import matplotlib.pyplot as plt
    except ImportError:
        return False
    if not dose_rows:
        return False
    x = [float(r["concentration"]) for r in dose_rows]
    y = [float(r["mean_viability_percent"]) for r in dose_rows]
    yerr = [float(r.get("sem_viability_percent") or 0) for r in dose_rows]
    plt.figure(figsize=(6, 4))
    plt.errorbar(x, y, yerr=yerr, marker="o", linestyle="-", capsize=3)
    plt.xscale("log")
    plt.axhline(50, color="gray", linestyle="--", linewidth=1)
    if ic50:
        plt.axvline(ic50, color="red", linestyle="--", linewidth=1)
        plt.text(ic50, 52, f"IC50={ic50:.3g}", rotation=90, va="bottom", ha="right")
    plt.xlabel("Concentration")
    plt.ylabel("Viability (%)")
    plt.tight_layout()
    plt.savefig(path, dpi=200)
    plt.close()
    return True


def make_layout_template(path: Path) -> None:
    layout = {
        "metadata": {"experiment": "", "cell_line": "", "drug": "", "unit": "nM"},
        "subtract": "background_wells",
        "background_wells": ["A1:A12"],
        "no_cck8_wells": ["H1", "H12"],
        "control_group": "Untreated control",
        "groups": [
            {"name": "Drug 100 nM", "concentration": 100, "wells": ["B2:G2"]},
            {"name": "Untreated control", "wells": ["B8:G8"]},
        ],
    }
    path.write_text(json.dumps(layout, indent=2), encoding="utf-8")


def make_plate_template(path: Path) -> None:
    rows = [[""] + COLS]
    for row in ROWS:
        rows.append([row] + ["" for _ in COLS])
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        csv.writer(handle).writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description="Process CCK8 96-well absorbance data.")
    parser.add_argument("--layout", type=Path, help="Layout JSON file.")
    parser.add_argument("--input", nargs="+", type=Path, help="Plate CSV/TSV/XLSX files, one per run.")
    parser.add_argument("--outdir", type=Path, default=Path("cck8-results"), help="Output directory.")
    parser.add_argument("--cv-limit", type=float, default=15.0, help="Technical replicate CV warning threshold.")
    parser.add_argument("--make-layout-template", type=Path, help="Write a starter layout JSON and exit.")
    parser.add_argument("--make-plate-template", type=Path, help="Write an empty 8 x 12 CSV template and exit.")
    args = parser.parse_args()

    if args.make_layout_template:
        make_layout_template(args.make_layout_template)
        print(f"Wrote layout template: {args.make_layout_template}")
        return
    if args.make_plate_template:
        make_plate_template(args.make_plate_template)
        print(f"Wrote plate template: {args.make_plate_template}")
        return
    if not args.layout or not args.input:
        parser.error("--layout and --input are required unless creating templates.")

    layout = load_layout(args.layout)
    well_map, layout_flags = build_well_map(layout)
    all_wells: List[Dict[str, Any]] = []
    per_run: List[Dict[str, Any]] = []
    flags: List[Dict[str, str]] = list(layout_flags)
    bg_rows: List[Dict[str, Any]] = []

    for idx, path in enumerate(args.input, start=1):
        plate = read_plate(path)
        run_name = path.stem or f"run{idx}"
        normalized, summaries, run_flags, bg_mean, bg_key = summarize_run(
            run_name, plate, layout, well_map, args.cv_limit
        )
        all_wells.extend(normalized)
        per_run.extend(summaries)
        flags.extend(run_flags)
        bg_rows.append({"run": run_name, "background_key": bg_key, "background_mean": bg_mean})

    overall = summarize_overall(per_run)
    dose_rows = numeric_dose_rows(overall)
    ic50_method, ic50 = estimate_ic50(dose_rows)
    ic50_rows = [{"method": ic50_method, "ic50": ic50 if ic50 is not None else ""}]
    if ic50 is None:
        flags.append({"scope": "dose_response", "item": "IC50", "flag": ic50_method})

    args.outdir.mkdir(parents=True, exist_ok=True)
    write_csv(args.outdir / "normalized_wells.csv", all_wells)
    write_csv(args.outdir / "per_run_summary.csv", per_run)
    write_csv(args.outdir / "overall_summary.csv", overall)
    write_csv(args.outdir / "dose_response.csv", dose_rows)
    write_csv(args.outdir / "ic50.csv", ic50_rows)
    write_csv(args.outdir / "background.csv", bg_rows)
    write_csv(args.outdir / "qc_flags.csv", flags)
    wrote_xlsx = write_xlsx(
        args.outdir / "cck8_report.xlsx",
        {
            "overall_summary": overall,
            "per_run_summary": per_run,
            "normalized_wells": all_wells,
            "dose_response": dose_rows,
            "ic50": ic50_rows,
            "background": bg_rows,
            "qc_flags": flags,
        },
    )
    wrote_plot = write_plot(args.outdir / "dose_response.png", dose_rows, ic50)

    print(f"Wrote results to: {args.outdir}")
    print(f"IC50 method: {ic50_method}; IC50: {format_value(ic50) if ic50 is not None else 'NA'}")
    print(f"QC flags: {len(flags)}")
    if not wrote_xlsx:
        print("Skipped cck8_report.xlsx because openpyxl is unavailable.")
    if not wrote_plot:
        print("Skipped dose_response.png because matplotlib is unavailable or no dose rows exist.")


if __name__ == "__main__":
    main()
