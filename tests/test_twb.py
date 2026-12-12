import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

import pandas as pd
import pytest

from pay_gap_reporter.export import export_all
from pay_gap_reporter.twb import CALCS, build_twb
from pay_gap_reporter.twb_eval import Evaluator, FormulaError, parse
from pay_gap_reporter.validate import reference_metrics, validate_twb

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def exported(tmp_path_factory, analysis):
    out = tmp_path_factory.mktemp("tableau")
    export_all(analysis, out)
    return out


def copy_of(exported, tmp_path):
    target = tmp_path / "tableau"
    shutil.copytree(exported, target)
    return target


def test_generated_workbook_validates(exported):
    report = validate_twb(exported / "PayTransparency.twb")
    assert report.problems == []
    assert report.compared == len(CALCS) * 7  # company plus six categories


def test_committed_workbook_and_data_validate():
    twb = REPO / "tableau" / "PayTransparency.twb"
    assert twb.exists()
    report = validate_twb(twb)
    assert report.problems == []
    workers = pd.read_csv(REPO / "tableau" / "data" / "workers_hourly.csv")
    assert 1380 <= len(workers) <= 1400
    assert set(workers["category"]) == {f"C{i}" for i in range(1, 7)}


def test_workbook_has_four_worksheets_and_one_dashboard(exported):
    root = ET.parse(exported / "PayTransparency.twb").getroot()
    assert [w.get("name") for w in root.findall("./worksheets/worksheet")] == [
        "Category Gaps",
        "Quartile Bands",
        "Explained vs Unexplained",
        "Indicator Table",
    ]
    assert len(root.findall("./dashboards/dashboard")) == 1
    refline = root.find(".//reference-line")
    assert refline is not None and refline.get("value") == "0.05"
    names = {c.get("caption") for c in root.iter("column") if c.get("caption")}
    assert {"Mean Hourly Male", "Mean Gap %", "Median Gap %", "Complementary Gap %"} <= names
    assert "Receives Complementary %" in names


def test_evaluator_matches_python_per_category_and_company_wide(exported):
    workers = pd.read_csv(exported / "data" / "workers_hourly.csv")
    evaluator = Evaluator(
        {c.name: c.formula for c in CALCS},
        {
            "worker_id",
            "category",
            "gender",
            "hourly_basic",
            "hourly_complementary",
            "hourly_total",
            "receives_complementary",
        },
    )
    groups = [workers] + [part for _, part in workers.groupby("category")]
    assert len(groups) == 7
    for part in groups:
        rows = part.to_dict("records")
        expected = reference_metrics(part)
        for name in ("Mean Gap %", "Median Gap %", "Complementary Gap %"):
            assert evaluator.evaluate(name, rows) == pytest.approx(expected[name], abs=1e-9)


def test_renamed_column_fails_and_names_the_column(exported, tmp_path):
    target = copy_of(exported, tmp_path)
    path = target / "data" / "workers_hourly.csv"
    path.write_text(path.read_text().replace("hourly_total", "hourly_pay", 1))
    report = validate_twb(target / "PayTransparency.twb")
    assert not report.ok
    assert any("hourly_total" in p and "workers_hourly.csv" in p for p in report.problems)


def test_tampered_formula_fails(exported, tmp_path):
    target = copy_of(exported, tmp_path)
    twb = target / "PayTransparency.twb"
    twb.write_text(twb.read_text().replace("[hourly_total] END)", "[hourly_totl] END)", 1))
    report = validate_twb(twb)
    assert any("hourly_totl" in p for p in report.problems)


def test_missing_reference_line_and_dashboard_zone_fail(exported, tmp_path):
    target = copy_of(exported, tmp_path)
    twb = target / "PayTransparency.twb"
    text = twb.read_text().replace('value="0.05"', 'value="0.06"')
    text = text.replace('name="Quartile Bands" w=', 'name="Ghost Sheet" w=')
    twb.write_text(text)
    problems = validate_twb(twb).problems
    assert any("5% reference line" in p for p in problems)
    assert any("Ghost Sheet" in p for p in problems)


def test_unparseable_workbook_is_reported(tmp_path):
    bad = tmp_path / "bad.twb"
    bad.write_text("<workbook>")
    assert not validate_twb(bad).ok


def test_workbook_build_is_deterministic():
    assert build_twb("data") == build_twb("data")


# --- the formula evaluator -------------------------------------------------------------------

ROWS = [
    {"g": "M", "x": 10.0},
    {"g": "M", "x": 20.0},
    {"g": "M", "x": 60.0},
    {"g": "F", "x": 4.0},
    {"g": "F", "x": None},
    {"g": "F", "x": 8.0},
]


def run(formula, rows=ROWS):
    ev = Evaluator({"f": formula}, {"g", "x"})
    return ev.evaluate("f", rows)


def test_evaluator_if_without_else_gives_null_that_aggregates_skip():
    assert run("AVG(IF [g] = 'M' THEN [x] END)") == pytest.approx(30.0)
    assert run("AVG(IF [g] = 'F' THEN [x] END)") == pytest.approx(6.0)
    assert run("SUM(IF [g] = 'F' THEN 1 END)") == 3.0


def test_evaluator_median_even_and_odd():
    assert run("MEDIAN(IF [g] = 'M' THEN [x] END)") == 20.0
    assert run("MEDIAN(IF [g] = 'F' THEN [x] END)") == 6.0


def test_evaluator_arithmetic_precedence_and_null_propagation():
    assert run("2 + 3 * 4") == 14.0
    assert run("(2 + 3) * 4 - -1") == 21.0
    assert run("SUM([x]) / SUM(IF [g] = 'Z' THEN 1 END)") is None
    assert run("AVG(IF [g] = 'Z' THEN [x] END)") is None
    assert run("1 / 0") is None


def test_evaluator_if_else_and_comparisons():
    assert run("SUM(IF [x] >= 10 THEN 1 ELSE 0 END)") == 3.0
    assert run("SUM(IF [x] <> 10 THEN 1 ELSE 0 END)") == 4.0  # 10 and NULL both go to ELSE
    assert run("SUM(IF [g] = 'M' AND [x] > 15 THEN 1 ELSE 0 END)") == 2.0
    assert run("SUM(IF [x] < 5 THEN 1 ELSEIF [x] < 9 THEN 10 ELSE 100 END)") == 1 + 10 + 300 + 100


def test_evaluator_refers_to_other_calculations():
    ev = Evaluator(
        {
            "m": "AVG(IF [g] = 'M' THEN [x] END)",
            "f": "AVG(IF [g] = 'F' THEN [x] END)",
            "gap": "([m] - [f]) / [m]",
        },
        {"g", "x"},
    )
    assert ev.evaluate("gap", ROWS) == pytest.approx(0.8)


@pytest.mark.parametrize(
    "formula",
    ["COUNTD([x])", "AVG([x]", "[nope]", "AVG(IF [x] THEN)", "2 +"],
)
def test_evaluator_rejects_unsupported_or_broken_formulas(formula):
    with pytest.raises(FormulaError):
        run(formula)


def test_parse_handles_string_escapes():
    assert parse("'it''s'") == ("lit", "it's")
