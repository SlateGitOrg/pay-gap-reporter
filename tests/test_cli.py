import pandas as pd
from conftest import clean
from typer.testing import CliRunner

from pay_gap_reporter.cli import app
from pay_gap_reporter.config import PAY_BASIS

runner = CliRunner()


def run(*args):
    result = runner.invoke(app, [str(a) for a in args])
    return result.exit_code, clean(result.output)


def test_generate_writes_the_four_inputs(tmp_path):
    code, out = run("generate", "--out", tmp_path / "d", "--seed", 3)
    assert code == 0
    assert "workers.csv 1400 workers" in out
    assert sorted(p.name for p in (tmp_path / "d").iterdir()) == [
        "jobs.yaml",
        "pay_lines.csv",
        "truth.json",
        "workers.csv",
    ]


def test_hourly_reports_pay_basis_and_exclusions(data_dir):
    code, out = run("hourly", "--data", data_dir)
    assert code == 0
    assert "Pay basis: gross hourly pay = (basic + complementary) / paid hours" in out
    assert "1392 workers priced, 8 excluded" in out
    assert "no paid hours in the reference year" in out
    assert "no pay lines in the reference year" in out


def test_hourly_out_csv_carries_the_pay_basis(data_dir, tmp_path):
    target = tmp_path / "pay.csv"
    assert run("hourly", "--data", data_dir, "--out", target)[0] == 0
    frame = pd.read_csv(target)
    assert set(frame["pay_basis"]) == {PAY_BASIS}
    assert "overtime + shift_premium + bonus + allowance" in PAY_BASIS


def test_export_workers_csv_carries_the_pay_basis(data_dir, tmp_path):
    assert run("export", "--data", data_dir, "--out", tmp_path / "t")[0] == 0
    frame = pd.read_csv(tmp_path / "t" / "data" / "workers_hourly.csv")
    assert set(frame["pay_basis"]) == {PAY_BASIS}


def test_indicators_lists_all_seven(data_dir):
    code, out = run("indicators", "--data", data_dir)
    assert code == 0
    for letter in "abcde":
        assert f"({letter}) " in out
    assert "(f) Quartile Q1" in out and "(f) Quartile Q4" in out
    assert "(g) Gap by category of workers" in out
    assert "Pay basis:" in out


def test_categories_prints_the_decision(data_dir):
    code, out = run("categories", "--data", data_dir)
    assert code == 0
    assert "C4 88 132" in out and "joint-assessment" in out
    assert "C2 45 105" in out and "explained" in out
    assert "not legal advice" in out


def test_categories_cut_points_can_be_overridden(data_dir):
    code, out = run("categories", "--data", data_dir, "--cut-point", 60)
    assert code == 0
    assert "C3" not in out.split("Rule")[0].split("Cat Women")[1]


def test_explain_c4_and_c2(data_dir):
    code, out = run("explain", "C4", "--data", data_dir)
    assert code == 0 and "Decision: joint-assessment" in out
    code, out = run("explain", "C2", "--data", data_dir)
    assert code == 0 and "Decision: explained" in out and "pay_scale_step" in out


def test_explain_warns_about_a_proxy_criterion(data_dir):
    code, out = run("explain", "C3", "--data", data_dir, "--add-criterion", "school_hours_contract")
    assert code == 0
    assert "WARNING: school_hours_contract correlates" in out
    assert "Decomposition without the proxy-flagged criteria" in out


def test_explain_unknown_category_and_missing_data(data_dir, tmp_path):
    code, out = run("explain", "C9", "--data", data_dir)
    assert code == 2 and "no workers in category C9" in out
    code, out = run("indicators", "--data", tmp_path / "nowhere")
    assert code == 2 and "pay-gap-reporter generate" in out


def test_export_then_validate_and_repeat_is_byte_identical(data_dir, tmp_path):
    first, second = tmp_path / "one", tmp_path / "two"
    assert run("export", "--data", data_dir, "--out", first)[0] == 0
    assert run("export", "--data", data_dir, "--out", second)[0] == 0
    names = sorted(p.relative_to(first) for p in first.rglob("*") if p.is_file())
    assert len(names) == 7
    for name in names:
        assert (first / name).read_bytes() == (second / name).read_bytes()
    code, out = run("validate-twb", first / "PayTransparency.twb")
    assert code == 0 and "PASS (84 metric comparisons" in out


def test_two_generate_and_export_runs_give_identical_exports(tmp_path):
    outputs = []
    for run_dir in ("a", "b"):
        base = tmp_path / run_dir
        assert run("generate", "--out", base / "data", "--seed", 11)[0] == 0
        assert run("export", "--data", base / "data", "--out", base / "tableau")[0] == 0
        outputs.append(base / "tableau")
    for path in sorted(outputs[0].rglob("*")):
        if path.is_file():
            other = outputs[1] / path.relative_to(outputs[0])
            assert path.read_bytes() == other.read_bytes()


def test_validate_twb_fails_on_a_renamed_column(data_dir, tmp_path):
    out = tmp_path / "t"
    assert run("export", "--data", data_dir, "--out", out)[0] == 0
    csv = out / "data" / "workers_hourly.csv"
    csv.write_text(csv.read_text().replace("hourly_total", "hourly_pay", 1))
    code, text = run("validate-twb", out / "PayTransparency.twb")
    assert code == 1
    assert "FAIL workers_hourly.csv: column 'hourly_total'" in text


def test_workers_csv_missing_a_criteria_column_is_a_clean_error(data_dir, tmp_path):
    import shutil

    broken = tmp_path / "broken"
    shutil.copytree(data_dir, broken)
    csv = broken / "workers.csv"
    csv.write_text(csv.read_text().replace("night_shift_share", "night_share", 1))
    code, text = run("indicators", "--data", broken)
    assert code == 2
    assert "missing required columns: night_shift_share" in text
    assert "Traceback" not in text


def test_validate_twb_fails_when_the_workbook_directory_points_elsewhere(data_dir, tmp_path):
    out = tmp_path / "t"
    assert run("export", "--data", data_dir, "--out", out)[0] == 0
    twb = out / "PayTransparency.twb"
    twb.write_text(twb.read_text().replace('directory="data"', 'directory="elsewhere"'))
    code, text = run("validate-twb", twb)
    assert code == 1
    assert "workbook directory 'elsewhere' does not point at" in text
