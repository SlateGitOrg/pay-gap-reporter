"""Seeded synthetic employer: 1,400 workers, 18 jobs, 6 categories, planted pay patterns.

Everything here is invented. Planted patterns (recorded in truth.json):

* C2 transport planners: men average 11 years of tenure, women 5; log pay depends only on the
  pay-scale step and zone, identically for both genders, so the raw gap is explained by tenure.
* C4 warehouse team leads: women are paid 7% less for identical criteria.
* C5: women are paid 3% less for identical criteria.
* C6 drivers: same basic pay, but men are assigned far more night shifts, so the complementary
  (shift premium) gap is large.
* C3: 95% of women (and 3% of men) hold a school-hours contract, a near-proxy for gender.
"""

from __future__ import annotations

import json
import math
from datetime import date, timedelta
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd
import yaml

from .categories import FACTORS, JobEvaluation, assign_categories, parse_evaluation
from .config import REFERENCE_YEAR
from .pipeline import JOBS_FILE, PAY_LINES_FILE, WORKERS_FILE, tenure_years

N_WORKERS = 1400
PART_TIME_SHARE = 0.22
PART_TIME_WOMEN_SHARE = 0.70
STEP_INCREMENT = 0.032  # log pay per pay-scale step
ZONE_EFFECT = 0.03  # log pay per location zone
NOISE_SD = 0.015
RATE_QUANTUM = 4  # hourly rates are multiples of 0.25
NIGHT_LEVELS = (0.0, 0.25, 0.5, 0.75)
JOB_SPLIT = (0.40, 0.35, 0.25)
ZONE_ALLOWANCE_CENTS = 30  # per paid hour, zone 2 only
NIGHT_PREMIUM = 0.25
OVERTIME_PREMIUM = 1.25

WEIGHTS = {"skills": 0.35, "effort": 0.25, "responsibility": 0.25, "working_conditions": 0.15}
CUT_POINTS = [36, 48, 60, 72, 84]

# (code, title, skills, effort, responsibility, working_conditions)
JOBS = [
    ("J01", "Cleaner", 1, 2, 1, 2),
    ("J02", "Parcel Sorter", 1, 2, 2, 2),
    ("J03", "Yard Hand", 1, 3, 1, 2),
    ("J04", "Transport Planner", 2, 2, 2, 2),
    ("J05", "Route Scheduler", 2, 2, 2, 3),
    ("J06", "Fleet Dispatcher", 2, 3, 2, 2),
    ("J07", "Customer Service Agent", 3, 2, 3, 2),
    ("J08", "Billing Clerk", 3, 3, 2, 2),
    ("J09", "Inventory Clerk", 3, 3, 3, 1),
    ("J10", "Warehouse Team Lead", 3, 4, 3, 3),
    ("J11", "Shift Supervisor", 4, 3, 3, 3),
    ("J12", "Dock Coordinator", 3, 3, 4, 3),
    ("J13", "Vehicle Technician", 4, 4, 4, 3),
    ("J14", "Safety Officer", 4, 3, 5, 3),
    ("J15", "Payroll Accountant", 5, 3, 4, 2),
    ("J16", "Long-haul Driver", 4, 5, 5, 5),
    ("J17", "Regional Driver", 4, 5, 5, 4),
    ("J18", "Urban Delivery Driver", 4, 5, 5, 3),
]

# per category: headcount, share of women, base rate (EUR/h), bonus (EUR cents per paid hour),
# night-shift level probabilities for women and men
CATEGORY_SPEC = {
    "C1": (280, 0.50, 14.0, 0, (0.6, 0.2, 0.2, 0.0), (0.6, 0.2, 0.2, 0.0)),
    "C2": (150, 0.30, 22.0, 40, (0.85, 0.15, 0.0, 0.0), (0.85, 0.15, 0.0, 0.0)),
    "C3": (300, 0.65, 17.0, 0, (0.9, 0.1, 0.0, 0.0), (0.9, 0.1, 0.0, 0.0)),
    "C4": (220, 0.40, 21.0, 50, (0.5, 0.3, 0.2, 0.0), (0.5, 0.3, 0.2, 0.0)),
    "C5": (150, 0.35, 25.0, 60, (0.8, 0.2, 0.0, 0.0), (0.8, 0.2, 0.0, 0.0)),
    "C6": (300, 0.18, 19.0, 40, (0.7, 0.2, 0.1, 0.0), (0.3, 0.35, 0.25, 0.1)),
}
GENDER_EFFECT = {"C4": 0.93, "C5": 0.97}  # multiplicative pay factor for women
SCHOOL_HOURS = {"women": 0.95, "men": 0.03}
SCHOOL_HOURS_EFFECT = -0.03  # log pay, whoever holds the contract


