import pandas as pd
import pytest

from pay_gap_reporter.hourly import compute_hourly


def workers(*rows):
    return pd.DataFrame(rows, columns=["worker_id", "gender"])


def lines(*rows):
    return pd.DataFrame(rows, columns=["worker_id", "month", "component", "amount", "paid_hours"])


def test_basic_plus_bonus_over_paid_hours():
    result = compute_hourly(
        workers(("W1", "F")),
        lines(("W1", "2025-12", "base", 30000.0, 1600), ("W1", "2025-12", "bonus", 2000.0, 0)),
    )
    row = result.table.iloc[0]
    assert row["hourly_total"] == 20.00
    assert row["hourly_basic"] == 18.75
    assert row["hourly_complementary"] == 1.25
    assert row["receives_complementary"] == 1


def test_overtime_hours_count_as_paid_hours():
    result = compute_hourly(
        workers(("W1", "M")),
        lines(
            ("W1", "2025-01", "base", 1000.0, 100),
            ("W1", "2025-01", "overtime", 250.0, 10),
        ),
    )
    row = result.table.iloc[0]
    assert row["paid_hours"] == 110
    assert row["hourly_basic"] == pytest.approx(1000 / 110, abs=1e-6)
    assert row["hourly_complementary"] == pytest.approx(250 / 110, abs=1e-6)
    assert row["hourly_total"] == pytest.approx(1250 / 110, abs=1e-6)


def test_partial_year_worker_uses_paid_months_only():
    result = compute_hourly(
        workers(("W1", "F")),
        lines(
            ("W1", "2025-07", "base", 1730.0, 173),
            ("W1", "2025-08", "base", 1730.0, 173),
        ),
    )
    row = result.table.iloc[0]
    assert row["hourly_total"] == 10.0
    assert row["months_paid"] == 2


def test_zero_paid_hours_and_missing_lines_are_excluded_with_reasons():
    result = compute_hourly(
        workers(("W1", "F"), ("W2", "M"), ("W3", "M")),
        lines(
            ("W1", "2025-01", "base", 0.0, 0),
            ("W3", "2025-01", "base", 1000.0, 100),
        ),
    )
    assert list(result.table["worker_id"]) == ["W3"]
    reasons = dict(zip(result.excluded["worker_id"], result.excluded["reason"], strict=True))
    assert reasons == {
        "W1": "no paid hours in the reference year",
        "W2": "no pay lines in the reference year",
    }
    assert result.basis["workers_excluded"] == 2


def test_lines_outside_the_reference_year_are_ignored():
    result = compute_hourly(
        workers(("W1", "F")),
        lines(
            ("W1", "2024-12", "base", 9999.0, 1),
            ("W1", "2025-01", "base", 1000.0, 100),
        ),
        year=2025,
    )
    assert result.table.iloc[0]["hourly_total"] == 10.0


def test_receives_complementary_is_zero_without_complementary_lines():
    result = compute_hourly(workers(("W1", "F")), lines(("W1", "2025-01", "base", 1000.0, 100)))
    assert result.table.iloc[0]["receives_complementary"] == 0
    assert result.table.iloc[0]["hourly_complementary"] == 0.0


@pytest.mark.parametrize(
    ("worker_rows", "line_rows", "message"),
    [
        ([("W1", "X")], [("W1", "2025-01", "base", 1.0, 1)], "unknown gender"),
        ([("W1", "F")], [("W1", "2025-01", "tips", 1.0, 1)], "unknown pay components"),
        ([("W1", "F")], [("W9", "2025-01", "base", 1.0, 1)], "unknown workers"),
    ],
)
def test_invalid_input_is_rejected(worker_rows, line_rows, message):
    with pytest.raises(ValueError, match=message):
        compute_hourly(workers(*worker_rows), lines(*line_rows))


def test_basis_names_the_component_mapping():
    result = compute_hourly(workers(("W1", "F")), lines(("W1", "2025-01", "base", 1.0, 1)))
    assert result.basis["basic_components"] == ["base"]
    assert result.basis["complementary_components"] == [
        "overtime",
        "shift_premium",
        "bonus",
        "allowance",
    ]
    assert "paid hours" in result.basis["definition"]


@pytest.mark.parametrize("amount", [float("nan"), -5.0])
def test_missing_or_negative_amounts_are_rejected(amount):
    with pytest.raises(ValueError, match="missing or negative amounts"):
        compute_hourly(workers(("W1", "F")), lines(("W1", "2025-01", "base", amount, 10)))
