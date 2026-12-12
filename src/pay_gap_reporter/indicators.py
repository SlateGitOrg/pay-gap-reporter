"""Article 9(1) pay transparency indicators (a) to (g)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .config import PAY_BASIS


def gap(male: float, female: float) -> float:
    """(male - female) / male, NaN when the male figure is zero or missing."""
    if male is None or female is None or np.isnan(male) or np.isnan(female) or male == 0:
        return float("nan")
    return float((male - female) / male)


def _split(df: pd.DataFrame, column: str) -> tuple[np.ndarray, np.ndarray]:
    men = df.loc[df["gender"] == "M", column].to_numpy(dtype=float)
    women = df.loc[df["gender"] == "F", column].to_numpy(dtype=float)
    return men, women


def _mean(values: np.ndarray) -> float:
    return float(values.mean()) if len(values) else float("nan")


def _median(values: np.ndarray) -> float:
    return float(np.median(values)) if len(values) else float("nan")


def mean_gap(df: pd.DataFrame, column: str = "hourly_total") -> float:
    men, women = _split(df, column)
    return gap(_mean(men), _mean(women))


def median_gap(df: pd.DataFrame, column: str = "hourly_total") -> float:
    men, women = _split(df, column)
    return gap(_median(men), _median(women))


@dataclass(frozen=True)
class QuartileBand:
    """One quartile pay band (Q1 is the lowest paid)."""

    band: str
    size: float
    women: float
    men: float

    @property
    def female_share(self) -> float:
        return self.women / self.size if self.size else float("nan")

    @property
    def male_share(self) -> float:
        return self.men / self.size if self.size else float("nan")


def quartile_bands(values, is_female) -> list[QuartileBand]:
    """Split workers into four equal bands by pay; ties are shared fractionally.

    Workers are ordered by pay. Each distinct pay value occupies a run of positions; its share of
    a band is the overlap of that run with the band, split between women and men in proportion to
    the run's gender mix. Only the multiset of (pay, gender) pairs matters, so row order cannot
    change the result.
    """
    values = np.asarray(values, dtype=float)
    female = np.asarray(is_female, dtype=bool)
    n = len(values)
    labels = ["Q1", "Q2", "Q3", "Q4"]
    if n == 0:
        return [QuartileBand(label, 0.0, 0.0, 0.0) for label in labels]
    distinct, inverse = np.unique(values, return_inverse=True)
    size = np.bincount(inverse, minlength=len(distinct)).astype(float)
    n_female = np.bincount(inverse, weights=female.astype(float), minlength=len(distinct))
    ends = np.cumsum(size)
    starts = ends - size
    band_size = n / 4
    bands = []
    for k, label in enumerate(labels):
        low, high = k * band_size, (k + 1) * band_size
        overlap = np.clip(np.minimum(ends, high) - np.maximum(starts, low), 0.0, None)
        women = float(np.sum(overlap * n_female / size))
        bands.append(QuartileBand(label, band_size, women, band_size - women))
    return bands


def category_gaps(df: pd.DataFrame) -> pd.DataFrame:
    """Indicator (g): gap by category of workers, split into basic and complementary pay."""
    rows = []
    for category, part in df.groupby("category", sort=True):
        rows.append(
            {
                "category": category,
                "n_female": int((part["gender"] == "F").sum()),
                "n_male": int((part["gender"] == "M").sum()),
                "mean_gap_basic": mean_gap(part, "hourly_basic"),
                "mean_gap_complementary": mean_gap(part, "hourly_complementary"),
                "mean_gap_total": mean_gap(part, "hourly_total"),
                "median_gap_total": median_gap(part, "hourly_total"),
            }
        )
    return pd.DataFrame(rows)


def share_receiving(df: pd.DataFrame) -> tuple[float, float]:
    """Indicator (e): share of women and of men receiving complementary components."""
    men, women = _split(df, "receives_complementary")
    return _mean(women), _mean(men)


def indicator_rows(df: pd.DataFrame) -> pd.DataFrame:
    """Indicators (a) to (e) as rows; (f) and (g) have their own tables."""
    men_c, women_c = _split(df, "hourly_complementary")
    men_t, women_t = _split(df, "hourly_total")
    share_f, share_m = share_receiving(df)
    rows = [
        ("a", "Art. 9(1)(a)", "Mean gap, gross hourly pay", _mean(women_t), _mean(men_t)),
        (
            "b",
            "Art. 9(1)(b)",
            "Mean gap, complementary components",
            _mean(women_c),
            _mean(men_c),
        ),
        ("c", "Art. 9(1)(c)", "Median gap, gross hourly pay", _median(women_t), _median(men_t)),
        (
            "d",
            "Art. 9(1)(d)",
            "Median gap, complementary components",
            _median(women_c),
            _median(men_c),
        ),
    ]
    out = [
        {
            "indicator": ind,
            "article_ref": ref,
            "description": text,
            "female": f,
            "male": m,
            "gap": gap(m, f),
            "pay_basis": PAY_BASIS,
        }
        for ind, ref, text, f, m in rows
    ]
    out.append(
        {
            "indicator": "e",
            "article_ref": "Art. 9(1)(e)",
            "description": "Share receiving complementary components",
            "female": share_f,
            "male": share_m,
            "gap": float("nan"),
            "pay_basis": PAY_BASIS,
        }
    )
    return pd.DataFrame(out)


def quartile_table(df: pd.DataFrame) -> pd.DataFrame:
    """Indicator (f) as one row per band."""
    bands = quartile_bands(df["hourly_total"].to_numpy(), (df["gender"] == "F").to_numpy())
    return pd.DataFrame(
        {
            "quartile": [b.band for b in bands],
            "band_size": [b.size for b in bands],
            "women": [b.women for b in bands],
            "men": [b.men for b in bands],
            "female_share": [b.female_share for b in bands],
            "male_share": [b.male_share for b in bands],
            "pay_basis": PAY_BASIS,
        }
    )