def jobs_spec() -> dict:
    return {
        "version": 1,
        "weights": dict(WEIGHTS),
        "category_cut_points": list(CUT_POINTS),
        "jobs": [
            {
                "code": code,
                "title": title,
                "scores": dict(zip(FACTORS, scores, strict=True)),
            }
            for code, title, *scores in JOBS
        ],
    }


def evaluation() -> JobEvaluation:
    return parse_evaluation(jobs_spec())


def _apportion(total: int, weights: tuple[float, ...]) -> list[int]:
    """Split `total` by `weights` with the largest-remainder method (stable on ties)."""
    raw = [total * w for w in weights]
    counts = [int(x) for x in raw]
    order = sorted(range(len(raw)), key=lambda i: (-(raw[i] - counts[i]), i))
    for i in order[: total - sum(counts)]:
        counts[i] += 1
    return counts


def _stratified_normal(rng, n: int, mean: float, sd: float) -> np.ndarray:
    dist = NormalDist(mean, sd)
    values = np.array([dist.inv_cdf((i + 0.5) / n) for i in range(n)])
    return rng.permutation(np.clip(values, 0.1, 35.0))


def _stratified_lognormal(rng, n: int, mean: float, cv: float) -> np.ndarray:
    """Lognormal quantiles with the given mean and coefficient of variation, shuffled."""
    sigma = math.sqrt(math.log(1.0 + cv * cv))
    mu = math.log(mean) - sigma * sigma / 2.0
    dist = NormalDist(0.0, 1.0)
    values = np.array([math.exp(mu + sigma * dist.inv_cdf((i + 0.5) / n)) for i in range(n)])
    return rng.permutation(np.clip(values, 0.1, 38.0))


def _stratified_choice(rng, n: int, values, probs) -> np.ndarray:
    """`n` draws whose value counts follow `probs` exactly (largest remainder), shuffled."""
    counts = _apportion(n, tuple(probs))
    return rng.permutation(np.repeat(np.asarray(values), counts))


def _tenure(rng, category: str, gender: str, n: int) -> np.ndarray:
    if category == "C2":
        if gender == "M":
            return _stratified_lognormal(rng, n, 11.0, 0.65)
        return _stratified_lognormal(rng, n, 5.0, 1.1)
    return _stratified_normal(rng, n, 8.0, 5.0)


def _build_workers(rng, year: int) -> list[dict]:
    jobs_by_category: dict[str, list[str]] = {}
    for _, row in evaluation().table().sort_values("job_code").iterrows():
        jobs_by_category.setdefault(row["category"], []).append(row["job_code"])
    end = date(year, 12, 31)
    records: list[dict] = []
    for category, (n, share_f, base, _bonus, night_f, night_m) in CATEGORY_SPEC.items():
        n_f = round(n * share_f)
        for gender, count, night_probs in (("F", n_f, night_f), ("M", n - n_f, night_m)):
            tenures = _tenure(rng, category, gender, count)
            job_counts = _apportion(count, JOB_SPLIT)
            job_codes = [
                code
                for code, k in zip(jobs_by_category[category], job_counts, strict=True)
                for _ in range(k)
            ]
            night = _stratified_choice(rng, count, NIGHT_LEVELS, night_probs)
            zones = _stratified_choice(rng, count, [0, 1, 2], (0.5, 0.3, 0.2))
            noise = rng.normal(0.0, NOISE_SD, size=count)
            overtime = _stratified_choice(rng, count, [False, True], (0.65, 0.35))
            school = np.zeros(count, dtype=int)
            if category == "C3":
                share = SCHOOL_HOURS["women" if gender == "F" else "men"]
                school[: round(count * share)] = 1
                school = rng.permutation(school)
            for i in range(count):
                days = int(round(float(tenures[i]) * 365.25))
                tenure = days / 365.25
                step = min(12, 1 + int(np.floor(0.5 * tenure)))
                job_factor = (
                    1.0
                    + 0.01 * (job_codes[i] != job_codes[0])
                    - 0.01 * (job_codes[i] == job_codes[-1])
                )
                log_rate = (
                    np.log(base * job_factor)
                    + STEP_INCREMENT * (step - 1)
                    + ZONE_EFFECT * int(zones[i])
                    + float(noise[i])
                    + SCHOOL_HOURS_EFFECT * int(school[i])
                )
                if gender == "F":
                    log_rate += np.log(GENDER_EFFECT.get(category, 1.0))
                rate_cents = int(round(np.exp(log_rate) * RATE_QUANTUM)) * 100 // RATE_QUANTUM
                records.append(
                    {
                        "category": category,
                        "gender": gender,
                        "job_code": job_codes[i],
                        "contract_hours": 40,
                        "start_date": (end - timedelta(days=days)).isoformat(),
                        "pay_scale_step": step,
                        "night_shift_share": float(night[i]),
                        "location_zone": int(zones[i]),
                        "school_hours_contract": int(school[i]),
                        "rate_cents": rate_cents,
                        "overtime": bool(overtime[i]),
                        "mode": "paid",
                    }
                )
    return records


