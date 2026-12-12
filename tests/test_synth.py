import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from pay_gap_reporter.indicators import quartile_bands
from pay_gap_reporter.synth import generate, write_dataset


def test_headcounts_and_shape(data_dir):
    workers = pd.read_csv(data_dir / "workers.csv")
    assert len(workers) == 1400
    assert workers["worker_id"].is_unique
    assert workers["job_code"].nunique() == 18
    assert set(workers["gender"]) == {"F", "M"}


def test_part_time_share_and_gender_mix(data_dir):
    workers = pd.read_csv(data_dir / "workers.csv")
    part_time = workers[workers["contract_hours"] < 40]
    assert len(part_time) / len(workers) == pytest.approx(0.22, abs=0.001)
    assert (part_time["gender"] == "F").mean() == pytest.approx(0.70, abs=0.005)


def test_pay_scale_has_twelve_steps_and_many_identical_rates(table):
    assert table["pay_scale_step"].min() == 1
    assert table["pay_scale_step"].max() == 12
    counts = table["hourly_total"].map(table["hourly_total"].value_counts())
    assert (counts > 1).mean() >= 0.4  # at least 40% of workers share their hourly pay


def test_ties_fall_on_quartile_boundaries(table):
    values = np.sort(table["hourly_total"].to_numpy())
    n = len(values)
    straddling = 0
    for k in (1, 2, 3):
        edge = k * n / 4
        low, high = int(np.floor(edge)), int(np.ceil(edge))
        if low > 0 and values[low - 1] == values[min(high, n - 1)]:
            straddling += 1
    assert straddling >= 1


def test_quartile_shares_do_not_depend_on_row_order_on_real_data(table):
    shuffled = table.sample(frac=1.0, random_state=7)
    a = quartile_bands(table["hourly_total"], table["gender"] == "F")
    b = quartile_bands(shuffled["hourly_total"], shuffled["gender"] == "F")
    assert [x.women for x in a] == pytest.approx([x.women for x in b], abs=1e-9)


def test_planted_patterns_are_recorded_in_truth(data_dir):
    truth = json.loads((data_dir / "truth.json").read_text())
    planted = truth["planted"]
    assert 10.0 <= planted["C2"]["tenure_mean_men"] <= 12.0
    assert 4.0 <= planted["C2"]["tenure_mean_women"] <= 6.0
    assert planted["C4"]["women_pay_factor"] == 0.93
    assert planted["school_hours_contract"]["women_share_c3"] >= 0.94
    assert planted["school_hours_contract"]["men_share_c3"] <= 0.05
    assert truth["headcount"]["C4"]["F"] >= 40 and truth["headcount"]["C4"]["M"] >= 40
    assert planted["C6"]["night_share_mean_men"] > 2.5 * planted["C6"]["night_share_mean_women"]
    assert sum(sum(v.values()) for v in truth["headcount"].values()) == 1400


def test_school_hours_contract_is_held_by_c3_women_only(table):
    held = table[table["school_hours_contract"] == 1]
    assert set(held["category"]) == {"C3"}
    assert (held["gender"] == "F").mean() >= 0.9


def test_unpaid_and_unlisted_workers_are_listed_and_excluded(data_dir, analysis):
    truth = json.loads((data_dir / "truth.json").read_text())
    expected = sorted(truth["unpaid_leave_workers"] + truth["no_payroll_workers"])
    assert list(analysis.excluded["worker_id"]) == expected
    assert len(analysis.table) == 1400 - len(expected)


def test_same_seed_gives_identical_files(tmp_path: Path):
    write_dataset(tmp_path / "a", seed=5)
    write_dataset(tmp_path / "b", seed=5)
    for name in ("workers.csv", "pay_lines.csv", "jobs.yaml", "truth.json"):
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes()


def test_a_different_seed_changes_the_data():
    a, b = generate(1), generate(2)
    assert not a["pay_lines"].equals(b["pay_lines"])
