# pay-gap-reporter

[![CI](https://github.com/SlateGitOrg/pay-gap-reporter/actions/workflows/ci.yml/badge.svg)](https://github.com/SlateGitOrg/pay-gap-reporter/actions/workflows/ci.yml)

![pay-gap-reporter](assets/hero.png)

pay-gap-reporter turns payroll lines into the seven gender pay gap indicators of Article 9(1) of the EU Pay Transparency Directive (2023/970), groups jobs into categories of equal value from a job evaluation, and tests for each category whether a gap of 5% or more is explained by gender-neutral criteria. The explanation test is a twofold Oaxaca-Blinder decomposition of log hourly pay, with a check that flags criteria that are close to gender proxies. Quartile bands are built so that workers tied at a band boundary are shared fractionally, which makes the result independent of row order. Results are exported as CSVs behind a generated Tableau workbook (`.twb`), and a validator checks the workbook against the data and against the Python reference. All data in this repository is synthetic.

## The problem

The Directive, which member states had to transpose by 7 June 2026, makes employers with 150 or more workers report seven gender pay gap indicators from June 2027. They include the gap within each category of workers doing the same work or work of equal value. A gap of 5% or more in a category that is not justified by objective, gender-neutral criteria leads to a joint pay assessment.

HR analysts at a 1,400-person logistics company compute these in spreadsheets with inconsistent definitions: annual or hourly pay, which components count, how part-timers are treated, and what happens to workers tied at a quartile boundary. The compensation team also cannot tell which category gaps are explained by tenure or shift work and which are not.

## How it works

```mermaid
flowchart LR
    A["workers.csv, pay_lines.csv<br/>payroll lines"] --> B["Gross hourly pay<br/>basic + complementary<br/>over paid hours"]
    B --> C["Article 9 indicators (a)-(e)<br/>and quartile bands (f)<br/>fractional tie rule"]
    J["jobs.yaml<br/>job evaluation"] --> K["6 categories of<br/>equal value"]
    B --> K
    K --> D["Per-category gap (g)<br/>basic and complementary"]
    K --> E["Oaxaca-Blinder<br/>explained / unexplained<br/>plus proxy check"]
    D --> F["5% decision rule<br/>ok / explained / review /<br/>joint-assessment"]
    E --> F
    C --> G["CSVs in tableau/data"]
    D --> G
    F --> G
    G --> H["PayTransparency.twb<br/>validated against Python"]
```

* `hourly`: gross hourly pay for the reference year, `(basic + complementary) / paid hours`, with basic and complementary hourly kept separately. Basic is the `base` component; complementary is `overtime`, `shift_premium`, `bonus` and `allowance`. Paid hours are regular plus overtime hours. Workers with no paid hours are excluded with a reason. The pay basis is printed by `hourly`, `indicators`, `categories`, `explain` and `export`, and written into every exported CSV (a `pay_basis` column in `workers_hourly.csv`, `indicators.csv`, `category_gaps.csv`, `quartiles.csv` and `decomposition.csv`), the `hourly --out` CSV and `pay_basis.json`.
* `indicators`: Article 9(1)(a) to (g). Gap = (male - female) / male. Quartile bands sort workers by pay into four equal bands; workers tied at a boundary are split across the bands in proportion to the tied group's gender mix.
* `categories`: scores 18 jobs 1 to 5 on skills, effort, responsibility and working conditions, weights them and cuts total points into 6 categories (cut points are configurable), then runs the decomposition for each category.
* `explain`: twofold Oaxaca-Blinder per category on log hourly pay with tenure, pay-scale step, night-shift share and location zone as declared criteria. It reports "insufficient data" when either gender has fewer than 10 workers or the design is rank-deficient, and flags any criterion with |r| >= 0.5 against gender as a possible proxy, reporting the decomposition with and without it.
* `export` and `validate-twb`: write the CSVs and the workbook from a field registry, then check the workbook's structure and evaluate its calculated fields with a small evaluator.

The decision rule is an analysis aid, not legal advice. A category is flagged `joint-assessment` when the raw mean gap is at least 5% and the unexplained gap is at least 5%. It is flagged `review` when the raw gap is at least 5% and the explanation relies on a proxy-flagged criterion: the unexplained gap is below 5% with that criterion and at least 5% without it.

## Quick start

Python 3.12 or newer.

```bash
python -m venv .venv
.venv/bin/pip install -e ".[dev]"

.venv/bin/pay-gap-reporter generate --out data      # synthetic employer, seed 2026
.venv/bin/pay-gap-reporter hourly --data data
.venv/bin/pay-gap-reporter indicators --data data
.venv/bin/pay-gap-reporter categories --data data
.venv/bin/pay-gap-reporter explain C4 --data data
.venv/bin/pay-gap-reporter explain C3 --data data --add-criterion school_hours_contract
.venv/bin/pay-gap-reporter export --data data --out tableau
.venv/bin/pay-gap-reporter validate-twb tableau/PayTransparency.twb
```

`generate` writes `data/` (git-ignored). `export` rewrites `tableau/data/*.csv` and `tableau/PayTransparency.twb`, which are committed.

## Example output

All output below comes from the commands above on the seed-2026 data. The data is synthetic.

`pay-gap-reporter indicators --data data`:

```text
Pay basis: gross hourly pay = (basic + complementary) / paid hours; basic = base; complementary = overtime + shift_premium + bonus + allowance; paid hours = regular + overtime hours; gap = (male - female) / male
Reference year 2025: 1392 workers priced, 8 excluded

Indicator                                          Women       Men       Gap
(a) Mean gap, gross hourly pay                     21.16     23.68    10.66%
(b) Mean gap, complementary components              1.13      1.59    29.09%
(c) Median gap, gross hourly pay                   20.32     24.03    15.43%
(d) Median gap, complementary components            0.89      1.40    36.33%
(e) Share receiving complementary components      76.32%    88.81%
(f) Quartile Q1 share of band                     57.55%    42.45%
(f) Quartile Q2 share of band                     51.93%    48.07%
(f) Quartile Q3 share of band                     31.90%    68.10%
(f) Quartile Q4 share of band                     22.41%    77.59%
(g) Gap by category of workers
                                   basic    compl.     total
    C1   136 W 136 M       0.34%   -11.50%    -0.32%
    C2    45 W 105 M       9.12%     2.61%     8.83%
    C3   195 W 105 M       3.10%   -11.11%     2.73%
    C4    88 W 132 M       7.01%    -0.46%     6.43%
    C5    52 W  98 M       3.19%    -4.45%     2.80%
    C6    54 W 246 M      -0.04%    40.04%     3.95%

Hourly amounts in EUR. Gap = (male - female) / male.
```

`pay-gap-reporter categories --data data` (job evaluation table shortened):

```text
Job   Title                      Points  Category
J01   Cleaner                      28.0  C1
J02   Parcel Sorter                33.0  C1
J03   Yard Hand                    33.0  C1
...
J18   Urban Delivery Driver        87.0  C6
J17   Regional Driver              90.0  C6
J16   Long-haul Driver             93.0  C6

Cat   Women   Men   Raw gap  Explained  Unexplained  Flag
C1      136   136    -0.32%     -0.01%       -0.29%  ok
C2       45   105     8.83%      8.72%       -0.06%  explained
C3      195   105     2.73%     -0.02%        2.75%  ok
C4       88   132     6.43%     -0.09%        6.57%  joint-assessment
C5       52    98     2.80%      0.12%        2.82%  ok
C6       54   246     3.95%      4.17%       -0.20%  ok
```

`pay-gap-reporter explain C4 --data data`, women paid 7% less for identical criteria:

```text
Pay basis: gross hourly pay = (basic + complementary) / paid hours; basic = base; complementary = overtime + shift_premium + bonus + allowance; paid hours = regular + overtime hours; gap = (male - female) / male
Reference year 2025: 1392 workers priced, 8 excluded

Category C4: 88 women, 132 men
Raw mean gap (gross hourly pay): 6.43%

Decomposition with all declared criteria
  criteria          tenure_years, pay_scale_step, night_shift_share, location_zone
  raw log gap          0.0670   (6.48%)
  explained           -0.0009   (-0.09%)
  unexplained          0.0679   (6.57%)
    men's coefficient advantage       0.0000
    women's coefficient shortfall     0.0679
  explained by criterion (mean difference x reference coefficient)
    tenure_years          -0.0000
    pay_scale_step        -0.0002
    night_shift_share     -0.0004
    location_zone         -0.0003

Decision: joint-assessment
```

`pay-gap-reporter explain C2 --data data`, a gap caused by tenure. In the synthetic data `pay_scale_step` is `1 + floor(0.5 * tenure_years)`, so tenure and the pay-scale step are near-collinear. Read the explained total (8.72%), not the per-criterion lines: the split between `tenure_years` (-0.0040) and `pay_scale_step` (+0.0952) is not stable and says nothing about which of the two drives pay.

```text
Pay basis: gross hourly pay = (basic + complementary) / paid hours; basic = base; complementary = overtime + shift_premium + bonus + allowance; paid hours = regular + overtime hours; gap = (male - female) / male
Reference year 2025: 1392 workers priced, 8 excluded

Category C2: 45 women, 105 men
Raw mean gap (gross hourly pay): 8.83%

Decomposition with all declared criteria
  criteria          tenure_years, pay_scale_step, night_shift_share, location_zone
  raw log gap          0.0906   (8.67%)
  explained            0.0912   (8.72%)
  unexplained         -0.0006   (-0.06%)
    men's coefficient advantage       0.0000
    women's coefficient shortfall    -0.0006
  explained by criterion (mean difference x reference coefficient)
    tenure_years          -0.0040
    pay_scale_step         0.0952
    night_shift_share     -0.0002
    location_zone          0.0002

Decision: explained
```

`pay-gap-reporter explain C3 --data data --add-criterion school_hours_contract`, a criterion held almost only by women:

```text
Pay basis: gross hourly pay = (basic + complementary) / paid hours; basic = base; complementary = overtime + shift_premium + bonus + allowance; paid hours = regular + overtime hours; gap = (male - female) / male
Reference year 2025: 1392 workers priced, 8 excluded

Category C3: 195 women, 105 men
...
WARNING: school_hours_contract correlates +0.91 with gender (|r| >= 0.5): possible proxy

Decomposition without the proxy-flagged criteria
  criteria          tenure_years, pay_scale_step, night_shift_share, location_zone
  raw log gap          0.0277   (2.73%)
  explained           -0.0002   (-0.02%)
  unexplained          0.0278   (2.75%)
    men's coefficient advantage       0.0000
    women's coefficient shortfall     0.0278
  explained by criterion (mean difference x reference coefficient)
    tenure_years          -0.0000
    pay_scale_step         0.0000
    night_shift_share     -0.0001
    location_zone         -0.0001

Decision: ok (proxy: school_hours_contract)
```

`pay-gap-reporter validate-twb tableau/PayTransparency.twb`:

```text
ok   datasource columns match the CSV headers
ok   calculated fields reference existing fields and match the registry
ok   worksheets reference existing datasources, fields and column instances
ok   dashboard zones reference existing worksheets
ok   evaluated 12 calculated fields for 7 groups against Python
PASS (84 metric comparisons within 1e-9)
```

## Design decisions

1. **Hourly gross pay over paid hours, complementary components counted for everyone.** Annual pay mixes full-time and part-time workers, so every indicator uses `(basic + complementary) / paid hours`. Overtime hours are in the denominator because overtime pay is in the numerator. The mean complementary gap (b) and median (d) include workers with zero complementary pay, which matches how the share receiving them (e) is defined, at the cost of a median that can be zero.
2. **Fractional tie rule for quartile bands.** Sorting and cutting at n/4 gives different answers when a tied group straddles a boundary and rows are reordered. Each distinct pay value occupies a run of positions; its overlap with a band is split by the run's gender mix. The result depends only on the multiset of (pay, gender) pairs, and a property test shuffles rows to confirm it. The cost is fractional head counts in `quartiles.csv`.
3. **Reference coefficients from a pooled regression with a gender indicator.** Using the men's or the women's coefficients as the reference attributes the whole interaction to one side. A pooled fit with a gender dummy takes the common slopes from both groups and leaves the group shift in the unexplained part. Unexplained is defined as raw log gap minus explained, so the two sum exactly; the separate per-gender OLS fits split the unexplained part into men's advantage and women's shortfall, and that split is checked to sum to the same figure.
4. **Proxies are reported, not silently used.** A criterion with |r| >= 0.5 against gender could explain a gap away by encoding gender itself. The decomposition is reported with and without such criteria, and the `review` flag marks categories where the verdict changes. The 0.5 threshold is a screening heuristic, not a legal test.
5. **A workbook that is checked, not just generated.** Tableau cannot run in CI, so the Tableau calculated fields are plain text in a registry. `validate-twb` parses the workbook, checks that each datasource directory points at the CSV directory and every column and field reference matches the CSV headers, and evaluates `AVG`, `MEDIAN` and `SUM` over `IF` expressions (with NULL semantics) for each category and company-wide, comparing with the Python indicators to 1e-9. The workbook XML follows Tableau's text format but has not been opened in Tableau Desktop here.
6. **Planted patterns that do not depend on sampling luck.** The generator draws tenure, night-shift level, zone and overtime by quantiles with an exact count per gender, then shuffles. The planted effects (a 7% shortfall in C4, tenure-driven gap in C2, night-shift complementary gap in C6) then recover inside the asserted ranges on ten seeds (2026 plus nine others, parametrised in `tests/test_explain.py`), so the tests can assert tight ranges.

7. **Known limitations of the explanation test.** The 5% rule compares point estimates with the threshold. No standard error or confidence interval is computed, so a category whose raw or unexplained gap is close to 5% can change flag on noise. The proxy check compares each criterion with gender only; it does not test criteria against each other, so near-collinear criteria (tenure and a pay-scale step that rises with tenure) share their joint effect in an arbitrary split, although the explained total stays well defined. The seeded numbers in this README and the range assertions in the tests depend on NumPy's `Generator` stream, which NumPy does not guarantee across releases; there is no lockfile, and `pyproject.toml` sets the lower bounds to the versions the numbers were produced with (numpy 2.5.5, pandas 3.1.2). The workbook uses a relative `directory` and caption-named calculated fields rather than Tableau's `Calculation_` ids, and has not been opened in Tableau Desktop.

## Testing

```bash
.venv/bin/python -m pytest
```

105 tests, all passing. They cover hand-computed hourly pay and indicator fixtures, the quartile tie rule (including a Hypothesis property over row permutations), the exact decomposition identity in every category, recovery of the planted patterns in the seeded data and on nine other seeds, missing columns and invalid amounts in the inputs, the pay basis in the exported and `hourly --out` CSVs, the proxy warning and the insufficient-data rule, the formula evaluator, the workbook validator (including a renamed-column fixture and a workbook whose directory points elsewhere), CLI output and byte-identical repeated exports.

Lint and format: `ruff check .` and `ruff format --check .`.

## Project layout

```text
src/pay_gap_reporter/
  config.py       constants: component mapping, 5% threshold, proxy threshold
  hourly.py       gross hourly pay from payroll lines
  indicators.py   Article 9(1) indicators, quartile bands, category gaps
  categories.py   job evaluation and category bands
  explain.py      Oaxaca-Blinder decomposition, proxy check, decision rule
  pipeline.py     load inputs, build the per-worker analysis table
  synth.py        seeded synthetic employer with planted patterns
  export.py       CSV tables and workbook output
  twb.py          field registry and Tableau workbook generator
  twb_eval.py     evaluator for the Tableau calculation subset
  validate.py     static checks and evaluation against Python
  cli.py          typer commands
tableau/
  PayTransparency.twb
  data/           committed CSVs behind the workbook
tests/
```

## License

MIT
