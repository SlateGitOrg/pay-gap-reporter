"""Static validation of the Tableau workbook plus evaluation of its calculations.

Checks (a) the workbook parses and its structure is consistent, (b) every declared column exists
in the exported CSV, (c) every calculated field only references existing fields and matches the
reference metric registry, and (d) a mini evaluator run on the CSV rows gives the same per-category
and company-wide numbers as the Python reference implementation.
"""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from .indicators import mean_gap, median_gap
from .twb import (
    CALC_BY_NAME,
    CALCS,
    DASHBOARD,
    TABLE_BY_KEY,
    TABLES,
    THRESHOLD_LINE,
    WORKSHEETS,
)
from .twb_eval import Evaluator, FormulaError, field_references

TOLERANCE = 1e-9
_SHELF_REF = re.compile(r"\[(federated\.[0-9a-f]+)\]\.\[([^\]]+)\]")


@dataclass
class ValidationReport:
    problems: list[str] = field(default_factory=list)
    checks: list[str] = field(default_factory=list)
    compared: int = 0

    @property
    def ok(self) -> bool:
        return not self.problems


def _mean(values: pd.Series) -> float:
    return float(values.mean()) if len(values) else float("nan")


def reference_metrics(part: pd.DataFrame) -> dict[str, float]:
    """The Python reference for every calculated field, on one group of workers."""
    men, women = part[part["gender"] == "M"], part[part["gender"] == "F"]

    def median(frame, col):
        return float(frame[col].median()) if len(frame) else float("nan")

    return {
        "Mean Hourly Male": _mean(men["hourly_total"]),
        "Mean Hourly Female": _mean(women["hourly_total"]),
        "Mean Gap %": mean_gap(part, "hourly_total"),
        "Median Hourly Male": median(men, "hourly_total"),
        "Median Hourly Female": median(women, "hourly_total"),
        "Median Gap %": median_gap(part, "hourly_total"),
        "Mean Complementary Male": _mean(men["hourly_complementary"]),
        "Mean Complementary Female": _mean(women["hourly_complementary"]),
        "Complementary Gap %": mean_gap(part, "hourly_complementary"),
        "Receives Complementary %": _mean(part["receives_complementary"]),
        "Women Count": float(len(women)),
        "Men Count": float(len(men)),
    }


def _same(a, b, tolerance) -> bool:
    a_missing = a is None or (isinstance(a, float) and math.isnan(a))
    b_missing = b is None or (isinstance(b, float) and math.isnan(b))
    if a_missing or b_missing:
        return a_missing and b_missing
    return abs(a - b) <= tolerance


def _check_structure(
    root: ET.Element, data_dir: Path, report: ValidationReport, twb_dir: Path
) -> dict:
    """Datasources against CSV files; returns {table filename: set of columns} for later checks."""
    problems = report.problems
    columns_by_file: dict[str, list[str]] = {}
    datasources = {ds.get("name"): ds for ds in root.findall("./datasources/datasource")}
    expected_files = {t.filename for t in TABLES}
    declared_files = set()
    for ds in datasources.values():
        conn = ds.find(".//named-connection/connection[@class='textscan']")
        if conn is None:
            problems.append(f"datasource {ds.get('caption')!r} has no textscan connection")
            continue
        filename = conn.get("filename")
        declared_files.add(filename)
        directory = conn.get("directory") or ""
        if (twb_dir / directory).resolve() != data_dir.resolve():
            problems.append(
                f"{filename}: workbook directory {directory!r} does not point at {data_dir}"
            )
        declared = [c.get("name") for c in ds.findall("./connection/relation/columns/column")]
        columns_by_file[filename] = declared
        path = data_dir / filename
        if not path.exists():
            problems.append(f"{filename}: file not found in {data_dir}")
            continue
        header = list(pd.read_csv(path, nrows=0).columns)
        for name in declared:
            if name not in header:
                problems.append(
                    f"{filename}: column {name!r} declared in the workbook is missing from "
                    f"the CSV (CSV columns: {', '.join(header)})"
                )
        for name in header:
            if name not in declared:
                problems.append(f"{filename}: CSV column {name!r} is not declared in the workbook")
    for missing in sorted(expected_files - declared_files):
        problems.append(f"workbook has no datasource for {missing}")
    report.checks.append("datasource columns match the CSV headers")

    # calculated fields
    for ds in datasources.values():
        calcs = {
            c.get("name")[1:-1]: c.find("calculation").get("formula")
            for c in ds.findall("./column")
            if c.find("calculation") is not None
        }
        if not calcs:
            continue
        filename = ds.find(".//named-connection/connection").get("filename")
        known = set(columns_by_file.get(filename, [])) | set(calcs)
        for name, formula in calcs.items():
            try:
                refs = field_references(formula)
            except FormulaError as exc:
                problems.append(f"calculation [{name}]: {exc}")
                continue
            for ref in refs:
                if ref not in known:
                    problems.append(f"calculation [{name}] references unknown field [{ref}]")
        for expected in CALCS:
            if expected.name not in calcs:
                problems.append(f"calculated field {expected.name!r} is missing")
            elif calcs[expected.name] != expected.formula:
                problems.append(f"calculated field {expected.name!r} differs from the registry")
        report.checks.append("calculated fields reference existing fields and match the registry")
    return datasources


