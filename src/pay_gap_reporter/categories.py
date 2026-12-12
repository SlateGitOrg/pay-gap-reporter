"""Job evaluation: score jobs on four factors and band them into categories of equal value."""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
import yaml

FACTORS = ("skills", "effort", "responsibility", "working_conditions")


@dataclass(frozen=True)
class JobEvaluation:
    weights: dict[str, float]
    cut_points: tuple[float, ...]
    jobs: tuple[dict, ...]

    @property
    def category_labels(self) -> list[str]:
        return [f"C{i}" for i in range(1, len(self.cut_points) + 2)]

    def points(self, scores: dict[str, int]) -> float:
        """Weighted score rescaled to 20..100 (all factors at 1 -> 20, all at 5 -> 100)."""
        total_weight = sum(self.weights.values())
        weighted = sum(self.weights[f] * scores[f] for f in FACTORS)
        return round(100.0 * weighted / (5.0 * total_weight), 6)

    def category_of(self, points: float) -> str:
        return self.category_labels[bisect_right(self.cut_points, points)]

    def table(self) -> pd.DataFrame:
        rows = []
        for job in self.jobs:
            pts = self.points(job["scores"])
            rows.append(
                {
                    "job_code": job["code"],
                    "title": job["title"],
                    **{f: job["scores"][f] for f in FACTORS},
                    "points": pts,
                    "category": self.category_of(pts),
                }
            )
        return pd.DataFrame(rows).sort_values(["points", "job_code"], kind="stable")


def parse_evaluation(spec: dict, cut_points: list[float] | None = None) -> JobEvaluation:
    weights = {f: float(spec["weights"][f]) for f in FACTORS}
    if any(w <= 0 for w in weights.values()):
        raise ValueError("factor weights must be positive")
    cuts = tuple(float(c) for c in (cut_points or spec["category_cut_points"]))
    if list(cuts) != sorted(set(cuts)):
        raise ValueError("category cut points must be strictly increasing")
    jobs = []
    codes = set()
    for job in spec["jobs"]:
        for factor in FACTORS:
            score = job["scores"].get(factor)
            if not isinstance(score, int) or not 1 <= score <= 5:
                raise ValueError(f"job {job['code']}: {factor} must be an integer from 1 to 5")
        if job["code"] in codes:
            raise ValueError(f"duplicate job code {job['code']}")
        codes.add(job["code"])
        jobs.append({"code": job["code"], "title": job["title"], "scores": dict(job["scores"])})
    return JobEvaluation(weights=weights, cut_points=cuts, jobs=tuple(jobs))


def load_jobs(path: str | Path, cut_points: list[float] | None = None) -> JobEvaluation:
    with open(path, encoding="utf-8") as handle:
        return parse_evaluation(yaml.safe_load(handle), cut_points)


def assign_categories(workers: pd.DataFrame, evaluation: JobEvaluation) -> pd.DataFrame:
    """Add a `category` column from each worker's job code."""
    table = evaluation.table().set_index("job_code")["category"]
    unknown = sorted(set(workers["job_code"]) - set(table.index))
    if unknown:
        raise ValueError(f"workers with unknown job codes: {unknown}")
    out = workers.copy()
    out["category"] = out["job_code"].map(table)
    return out
