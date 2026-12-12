"""Twofold Oaxaca-Blinder decomposition of a category's pay gap.

Analysis aid, not legal advice: it shows how much of a category's gap the declared
gender-neutral criteria account for and how much they do not.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .config import DEFAULT_CRITERIA, GAP_THRESHOLD, MIN_PER_GENDER, PROXY_CORRELATION
from .indicators import mean_gap

FLAG_OK = "ok"
FLAG_EXPLAINED = "explained"
FLAG_REVIEW = "review"
FLAG_JOINT = "joint-assessment"
FLAG_INSUFFICIENT = "insufficient-data"


def pct(log_gap: float) -> float:
    """Convert a log gap to a percentage gap: 1 - exp(-u)."""
    return float(1.0 - np.exp(-log_gap))


@dataclass(frozen=True)
class Decomposition:
    """Result of one decomposition (one criteria set)."""

    criteria: tuple[str, ...]
    dropped_constant: tuple[str, ...]
    status: str  # "ok" or "insufficient"
    reason: str = ""
    n_female: int = 0
    n_male: int = 0
    raw_log_gap: float = float("nan")
    explained: float = float("nan")
    unexplained: float = float("nan")
    unexplained_men: float = float("nan")  # men's coefficient advantage
    unexplained_women: float = float("nan")  # women's coefficient disadvantage
    contributions: dict[str, float] = field(default_factory=dict)
    coefficients: dict[str, dict[str, float]] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.status == "ok"

    @property
    def raw_pct(self) -> float:
        return pct(self.raw_log_gap)

    @property
    def explained_pct(self) -> float:
        return pct(self.explained)

    @property
    def unexplained_pct(self) -> float:
        return pct(self.unexplained)


@dataclass(frozen=True)
class ProxyFlag:
    criterion: str
    correlation: float


@dataclass(frozen=True)
class CategoryReport:
    category: str
    n_female: int
    n_male: int
    raw_mean_gap: float
    with_all: Decomposition
    without_proxies: Decomposition | None
    proxies: tuple[ProxyFlag, ...]
    flag: str


def _design(df: pd.DataFrame, columns: list[str]) -> np.ndarray:
    x = df[columns].to_numpy(dtype=float) if columns else np.empty((len(df), 0))
    return np.column_stack([np.ones(len(df)), x])


def _insufficient(criteria, dropped, reason, n_f, n_m) -> Decomposition:
    return Decomposition(
        criteria=tuple(criteria),
        dropped_constant=tuple(dropped),
        status="insufficient",
        reason=reason,
        n_female=n_f,
        n_male=n_m,
    )


def decompose(df: pd.DataFrame, criteria=DEFAULT_CRITERIA) -> Decomposition:
    """Decompose the mean log gap of `hourly_total` between men and women in `df`.

    Separate OLS per gender, plus a pooled OLS with a gender indicator whose slope coefficients
    are the reference coefficients. The per-criterion contributions are only as stable as the
    criteria are independent: near-collinear criteria (such as tenure and a pay-scale step that
    rises with tenure) split their joint effect arbitrarily, while their sum stays well defined.
    The proxy check compares each criterion with gender only, not with the other criteria.
    explained = (mean X_m - mean X_f) . beta_ref and
    unexplained = raw log gap - explained, so the two sum to the raw gap exactly.
    """
    criteria = list(criteria)
    missing = [c for c in criteria if c not in df.columns]
    if missing:
        raise ValueError(f"unknown criteria columns: {missing}")
    men = df[df["gender"] == "M"]
    women = df[df["gender"] == "F"]
    n_m, n_f = len(men), len(women)
    dropped = [c for c in criteria if df[c].nunique() <= 1]
    used = [c for c in criteria if c not in dropped]
    if n_m < MIN_PER_GENDER or n_f < MIN_PER_GENDER:
        return _insufficient(
            used,
            dropped,
            f"fewer than {MIN_PER_GENDER} workers of one gender ({n_f} women, {n_m} men)",
            n_f,
            n_m,
        )
    x_m, x_f = _design(men, used), _design(women, used)
    pooled = np.column_stack([_design(df, used), (df["gender"] == "F").to_numpy(dtype=float)])
    for label, matrix in (("men", x_m), ("women", x_f), ("pooled", pooled)):
        if np.linalg.matrix_rank(matrix) < matrix.shape[1]:
            return _insufficient(used, dropped, f"rank-deficient design ({label})", n_f, n_m)
    y_m = np.log(men["hourly_total"].to_numpy(dtype=float))
    y_f = np.log(women["hourly_total"].to_numpy(dtype=float))
    y_all = np.log(df["hourly_total"].to_numpy(dtype=float))
    beta_m = np.linalg.lstsq(x_m, y_m, rcond=None)[0]
    beta_f = np.linalg.lstsq(x_f, y_f, rcond=None)[0]
    beta_pooled = np.linalg.lstsq(pooled, y_all, rcond=None)[0]
    beta_ref = beta_pooled[:-1]  # drop the gender indicator
    mean_m, mean_f = x_m.mean(axis=0), x_f.mean(axis=0)
    raw = float(y_m.mean() - y_f.mean())
    delta = mean_m - mean_f
    explained = float(delta @ beta_ref)
    unexplained = raw - explained
    names = ["intercept", *used]
    return Decomposition(
        criteria=tuple(used),
        dropped_constant=tuple(dropped),
        status="ok",
        n_female=n_f,
        n_male=n_m,
        raw_log_gap=raw,
        explained=explained,
        unexplained=unexplained,
        unexplained_men=float(mean_m @ (beta_m - beta_ref)),
        unexplained_women=float(mean_f @ (beta_ref - beta_f)),
        contributions={n: float(d * b) for n, d, b in zip(names, delta, beta_ref, strict=True)},
        coefficients={
            "men": dict(zip(names, map(float, beta_m), strict=True)),
            "women": dict(zip(names, map(float, beta_f), strict=True)),
            "reference": dict(zip(names, map(float, beta_ref), strict=True)),
        },
    )


def proxy_flags(df: pd.DataFrame, criteria=DEFAULT_CRITERIA) -> tuple[ProxyFlag, ...]:
    """Criteria whose correlation with gender reaches the proxy threshold."""
    female = (df["gender"] == "F").to_numpy(dtype=float)
    flags = []
    for criterion in criteria:
        values = df[criterion].to_numpy(dtype=float)
        if values.std() == 0 or female.std() == 0:
            continue
        r = float(np.corrcoef(female, values)[0, 1])
        if abs(r) >= PROXY_CORRELATION:
            flags.append(ProxyFlag(criterion, r))
    return tuple(flags)


def decide(raw_mean_gap: float, with_all: Decomposition, without: Decomposition | None) -> str:
    """The documented decision rule (an analysis aid, not legal advice).

    The 5% threshold is applied to point estimates: no standard error or confidence interval is
    computed, so a category whose gap sits near 5% can change flag on sampling noise alone.
    """
    if not with_all.ok:
        return FLAG_INSUFFICIENT
    if not raw_mean_gap >= GAP_THRESHOLD:
        return FLAG_OK
    if with_all.unexplained_pct >= GAP_THRESHOLD:
        return FLAG_JOINT
    if without is not None and without.ok and without.unexplained_pct >= GAP_THRESHOLD:
        return FLAG_REVIEW
    return FLAG_EXPLAINED


def explain_category(df: pd.DataFrame, category: str, criteria=DEFAULT_CRITERIA) -> CategoryReport:
    part = df[df["category"] == category]
    if part.empty:
        raise ValueError(f"no workers in category {category}")
    return explain_frame(part, category, criteria)


def explain_frame(part: pd.DataFrame, category: str, criteria=DEFAULT_CRITERIA) -> CategoryReport:
    criteria = list(criteria)
    with_all = decompose(part, criteria)
    proxies = proxy_flags(part, criteria) if with_all.ok else ()
    without = None
    if proxies:
        keep = [c for c in criteria if c not in {p.criterion for p in proxies}]
        without = decompose(part, keep)
    raw = mean_gap(part, "hourly_total")
    return CategoryReport(
        category=category,
        n_female=int((part["gender"] == "F").sum()),
        n_male=int((part["gender"] == "M").sum()),
        raw_mean_gap=raw,
        with_all=with_all,
        without_proxies=without,
        proxies=proxies,
        flag=decide(raw, with_all, without),
    )


def explain_all(df: pd.DataFrame, criteria=DEFAULT_CRITERIA) -> list[CategoryReport]:
    return [explain_frame(part, str(cat), criteria) for cat, part in df.groupby("category")]