def _check_worksheets(root: ET.Element, datasources: dict, report: ValidationReport) -> None:
    problems = report.problems
    sheets = {w.get("name"): w for w in root.findall("./worksheets/worksheet")}
    for name in WORKSHEETS:
        if name not in sheets:
            problems.append(f"worksheet {name!r} is missing")
    for name, sheet in sheets.items():
        instances = {}
        for dep in sheet.findall("./table/view/datasource-dependencies"):
            ds_name = dep.get("datasource")
            if ds_name not in datasources:
                problems.append(f"worksheet {name!r} uses unknown datasource {ds_name!r}")
                continue
            fields = {c.get("name") for c in dep.findall("./column")}
            ds_fields = {c.get("name") for c in datasources[ds_name].findall("./column")}
            for inst in dep.findall("./column-instance"):
                if inst.get("column") not in ds_fields:
                    problems.append(
                        f"worksheet {name!r}: field {inst.get('column')} does not exist in "
                        f"{datasources[ds_name].get('caption')!r}"
                    )
                if inst.get("column") not in fields:
                    problems.append(f"worksheet {name!r}: {inst.get('column')} not declared")
                instances[(ds_name, inst.get("name")[1:-1])] = inst
        for shelf in ("rows", "cols"):
            text = sheet.findtext(f"./table/{shelf}") or ""
            for ds_name, instance in _SHELF_REF.findall(text):
                if (ds_name, instance) not in instances:
                    problems.append(
                        f"worksheet {name!r}: {shelf} reference [{instance}] has no column instance"
                    )
    gaps = sheets.get("Category Gaps")
    if gaps is not None:
        lines = gaps.findall("./table/panes/pane/reference-line")
        if not any(abs(float(r.get("value", "nan")) - THRESHOLD_LINE) < 1e-12 for r in lines):
            problems.append("Category Gaps has no 5% reference line")
    report.checks.append("worksheets reference existing datasources, fields and column instances")
    zones = [
        z.get("name") for z in root.findall(f"./dashboards/dashboard[@name='{DASHBOARD}']//zone")
    ]
    for sheet in WORKSHEETS:
        if sheet not in zones:
            problems.append(f"dashboard {DASHBOARD!r} does not contain worksheet {sheet!r}")
    for zone in zones:
        if zone and zone not in sheets:
            problems.append(f"dashboard zone refers to unknown worksheet {zone!r}")
    report.checks.append("dashboard zones reference existing worksheets")


def _rows(frame: pd.DataFrame) -> list[dict]:
    clean = frame.astype(object).where(pd.notna(frame), None)
    return clean.to_dict("records")


def _check_evaluation(data_dir: Path, report: ValidationReport) -> None:
    path = data_dir / TABLE_BY_KEY["workers"].filename
    if not path.exists() or report.problems:
        return
    workers = pd.read_csv(path, dtype={"worker_id": str, "category": str, "gender": str})
    evaluator = Evaluator(
        {c.name: c.formula for c in CALCS}, {c.name for c in TABLE_BY_KEY["workers"].columns}
    )
    groups = [("ALL", workers)] + [
        (str(cat), part) for cat, part in workers.groupby("category", sort=True)
    ]
    cat_path = data_dir / TABLE_BY_KEY["category_gaps"].filename
    exported = pd.read_csv(cat_path).set_index("category") if cat_path.exists() else pd.DataFrame()
    for label, part in groups:
        rows = _rows(part)
        expected = reference_metrics(part)
        for calc in CALCS:
            try:
                got = evaluator.evaluate(calc.name, rows)
            except FormulaError as exc:
                report.problems.append(f"evaluating [{calc.name}] for {label}: {exc}")
                continue
            report.compared += 1
            if not _same(got, expected[calc.name], TOLERANCE):
                report.problems.append(
                    f"[{calc.name}] for {label}: workbook formula gives {got}, "
                    f"Python reference gives {expected[calc.name]}"
                )
        if label in exported.index:
            got = evaluator.evaluate("Mean Gap %", rows)
            if not _same(got, float(exported.loc[label, "mean_gap_total"]), 1e-6):
                report.problems.append(
                    f"[Mean Gap %] for {label} disagrees with category_gaps.csv mean_gap_total"
                )
    report.checks.append(
        f"evaluated {len(CALCS)} calculated fields for {len(groups)} groups against Python"
    )


def validate_twb(twb_path: str | Path, data_dir: str | Path | None = None) -> ValidationReport:
    twb_path = Path(twb_path)
    report = ValidationReport()
    try:
        root = ET.parse(twb_path).getroot()
    except (ET.ParseError, OSError) as exc:
        report.problems.append(f"cannot parse {twb_path}: {exc}")
        return report
    if root.tag != "workbook":
        report.problems.append(f"root element is <{root.tag}>, expected <workbook>")
        return report
    data = Path(data_dir) if data_dir else twb_path.parent / "data"
    datasources = _check_structure(root, data, report, twb_path.parent)
    _check_worksheets(root, datasources, report)
    _check_evaluation(data, report)
    return report


__all__ = ["ValidationReport", "validate_twb", "reference_metrics", "CALC_BY_NAME"]
