"""Command line interface."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Annotated

import typer

from .config import DEFAULT_CRITERIA, GAP_THRESHOLD, PAY_BASIS, REFERENCE_YEAR
from .explain import (
    FLAG_INSUFFICIENT,
    CategoryReport,
    Decomposition,
    explain_all,
    explain_category,
)
from .export import export_all
from .indicators import category_gaps, indicator_rows, quartile_table
from .pipeline import Analysis, build_analysis
from .synth import write_dataset
from .validate import validate_twb

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="EU pay transparency indicators, category decomposition and a validated Tableau workbook.",
)

DataDir = Annotated[Path, typer.Option("--data", help="Directory with the input files.")]
Year = Annotated[int, typer.Option("--year", help="Reference year.")]
CutPoints = Annotated[
    list[float] | None,
    typer.Option("--cut-point", help="Override the category cut points (repeat per cut)."),
]


def pct(value: float, digits: int = 2) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "n/a"
    return f"{value * 100:.{digits}f}%"


def _echo_basis(analysis: Analysis) -> None:
    basis = analysis.basis
    typer.echo(f"Pay basis: {PAY_BASIS}")
    typer.echo(
        f"Reference year {basis['reference_year']}: {basis['workers_priced']} workers priced, "
        f"{basis['workers_excluded']} excluded"
    )
    typer.echo("")


def _load(data: Path, year: int, cut_points: list[float] | None = None) -> Analysis:
    try:
        return build_analysis(data, year, cut_points or None)
    except (FileNotFoundError, ValueError) as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2) from exc


@app.command()
def generate(
    out: Annotated[Path, typer.Option("--out", help="Output directory.")] = Path("data"),
    seed: Annotated[int, typer.Option("--seed")] = 2026,
    year: Year = REFERENCE_YEAR,
) -> None:
    """Write the synthetic employer: workers.csv, pay_lines.csv, jobs.yaml and truth.json."""
    data = write_dataset(out, seed, year)
    typer.echo(f"Wrote {out}/ (seed {seed}, reference year {year})")
    typer.echo(f"  workers.csv    {len(data['workers'])} workers")
    typer.echo(f"  pay_lines.csv  {len(data['pay_lines'])} payroll lines")
    typer.echo(f"  jobs.yaml      {len(data['jobs']['jobs'])} jobs")
    typer.echo("  truth.json     planted patterns")


@app.command()
def hourly(
    data: DataDir = Path("data"),
    year: Year = REFERENCE_YEAR,
    out: Annotated[Path | None, typer.Option("--out", help="Write per-worker pay CSV.")] = None,
) -> None:
    """Gross hourly pay per worker, with the workers that were excluded and why."""
    analysis = _load(data, year)
    _echo_basis(analysis)
    table = analysis.table
    typer.echo(f"{'':<8}{'workers':>8}{'basic':>10}{'compl.':>10}{'total':>10}{'median':>10}")
    for label, part in (
        ("Women", table[table["gender"] == "F"]),
        ("Men", table[table["gender"] == "M"]),
    ):
        typer.echo(
            f"{label:<8}{len(part):>8}{part['hourly_basic'].mean():>10.2f}"
            f"{part['hourly_complementary'].mean():>10.2f}{part['hourly_total'].mean():>10.2f}"
            f"{part['hourly_total'].median():>10.2f}"
        )
    if len(analysis.excluded):
        typer.echo("")
        typer.echo("Excluded workers:")
        for row in analysis.excluded.itertuples(index=False):
            typer.echo(f"  {row.worker_id}  {row.reason}")
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        table.assign(pay_basis=PAY_BASIS).to_csv(out, index=False, lineterminator="\n")
        typer.echo(f"\nWrote {out}")


@app.command()
def indicators(data: DataDir = Path("data"), year: Year = REFERENCE_YEAR) -> None:
    """The seven Article 9(1) indicators (a) to (g)."""
    analysis = _load(data, year)
    _echo_basis(analysis)
    table = analysis.table
    typer.echo(f"{'Indicator':<46}{'Women':>10}{'Men':>10}{'Gap':>10}")
    rows = indicator_rows(table)
    for row in rows.itertuples(index=False):
        label = f"({row.indicator}) {row.description}"
        if row.indicator in "abcd":
            typer.echo(f"{label:<46}{row.female:>10.2f}{row.male:>10.2f}{pct(row.gap):>10}")
        else:
            typer.echo(f"{label:<46}{pct(row.female):>10}{pct(row.male):>10}")
    for band in quartile_table(table).itertuples(index=False):
        label = f"(f) Quartile {band.quartile} share of band"
        typer.echo(f"{label:<46}{pct(band.female_share):>10}{pct(band.male_share):>10}")
    typer.echo("(g) Gap by category of workers")
    typer.echo(f"    {'':<4}{'':>6}{'':>6}{'':>10}{'basic':>10}{'compl.':>10}{'total':>10}")
    for row in category_gaps(table).itertuples(index=False):
        typer.echo(
            f"    {row.category:<4}{row.n_female:>4} W{row.n_male:>4} M  "
            f"{pct(row.mean_gap_basic):>10}{pct(row.mean_gap_complementary):>10}"
            f"{pct(row.mean_gap_total):>10}"
        )
    typer.echo("")
    typer.echo("Hourly amounts in EUR. Gap = (male - female) / male.")


def _flag_text(report: CategoryReport) -> str:
    proxies = ", ".join(p.criterion for p in report.proxies)
    return f"{report.flag} (proxy: {proxies})" if proxies else report.flag


@app.command()
def categories(
    data: DataDir = Path("data"), year: Year = REFERENCE_YEAR, cut_points: CutPoints = None
) -> None:
    """Job evaluation and the per-category gap, decomposition and decision."""
    analysis = _load(data, year, cut_points)
    _echo_basis(analysis)
    typer.echo(f"{'Job':<6}{'Title':<26}{'Points':>7}  Category")
    for row in analysis.evaluation.table().itertuples(index=False):
        typer.echo(f"{row.job_code:<6}{row.title:<26}{row.points:>7.1f}  {row.category}")
    typer.echo("")
    header = (
        f"{'Cat':<5}{'Women':>6}{'Men':>6}{'Raw gap':>10}{'Explained':>11}{'Unexplained':>13}  Flag"
    )
    typer.echo(header)
    for report in explain_all(analysis.table):
        dec = report.with_all
        explained = pct(dec.explained_pct) if dec.ok else "n/a"
        unexplained = pct(dec.unexplained_pct) if dec.ok else "n/a"
        typer.echo(
            f"{report.category:<5}{report.n_female:>6}{report.n_male:>6}"
            f"{pct(report.raw_mean_gap):>10}{explained:>11}{unexplained:>13}  {_flag_text(report)}"
        )
    typer.echo("")
    typer.echo(
        f"Rule (analysis aid, not legal advice): joint-assessment when the raw mean gap and the "
        f"unexplained gap are both >= {GAP_THRESHOLD:.0%}; review when the raw gap is >= "
        f"{GAP_THRESHOLD:.0%} and a proxy-flagged criterion carries the explanation. "
        f"The 5% test uses point estimates with no standard errors."
    )


def _echo_decomposition(title: str, dec: Decomposition) -> None:
    typer.echo(title)
    if not dec.ok:
        typer.echo(f"  {FLAG_INSUFFICIENT}: {dec.reason}")
        return
    typer.echo(f"  criteria          {', '.join(dec.criteria) or '(none)'}")
    if dec.dropped_constant:
        typer.echo(f"  dropped (constant) {', '.join(dec.dropped_constant)}")
    typer.echo(f"  raw log gap       {dec.raw_log_gap:>9.4f}   ({pct(dec.raw_pct)})")
    typer.echo(f"  explained         {dec.explained:>9.4f}   ({pct(dec.explained_pct)})")
    typer.echo(f"  unexplained       {dec.unexplained:>9.4f}   ({pct(dec.unexplained_pct)})")
    typer.echo(f"    men's coefficient advantage    {dec.unexplained_men:>9.4f}")
    typer.echo(f"    women's coefficient shortfall  {dec.unexplained_women:>9.4f}")
    typer.echo("  explained by criterion (mean difference x reference coefficient)")
    for name, value in dec.contributions.items():
        if name != "intercept":
            typer.echo(f"    {name:<20}{value:>9.4f}")


@app.command()
def explain(
    category: Annotated[str, typer.Argument(help="Category label, e.g. C4.")],
    data: DataDir = Path("data"),
    year: Year = REFERENCE_YEAR,
    criteria: Annotated[
        list[str] | None, typer.Option("--criterion", help="Replace the declared criteria.")
    ] = None,
    add: Annotated[
        list[str] | None, typer.Option("--add-criterion", help="Add a criterion to the defaults.")
    ] = None,
    cut_points: CutPoints = None,
) -> None:
    """Oaxaca-Blinder decomposition for one category, with the proxy check."""
    analysis = _load(data, year, cut_points)
    chosen = list(criteria or DEFAULT_CRITERIA) + list(add or [])
    try:
        report = explain_category(analysis.table, category, chosen)
    except ValueError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2) from exc
    _echo_basis(analysis)
    typer.echo(f"Category {report.category}: {report.n_female} women, {report.n_male} men")
    typer.echo(f"Raw mean gap (gross hourly pay): {pct(report.raw_mean_gap)}")
    typer.echo("")
    _echo_decomposition("Decomposition with all declared criteria", report.with_all)
    if report.proxies:
        typer.echo("")
        for proxy in report.proxies:
            typer.echo(
                f"WARNING: {proxy.criterion} correlates {proxy.correlation:+.2f} with gender "
                f"(|r| >= 0.5): possible proxy"
            )
        if report.without_proxies is not None:
            typer.echo("")
            _echo_decomposition(
                "Decomposition without the proxy-flagged criteria", report.without_proxies
            )
    typer.echo("")
    typer.echo(f"Decision: {_flag_text(report)}")


@app.command()
def export(
    data: DataDir = Path("data"),
    out: Annotated[Path, typer.Option("--out", help="Tableau output directory.")] = Path("tableau"),
    year: Year = REFERENCE_YEAR,
) -> None:
    """Write the CSVs behind the workbook and generate PayTransparency.twb."""
    analysis = _load(data, year)
    for path in export_all(analysis, out):
        typer.echo(f"wrote {path}")
    typer.echo(f"Pay basis: {PAY_BASIS}")


@app.command("validate-twb")
def validate_twb_command(
    twb: Annotated[Path, typer.Argument(help="Workbook to validate.")] = Path(
        "tableau/PayTransparency.twb"
    ),
    data: Annotated[Path | None, typer.Option("--data", help="CSV directory.")] = None,
) -> None:
    """Statically validate the workbook and evaluate its calculations against Python."""
    report = validate_twb(twb, data)
    for check in report.checks:
        typer.echo(f"ok   {check}")
    if report.ok:
        typer.echo(f"PASS ({report.compared} metric comparisons within 1e-9)")
        return
    for problem in report.problems:
        typer.echo(f"FAIL {problem}")
    raise typer.Exit(1)


if __name__ == "__main__":  # pragma: no cover
    app()
