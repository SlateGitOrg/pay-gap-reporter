import math

import numpy as np
import pandas as pd
import pytest

from pay_gap_reporter.explain import (
    FLAG_EXPLAINED,
    FLAG_INSUFFICIENT,
    FLAG_JOINT,
    FLAG_OK,
    FLAG_REVIEW,
    Decomposition,
    decide,
    decompose,
    explain_all,
    explain_category,
    explain_frame,
    pct,
    proxy_flags,
)
from pay_gap_reporter.indicators import mean_gap
from pay_gap_reporter.pipeline import build_analysis
from pay_gap_reporter.synth import write_dataset


def constructed(n_f=60, n_m=60, penalty=0.0, seed=0, noise=0.0):
    """Log pay is an exact linear function of the criteria (plus an optional women's penalty)."""
    rng = np.random.default_rng(seed)
    rows = []
    for gender, n, tenure_mean in (("F", n_f, 4.0), ("M", n_m, 9.0)):
        tenure = rng.normal(tenure_mean, 3.0, n)
        zone = rng.integers(0, 3, n).astype(float)
        night = rng.choice([0.0, 0.25, 0.5], n)
        log_pay = 2.5 + 0.03 * tenure + 0.04 * zone + 0.1 * night + noise * rng.normal(size=n)
        if gender == "F":
            log_pay = log_pay - penalty
        for i in range(n):
            rows.append((gender, tenure[i], zone[i], night[i], math.exp(log_pay[i])))
    df = pd.DataFrame(
        rows,
        columns=["gender", "tenure_years", "location_zone", "night_shift_share", "hourly_total"],
    )
    df["category"] = "CX"
    return df


CRITERIA = ["tenure_years", "location_zone", "night_shift_share"]


def test_pct_converts_log_gap():
    assert pct(0.0) == 0.0
    assert pct(math.log(1 / 0.93)) == pytest.approx(0.07)


def test_explained_plus_unexplained_equals_raw_gap_in_every_category(table):
    for report in explain_all(table):
        dec = report.with_all
        assert dec.ok
        assert dec.explained + dec.unexplained == pytest.approx(dec.raw_log_gap, abs=1e-12)
        assert dec.unexplained_men + dec.unexplained_women == pytest.approx(
            dec.unexplained, abs=1e-12
        )
        assert sum(dec.contributions.values()) == pytest.approx(dec.explained, abs=1e-12)


def test_exact_linear_pay_leaves_nothing_unexplained():
    dec = decompose(constructed(), CRITERIA)
    assert dec.ok
    assert abs(dec.unexplained) < 1e-9
    assert dec.explained == pytest.approx(dec.raw_log_gap, abs=1e-9)
    assert dec.explained > 0.1  # tenure really differs between the genders


def test_planted_unexplained_gap_is_recovered():
    dec = decompose(constructed(penalty=0.07), CRITERIA)
    assert dec.unexplained == pytest.approx(0.07, abs=1e-9)
    assert dec.unexplained_pct == pytest.approx(1 - math.exp(-0.07), abs=1e-9)
    # the explained part is the tenure difference only
    assert dec.explained == pytest.approx(0.03 * 5.0, abs=0.05)


def test_contributions_name_the_criteria():
    dec = decompose(constructed(), CRITERIA)
    assert set(dec.contributions) == {"intercept", *CRITERIA}
    assert abs(dec.contributions["intercept"]) < 1e-12
    assert dec.contributions["tenure_years"] > 0.1
    assert set(dec.coefficients) == {"men", "women", "reference"}


def test_fewer_than_ten_of_one_gender_is_insufficient_data():
    dec = decompose(constructed(n_f=8), CRITERIA)
    assert dec.status == "insufficient"
    assert "fewer than 10" in dec.reason
    assert math.isnan(dec.explained)
    report = explain_frame(constructed(n_f=8, penalty=0.2), "CX", CRITERIA)
    assert report.flag == FLAG_INSUFFICIENT


def test_rank_deficient_design_is_insufficient_data():
    df = constructed()
    df["tenure_copy"] = df["tenure_years"] * 2
    dec = decompose(df, [*CRITERIA, "tenure_copy"])
    assert dec.status == "insufficient"
    assert "rank-deficient" in dec.reason


def test_constant_criteria_are_dropped_not_fatal():
    df = constructed()
    df["flat"] = 1.0
    dec = decompose(df, [*CRITERIA, "flat"])
    assert dec.ok
    assert dec.dropped_constant == ("flat",)
    assert "flat" not in dec.criteria


def test_unknown_criterion_is_rejected():
    with pytest.raises(ValueError, match="unknown criteria columns"):
        decompose(constructed(), ["shoe_size"])


def test_proxy_flag_names_the_criterion_and_threshold():
    df = constructed()
    df["school_hours"] = (df["gender"] == "F").astype(float)
    df.loc[df.index[:3], "school_hours"] = 1.0 - df.loc[df.index[:3], "school_hours"]
    flags = proxy_flags(df, [*CRITERIA, "school_hours"])
    assert any(f.criterion == "school_hours" and f.correlation > 0.9 for f in flags)
    assert not any(f.criterion == "location_zone" for f in flags)