def _assign_part_time(rng, records: list[dict]) -> None:
    total = round(PART_TIME_SHARE * len(records))
    women_pt = round(PART_TIME_WOMEN_SHARE * total)
    for gender, count in (("F", women_pt), ("M", total - women_pt)):
        idx = [i for i, r in enumerate(records) if r["gender"] == gender]
        chosen = rng.choice(idx, size=count, replace=False)
        hours = rng.choice([20, 24, 30], size=count, p=[0.3, 0.3, 0.4])
        for i, h in zip(chosen, hours, strict=True):
            records[int(i)]["contract_hours"] = int(h)


def _assign_special(rng, records: list[dict]) -> None:
    """A few C1 workers with unpaid leave all year or no payroll lines at all."""
    for gender, leave, none in (("F", 3, 1), ("M", 3, 1)):
        idx = [i for i, r in enumerate(records) if r["gender"] == gender and r["category"] == "C1"]
        chosen = [int(i) for i in rng.choice(idx, size=leave + none, replace=False)]
        for i in chosen[:leave]:
            records[i]["mode"] = "unpaid"
        for i in chosen[leave:]:
            records[i]["mode"] = "none"


def _pay_lines(rng, workers: pd.DataFrame, year: int) -> pd.DataFrame:
    rows = []
    for w in workers.itertuples(index=False):
        if w.mode == "none":
            continue
        start = date.fromisoformat(w.start_date)
        first_month = start.month if start.year == year else 1
        hours = round(w.contract_hours * 52 / 12)
        bonus_cents = CATEGORY_SPEC[w.category][3]
        rate = w.rate_cents
        paid_months = list(range(first_month, 13))
        for month in paid_months:
            label = f"{year}-{month:02d}"
            if w.mode == "unpaid":
                rows.append((w.worker_id, label, "base", 0, 0))
                continue
            rows.append((w.worker_id, label, "base", rate * hours, hours))
            if w.overtime:
                ot = int(rng.integers(2, 13))
                rows.append(
                    (w.worker_id, label, "overtime", round(rate * OVERTIME_PREMIUM) * ot, ot)
                )
            night_hours = round(w.night_shift_share * hours)
            if night_hours:
                rows.append(
                    (
                        w.worker_id,
                        label,
                        "shift_premium",
                        round(rate * NIGHT_PREMIUM) * night_hours,
                        0,
                    )
                )
            if w.location_zone == 2:
                rows.append((w.worker_id, label, "allowance", ZONE_ALLOWANCE_CENTS * hours, 0))
        if w.mode == "paid" and bonus_cents:
            rows.append(
                (w.worker_id, f"{year}-12", "bonus", bonus_cents * hours * len(paid_months), 0)
            )
    lines = pd.DataFrame(
        rows, columns=["worker_id", "month", "component", "amount_cents", "paid_hours"]
    )
    lines["amount"] = lines["amount_cents"] / 100.0
    order = {"base": 0, "overtime": 1, "shift_premium": 2, "allowance": 3, "bonus": 4}
    lines["_c"] = lines["component"].map(order)
    lines = lines.sort_values(["worker_id", "month", "_c"], kind="stable")
    return lines[["worker_id", "month", "component", "amount", "paid_hours"]].reset_index(drop=True)


