"""Gross hourly pay per worker from payroll lines."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from .config import ALL_COMPONENTS, BASIC_COMPONENTS, GENDERS, PAY_BASIS, REFERENCE_YEAR

HOURLY_COLUMNS = [
    "worker_id",
    "hourly_basic",
    "hourly_complementary",
    "hourly_total",
    "receives_complementary",
    "paid_hours",
    "months_paid",
]


@dataclass(frozen=True)
class HourlyResult:
    """Per-worker hourly pay plus the workers that could not be priced and why."""

    table: pd.DataFrame
    excluded: pd.DataFrame
    basis: dict


def pay_basis(year: int = REFERENCE_YEAR) -> dict:
    """The pay definition that every output repeats."""
    return {
        "reference_year": year,
        "definition": PAY_BASIS,
        "basic_components": list(BASIC_COMPONENTS),
        "complementary_components": [c for c in ALL_COMPONENTS if c not in BASIC_COMPONENTS],
        "rounding": "hourly values rounded to 6 decimals",
    }


def compute_hourly(
    workers: pd.DataFrame, pay_lines: pd.DataFrame, year: int = REFERENCE_YEAR
) -> HourlyResult:
    """Gross hourly pay for the reference year.

    Hourly basic = basic amounts / paid hours, hourly complementary = complementary amounts /
    paid hours, hourly total = their sum computed from the unrounded amounts. Paid hours add the
    hours on every line (regular hours on base lines, overtime hours on overtime lines).
    Partial-year workers are priced on the months they were paid. Workers with no lines or zero
    paid hours are excluded with a reason.
    """
    bad_gender = sorted(set(workers["gender"]) - set(GENDERS))
    if bad_gender:
        raise ValueError(f"unknown gender values: {bad_gender}")
    unknown_components = sorted(set(pay_lines["component"]) - set(ALL_COMPONENTS))
    if unknown_components:
        raise ValueError(f"unknown pay components: {unknown_components}")
    unknown_workers = sorted(set(pay_lines["worker_id"]) - set(workers["worker_id"]))
    if unknown_workers:
        raise ValueError(f"pay lines for unknown workers: {unknown_workers[:5]}")

    amounts = pay_lines["amount"]
    if amounts.isna().any() or (amounts < 0).any():
        raise ValueError("pay lines contain missing or negative amounts")

    lines = pay_lines[pay_lines["month"].astype(str).str.startswith(f"{year}-")].copy()
    lines["is_basic"] = lines["component"].isin(BASIC_COMPONENTS)
    lines["basic_amount"] = lines["amount"].where(lines["is_basic"], 0.0)
    lines["comp_amount"] = lines["amount"].where(~lines["is_basic"], 0.0)
    lines["paying_month"] = lines["month"].where(lines["paid_hours"] > 0)
    grouped = lines.groupby("worker_id", sort=True)
    agg = pd.DataFrame(
        {
            "basic": grouped["basic_amount"].sum(),
            "comp": grouped["comp_amount"].sum(),
            "paid_hours": grouped["paid_hours"].sum(),
            "months_paid": grouped["paying_month"].nunique(),
        }
    )

    ids = workers["worker_id"].sort_values()
    agg = agg.reindex(ids.to_numpy())
    no_lines = agg["paid_hours"].isna()
    zero_hours = ~no_lines & (agg["paid_hours"] <= 0)
    excluded = pd.DataFrame(
        {
            "worker_id": list(agg.index[no_lines]) + list(agg.index[zero_hours]),
            "reason": ["no pay lines in the reference year"] * int(no_lines.sum())
            + ["no paid hours in the reference year"] * int(zero_hours.sum()),
        }
    ).sort_values("worker_id", kind="stable")
    excluded = excluded.reset_index(drop=True)

    ok = agg[~no_lines & ~zero_hours]
    hours = ok["paid_hours"]
    table = pd.DataFrame(
        {
            "worker_id": ok.index,
            "hourly_basic": (ok["basic"] / hours).round(6).to_numpy(),
            "hourly_complementary": (ok["comp"] / hours).round(6).to_numpy(),
            "hourly_total": ((ok["basic"] + ok["comp"]) / hours).round(6).to_numpy(),
            "receives_complementary": (ok["comp"] > 0).astype(int).to_numpy(),
            "paid_hours": hours.to_numpy(),
            "months_paid": ok["months_paid"].astype(int).to_numpy(),
        }
    ).reset_index(drop=True)
    basis = pay_basis(year) | {"workers_priced": len(table), "workers_excluded": len(excluded)}
    return HourlyResult(table=table[HOURLY_COLUMNS], excluded=excluded, basis=basis)