def test_review_when_a_proxy_carries_the_explanation():
    # women hold a contract type that is itself paid 6% less: the criterion explains the gap away,
    # but it is almost a gender proxy
    rng = np.random.default_rng(3)
    rows = []
    for gender, n in (("F", 80), ("M", 80)):
        proxy = (rng.random(n) < (0.95 if gender == "F" else 0.03)).astype(float)
        for i in range(n):
            rows.append((gender, proxy[i], math.exp(3.0 - 0.062 * proxy[i])))
    df = pd.DataFrame(rows, columns=["gender", "school_hours", "hourly_total"])
    df["category"] = "CX"
    report = explain_frame(df, "CX", ["school_hours"])
    assert report.raw_mean_gap >= 0.05
    assert report.with_all.unexplained_pct < 0.05
    assert [p.criterion for p in report.proxies] == ["school_hours"]
    assert report.without_proxies is not None
    assert report.without_proxies.unexplained_pct >= 0.05
    assert report.flag == FLAG_REVIEW


def test_decision_rule_branches():
    def dec(unexplained_log, ok=True):
        return Decomposition(
            criteria=("x",),
            dropped_constant=(),
            status="ok" if ok else "insufficient",
            raw_log_gap=0.1,
            explained=0.1 - unexplained_log,
            unexplained=unexplained_log,
        )

    big, small = dec(0.08), dec(0.01)
    assert decide(0.03, big, None) == FLAG_OK
    assert decide(float("nan"), big, None) == FLAG_OK
    assert decide(0.06, big, None) == FLAG_JOINT
    assert decide(0.06, small, None) == FLAG_EXPLAINED
    assert decide(0.06, small, big) == FLAG_REVIEW
    assert decide(0.06, small, small) == FLAG_EXPLAINED
    assert decide(0.06, dec(0.0, ok=False), None) == FLAG_INSUFFICIENT
    assert decide(0.05, big, None) == FLAG_JOINT  # the threshold itself counts


def test_explain_category_rejects_empty_category(table):
    with pytest.raises(ValueError, match="no workers in category"):
        explain_category(table, "C9")


# --- seeded recovery of the planted patterns -------------------------------------------------


@pytest.fixture(scope="module")
def reports(table):
    return {r.category: r for r in explain_all(table)}


def test_c4_unexplained_gap_is_recovered_and_flagged(reports, table):
    report = reports["C4"]
    c4 = table[table["category"] == "C4"]
    assert (c4["gender"] == "F").sum() >= 40 and (c4["gender"] == "M").sum() >= 40
    assert 0.055 <= report.with_all.unexplained_pct <= 0.085
    assert report.flag == FLAG_JOINT


def test_c2_gap_is_explained_by_tenure_and_not_flagged(reports):
    report = reports["C2"]
    assert report.raw_mean_gap >= 0.07
    assert report.with_all.unexplained_pct < 0.02
    assert report.flag == FLAG_EXPLAINED
    assert report.proxies == ()
    contributions = report.with_all.contributions
    assert contributions["pay_scale_step"] > 0.07  # tenure acts through the pay-scale step


def test_c5_gap_stays_below_the_threshold(reports):
    assert reports["C5"].raw_mean_gap < 0.05
    assert reports["C5"].flag == FLAG_OK


def test_c6_basic_gap_is_tiny_and_complementary_gap_is_large(table):
    c6 = table[table["category"] == "C6"]
    assert abs(mean_gap(c6, "hourly_basic")) < 0.01
    assert mean_gap(c6, "hourly_complementary") >= 0.20


def test_no_default_criterion_is_a_proxy_but_school_hours_is_in_c3(table):
    for report in explain_all(table):
        assert report.proxies == ()
    c3 = explain_category(table, "C3", [*DEFAULT, "school_hours_contract"])
    assert [p.criterion for p in c3.proxies] == ["school_hours_contract"]
    assert c3.proxies[0].correlation > 0.8
    assert c3.without_proxies is not None and c3.without_proxies.ok


DEFAULT = ["tenure_years", "pay_scale_step", "night_shift_share", "location_zone"]


def test_a_category_with_eight_women_returns_insufficient_data(table):
    c6 = table[table["category"] == "C6"]
    keep = pd.concat([c6[c6["gender"] == "M"], c6[c6["gender"] == "F"].head(8)])
    report = explain_frame(keep, "C6", DEFAULT)
    assert report.with_all.status == "insufficient"
    assert report.flag == FLAG_INSUFFICIENT


@pytest.mark.parametrize("seed", [1, 2, 3, 7, 11, 42, 99, 2025, 31337])
def test_planted_patterns_recover_on_other_seeds(seed, tmp_path):
    """The seeded tests above use 2026 only; the generator must not depend on that draw."""
    write_dataset(tmp_path, seed=seed)
    other = build_analysis(tmp_path).table
    found = {r.category: r for r in explain_all(other)}
    assert 0.055 <= found["C4"].with_all.unexplained_pct <= 0.085
    assert found["C4"].flag == FLAG_JOINT
    assert found["C2"].raw_mean_gap >= 0.07
    assert found["C2"].with_all.unexplained_pct < 0.02
    assert found["C2"].flag == FLAG_EXPLAINED
    assert found["C5"].raw_mean_gap < 0.05
    assert found["C5"].flag == FLAG_OK
    c6 = other[other["category"] == "C6"]
    assert abs(mean_gap(c6, "hourly_basic")) < 0.01
    assert mean_gap(c6, "hourly_complementary") >= 0.20