def generate(seed: int = 2026, year: int = REFERENCE_YEAR) -> dict:
    """Build the synthetic employer. Returns workers, pay_lines, jobs spec and truth."""
    rng = np.random.default_rng(seed)
    records = _build_workers(rng, year)
    _assign_part_time(rng, records)
    _assign_special(rng, records)
    order = rng.permutation(len(records))
    frame = pd.DataFrame([records[int(i)] for i in order])
    frame.insert(0, "worker_id", [f"W{i + 1:04d}" for i in range(len(frame))])
    frame["fte"] = (frame["contract_hours"] / 40).round(3)
    lines = _pay_lines(rng, frame, year)
    workers = frame[
        [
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
    ].copy()
    truth = _truth(frame, seed, year)
    return {"workers": workers, "pay_lines": lines, "jobs": jobs_spec(), "truth": truth}


def _truth(frame: pd.DataFrame, seed: int, year: int) -> dict:
    frame = frame.copy()
    frame["tenure"] = tenure_years(frame["start_date"], year)
    c2 = frame[frame["category"] == "C2"]
    c3 = frame[frame["category"] == "C3"]
    c6 = frame[frame["category"] == "C6"]
    return {
        "seed": seed,
        "reference_year": year,
        "workers": len(frame),
        "part_time_share": round(float((frame["contract_hours"] < 40).mean()), 4),
        "part_time_women_share": round(
            float((frame.loc[frame["contract_hours"] < 40, "gender"] == "F").mean()), 4
        ),
        "headcount": {
            cat: {
                "F": int(((frame["category"] == cat) & (frame["gender"] == "F")).sum()),
                "M": int(((frame["category"] == cat) & (frame["gender"] == "M")).sum()),
            }
            for cat in CATEGORY_SPEC
        },
        "planted": {
            "C2": {
                "description": "raw gap caused only by tenure; same pay function for both genders",
                "tenure_mean_men": round(float(c2.loc[c2["gender"] == "M", "tenure"].mean()), 2),
                "tenure_mean_women": round(float(c2.loc[c2["gender"] == "F", "tenure"].mean()), 2),
            },
            "C4": {
                "description": "women paid 7% less for identical criteria",
                "women_pay_factor": GENDER_EFFECT["C4"],
            },
            "C5": {
                "description": "women paid 3% less for identical criteria",
                "women_pay_factor": GENDER_EFFECT["C5"],
            },
            "C6": {
                "description": "equal basic pay, men assigned more night shifts",
                "night_share_mean_men": round(
                    float(c6.loc[c6["gender"] == "M", "night_shift_share"].mean()), 4
                ),
                "night_share_mean_women": round(
                    float(c6.loc[c6["gender"] == "F", "night_shift_share"].mean()), 4
                ),
            },
            "school_hours_contract": {
                "description": "held almost only by women in C3",
                "women_share_c3": round(
                    float(c3.loc[c3["gender"] == "F", "school_hours_contract"].mean()), 4
                ),
                "men_share_c3": round(
                    float(c3.loc[c3["gender"] == "M", "school_hours_contract"].mean()), 4
                ),
            },
        },
        "jobs": {
            row["job_code"]: row["category"]
            for _, row in evaluation().table().sort_values("job_code").iterrows()
        },
        "unpaid_leave_workers": sorted(frame.loc[frame["mode"] == "unpaid", "worker_id"]),
        "no_payroll_workers": sorted(frame.loc[frame["mode"] == "none", "worker_id"]),
    }


def write_dataset(out_dir: str | Path, seed: int = 2026, year: int = REFERENCE_YEAR) -> dict:
    """Write workers.csv, pay_lines.csv, jobs.yaml and truth.json into `out_dir`."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    data = generate(seed, year)
    data["workers"].to_csv(out / WORKERS_FILE, index=False, lineterminator="\n")
    data["pay_lines"].to_csv(
        out / PAY_LINES_FILE, index=False, lineterminator="\n", float_format="%.2f"
    )
    (out / JOBS_FILE).write_text(
        yaml.safe_dump(data["jobs"], sort_keys=False, allow_unicode=False), encoding="utf-8"
    )
    (out / "truth.json").write_text(
        json.dumps(data["truth"], indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return data


def categorised(workers: pd.DataFrame) -> pd.DataFrame:
    return assign_categories(workers, evaluation())
