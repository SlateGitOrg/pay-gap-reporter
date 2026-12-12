import math

import numpy as np
import pandas as pd
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from pay_gap_reporter.indicators import (
    category_gaps,
    gap,
    indicator_rows,
    mean_gap,
    median_gap,
    quartile_bands,
    quartile_table,
)


def frame(men, women, **extra):
    rows = [("M", v) for v in men] + [("F", v) for v in women]
    df = pd.DataFrame(rows, columns=["gender", "hourly_total"])
    for name, value in extra.items():
        df[name] = value
    return df


def test_mean_and_median_gap_for_six_workers():
    df = frame([20, 22, 30], [18, 20, 25])
    assert mean_gap(df) == pytest.approx(0.125, abs=1e-12)
    assert median_gap(df) == pytest.approx(2 / 22, abs=1e-12)
    assert round(median_gap(df) * 100, 4) == 9.0909


def test_gap_is_nan_when_male_figure_is_zero():
    assert math.isnan(gap(0.0, 1.0))
    assert gap(10.0, 12.0) == pytest.approx(-0.2)


def test_gap_is_nan_with_one_gender_missing():
    assert math.isnan(mean_gap(frame([10, 12], [])))


def test_quartile_bands_with_ties_at_boundaries():
    values = [10, 10, 12, 12, 12, 12, 15, 20]
    female = [True, False, True, True, True, False, False, False]
    bands = quartile_bands(values, female)
    assert [b.female_share for b in bands] == [0.5, 0.75, 0.75, 0.0]
    assert [b.band for b in bands] == ["Q1", "Q2", "Q3", "Q4"]
    assert sum(b.size for b in bands) == 8


def test_quartile_bands_without_ties_is_a_plain_split():
    values = list(range(1, 9))
    female = [True, True, False, False, True, False, False, False]
    shares = [b.female_share for b in quartile_bands(values, female)]
    assert shares == [1.0, 0.0, 0.5, 0.0]


def test_quartile_bands_handle_n_not_divisible_by_four():
    bands = quartile_bands([1, 2, 3, 4, 5, 6], [True] * 3 + [False] * 3)
    assert [b.size for b in bands] == [1.5] * 4
    assert bands[0].women == pytest.approx(1.5)
    assert bands[1].women == pytest.approx(1.5)
    assert bands[2].women == pytest.approx(0.0)
    assert sum(b.women + b.men for b in bands) == pytest.approx(6)


def test_quartile_bands_all_tied_follow_the_overall_mix():
    bands = quartile_bands([5.0] * 8, [True] * 2 + [False] * 6)
    assert all(b.female_share == pytest.approx(0.25) for b in bands)


def test_quartile_bands_empty():
    assert all(b.size == 0 for b in quartile_bands([], []))


@settings(deadline=None, max_examples=200)
@given(
    st.lists(
        st.tuples(st.integers(min_value=1, max_value=6), st.booleans()), min_size=4, max_size=40
    ),
    st.randoms(use_true_random=False),
)
def test_quartile_bands_do_not_depend_on_row_order(pairs, rnd):
    values = [float(v) for v, _ in pairs]
    female = [f for _, f in pairs]
    base = quartile_bands(values, female)
    order = list(range(len(pairs)))
    rnd.shuffle(order)
    shuffled = quartile_bands([values[i] for i in order], [female[i] for i in order])
    for a, b in zip(base, shuffled, strict=True):
        assert a.women == pytest.approx(b.women, abs=1e-9)
        assert a.men == pytest.approx(b.men, abs=1e-9)
    assert sum(b.size for b in base) == pytest.approx(len(pairs))
    assert sum(b.women for b in base) == pytest.approx(sum(female))


def test_indicator_rows_and_share_receiving():
    df = frame([20, 22, 30], [18, 20, 25])
    df["hourly_complementary"] = [0, 2, 4, 0, 0, 1.0]
    df["receives_complementary"] = [0, 1, 1, 0, 0, 1]
    rows = indicator_rows(df).set_index("indicator")
    assert rows.loc["a", "gap"] == pytest.approx(0.125)
    assert rows.loc["b", "male"] == pytest.approx(2.0)
    assert rows.loc["b", "female"] == pytest.approx(1 / 3)
    assert rows.loc["d", "male"] == 2.0
    assert rows.loc["d", "female"] == 0.0
    assert rows.loc["e", "male"] == pytest.approx(2 / 3)
    assert rows.loc["e", "female"] == pytest.approx(1 / 3)
    assert list(rows.index) == list("abcde")


def test_category_gaps_split_basic_and_complementary():
    df = pd.DataFrame(
        {
            "category": ["C1"] * 4 + ["C2"] * 2,
            "gender": ["M", "M", "F", "F", "M", "F"],
            "hourly_basic": [20.0, 20.0, 18.0, 18.0, 30.0, 30.0],
            "hourly_complementary": [2.0, 2.0, 1.0, 1.0, 0.0, 0.0],
        }
    )
    df["hourly_total"] = df["hourly_basic"] + df["hourly_complementary"]
    out = category_gaps(df).set_index("category")
    assert out.loc["C1", "mean_gap_basic"] == pytest.approx(0.10)
    assert out.loc["C1", "mean_gap_complementary"] == pytest.approx(0.5)
    assert out.loc["C1", "mean_gap_total"] == pytest.approx(3 / 22)
    assert out.loc["C2", "mean_gap_basic"] == 0.0
    assert math.isnan(out.loc["C2", "mean_gap_complementary"])


def test_quartile_table_matches_bands():
    df = frame([20, 22, 30, 40], [18, 20, 25, 45])
    table = quartile_table(df)
    assert list(table["quartile"]) == ["Q1", "Q2", "Q3", "Q4"]
    assert np.allclose(table["female_share"] + table["male_share"], 1.0)
