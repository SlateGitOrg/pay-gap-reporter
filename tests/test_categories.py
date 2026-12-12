import pandas as pd
import pytest

from pay_gap_reporter.categories import assign_categories, parse_evaluation
from pay_gap_reporter.synth import CUT_POINTS, WEIGHTS, evaluation, jobs_spec


def test_points_are_the_weighted_score_scaled_to_100():
    ev = evaluation()
    assert ev.points({"skills": 1, "effort": 1, "responsibility": 1, "working_conditions": 1}) == 20
    assert (
        ev.points({"skills": 5, "effort": 5, "responsibility": 5, "working_conditions": 5}) == 100
    )
    # 0.35*3 + 0.25*4 + 0.25*3 + 0.15*3 = 3.25 -> 65
    assert ev.points({"skills": 3, "effort": 4, "responsibility": 3, "working_conditions": 3}) == 65


def test_eighteen_jobs_make_six_categories_of_three():
    table = evaluation().table()
    assert len(table) == 18
    assert table["category"].value_counts().to_dict() == {f"C{i}": 3 for i in range(1, 7)}


def test_category_boundaries_follow_the_cut_points():
    ev = evaluation()
    assert ev.category_of(CUT_POINTS[0] - 0.01) == "C1"
    assert ev.category_of(CUT_POINTS[0]) == "C2"
    assert ev.category_of(100) == "C6"


def test_cut_points_are_configurable():
    spec = jobs_spec()
    ev = parse_evaluation(spec, cut_points=[50.0])
    assert ev.category_labels == ["C1", "C2"]
    assert set(ev.table()["category"]) == {"C1", "C2"}


def test_weights_are_normalised():
    spec = jobs_spec()
    spec["weights"] = {k: v * 4 for k, v in WEIGHTS.items()}
    doubled = parse_evaluation(spec)
    assert doubled.table()["points"].tolist() == evaluation().table()["points"].tolist()


def test_invalid_scores_and_cut_points_are_rejected():
    spec = jobs_spec()
    spec["jobs"][0]["scores"]["skills"] = 6
    with pytest.raises(ValueError, match="skills must be an integer from 1 to 5"):
        parse_evaluation(spec)
    with pytest.raises(ValueError, match="strictly increasing"):
        parse_evaluation(jobs_spec(), cut_points=[40.0, 30.0])


def test_unknown_job_code_is_rejected():
    workers = pd.DataFrame({"worker_id": ["W1"], "job_code": ["J99"]})
    with pytest.raises(ValueError, match="unknown job codes"):
        assign_categories(workers, evaluation())


def test_planted_jobs_land_in_their_categories():
    table = evaluation().table().set_index("job_code")["category"]
    assert table["J04"] == "C2"  # transport planner
    assert table["J10"] == "C4"  # warehouse team lead
    assert {table["J16"], table["J17"], table["J18"]} == {"C6"}  # drivers
