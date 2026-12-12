"""Write the CSVs behind the Tableau workbook, and the workbook itself."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from .config import PAY_BASIS
from .explain import CategoryReport, explain_all, pct
from .indicators import category_gaps, indicator_rows, quartile_table
from .pipeline import Analysis
from .twb import TABLE_BY_KEY, build_twb

TWB_FILE = "PayTransparency.twb"
DECIMALS = 6


def workers_hourly(table: pd.DataFrame) -> pd.DataFrame:
    cols = [c.name for c in TABLE_BY_KEY["workers"].columns]
    out = table.assign(pay_basis=PAY_BASIS)
    return out[cols].sort_values("worker_id", kind="stable").reset_index(drop=True)


def category_table(table: pd.DataFrame, reports: list[CategoryReport]) -> pd.DataFrame:
    gaps = category_gaps(table)
    flags = {r.category: r.flag for r in reports}
    gaps["flag"] = gaps["category"].map(flags)
    gaps["pay_basis"] = PAY_BASIS
    return gaps[[c.name for c in TABLE_BY_KEY["category_gaps"].columns]]


def decomposition_table(reports: list[CategoryReport]) -> pd.DataFrame:
    rows = []
    for report in reports:
        variants = [("all_criteria", report.with_all)]
        if report.without_proxies is not None:
            variants.append(("without_proxies", report.without_proxies))
        for variant, dec in variants:
            if not dec.ok:
                continue
            for component, value in (
                ("explained", dec.explained),
                ("unexplained", dec.unexplained),
            ):
                rows.append(
                    {
                        "category": report.category,
                        "variant": variant,
                        "component": component,
                        "log_gap": value,
                        "gap_pct": pct(value),
                        "pay_basis": PAY_BASIS,
                    }
                )
    cols = [c.name for c in TABLE_BY_KEY["decomposition"].columns]
    return pd.DataFrame(rows, columns=cols)


def export_tables(analysis: Analysis) -> dict[str, pd.DataFrame]:
    table = analysis.table
    reports = explain_all(table)
    return {
        "workers_hourly.csv": workers_hourly(table),
        "indicators.csv": indicator_rows(table),
        "category_gaps.csv": category_table(table, reports),
        "quartiles.csv": quartile_table(table),
        "decomposition.csv": decomposition_table(reports),
    }


def write_csv(frame: pd.DataFrame, path: Path) -> None:
    frame.round(DECIMALS).to_csv(path, index=False, lineterminator="\n")


def export_all(analysis: Analysis, out_dir: str | Path) -> list[Path]:
    """Write CSVs to `<out_dir>/data/` and the workbook to `<out_dir>/PayTransparency.twb`."""
    out = Path(out_dir)
    data = out / "data"
    data.mkdir(parents=True, exist_ok=True)
    written = []
    for name, frame in export_tables(analysis).items():
        write_csv(frame, data / name)
        written.append(data / name)
    basis = data / "pay_basis.json"
    basis.write_text(json.dumps(analysis.basis, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    written.append(basis)
    twb = out / TWB_FILE
    twb.write_bytes(build_twb("data"))
    written.append(twb)
    return written
