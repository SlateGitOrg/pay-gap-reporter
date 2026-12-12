"""Load the input files and build the per-worker analysis table."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pandas as pd

from .categories import JobEvaluation, assign_categories, load_jobs
from .config import REFERENCE_YEAR
from .hourly import compute_hourly

WORKERS_FILE = "workers.csv"
PAY_LINES_FILE = "pay_lines.csv"
JOBS_FILE = "jobs.yaml"

ANALYSIS_COLUMNS = [
    "worker_id",
    "category",
    "job_code",
    "gender",
    "hourly_basic",
    "hourly_complementary",
    "hourly_total",
    "receives_complementary",
    "paid_hours",
    "months_paid",
    "contract_hours",
    "fte",
    "tenure_years",
    "pay_scale_step",
    "night_shift_share",
    "location_zone",
    "school_hours_contract",
]


# Columns read from workers.csv itself; the rest of ANALYSIS_COLUMNS is derived.
WORKER_COLUMNS = [
    "worker_id",
    "gender",
    "job_code",
    "contract_hours",
    "fte",
    "start_date",
    "pay_scale_step",
    "night_shift_share",
    "location_zone",
    "school_hours_contract",
]


@dataclass(frozen=True)
class Analysis:
    table: pd.DataFrame
    excluded: pd.DataFrame
    basis: dict
    evaluation: JobEvaluation


def tenure_years(start_dates: pd.Series, year: int) -> pd.Series:
    """Years of service at 31 December of the reference year (365.25-day years)."""
    end = pd.Timestamp(date(year, 12, 31))
    days = (end - pd.to_datetime(start_dates)).dt.days
    return (days / 365.25).round(4)


def build_analysis(
    data_dir: str | Path, year: int = REFERENCE_YEAR, cut_points: list[float] | None = None
) -> Analysis:
    data_dir = Path(data_dir)
    for name in (WORKERS_FILE, PAY_LINES_FILE, JOBS_FILE):
        if not (data_dir / name).exists():
            raise FileNotFoundError(f"{data_dir / name} not found; run `pay-gap-reporter generate`")
    workers = pd.read_csv(data_dir / WORKERS_FILE, dtype={"worker_id": str, "job_code": str})
    pay_lines = pd.read_csv(data_dir / PAY_LINES_FILE, dtype={"worker_id": str})
    evaluation = load_jobs(data_dir / JOBS_FILE, cut_points)
    return analyse(workers, pay_lines, evaluation, year)


def analyse(
    workers: pd.DataFrame, pay_lines: pd.DataFrame, evaluation: JobEvaluation, year: int
) -> Analysis:
    missing = [c for c in WORKER_COLUMNS if c not in workers.columns]
    if missing:
        raise ValueError(f"workers.csv is missing required columns: {', '.join(missing)}")
    hourly = compute_hourly(workers, pay_lines, year)
    workers = assign_categories(workers, evaluation)
    workers["tenure_years"] = tenure_years(workers["start_date"], year)
    table = hourly.table.merge(workers, on="worker_id", how="left", validate="one_to_one")
    table = table.sort_values("worker_id", kind="stable").reset_index(drop=True)
    return Analysis(
        table=table[ANALYSIS_COLUMNS],
        excluded=hourly.excluded,
        basis=hourly.basis,
        evaluation=evaluation,
    )
