"""Generate the Tableau workbook (.twb XML) from a field registry.

The workbook points at the CSVs written by `export`. Data columns come from the table registry
below, calculated fields from CALCS; the validator checks both against the files on disk.
"""

from __future__ import annotations

import hashlib
import xml.etree.ElementTree as ET
from dataclasses import dataclass

WORKBOOK_VERSION = "18.1"
THRESHOLD_LINE = 0.05


@dataclass(frozen=True)
class Column:
    name: str
    datatype: str  # string | integer | real
    role: str  # dimension | measure


@dataclass(frozen=True)
class Table:
    key: str
    filename: str
    caption: str
    columns: tuple[Column, ...]


def _dim(name):
    return Column(name, "string", "dimension")


def _num(name, datatype="real"):
    return Column(name, datatype, "measure")


TABLES = (
    Table(
        "workers",
        "workers_hourly.csv",
        "Workers (hourly pay)",
        (
            _dim("worker_id"),
            _dim("category"),
            _dim("gender"),
            _num("hourly_basic"),
            _num("hourly_complementary"),
            _num("hourly_total"),
            _num("receives_complementary", "integer"),
            _dim("pay_basis"),
        ),
    ),
    Table(
        "category_gaps",
        "category_gaps.csv",
        "Category gaps",
        (
            _dim("category"),
            _num("n_female", "integer"),
            _num("n_male", "integer"),
            _num("mean_gap_basic"),
            _num("mean_gap_complementary"),
            _num("mean_gap_total"),
            _num("median_gap_total"),
            _dim("flag"),
            _dim("pay_basis"),
        ),
    ),
    Table(
        "quartiles",
        "quartiles.csv",
        "Quartile pay bands",
        (
            _dim("quartile"),
            _num("band_size"),
            _num("women"),
            _num("men"),
            _num("female_share"),
            _num("male_share"),
            _dim("pay_basis"),
        ),
    ),
    Table(
        "decomposition",
        "decomposition.csv",
        "Oaxaca-Blinder decomposition",
        (
            _dim("category"),
            _dim("variant"),
            _dim("component"),
            _num("log_gap"),
            _num("gap_pct"),
            _dim("pay_basis"),
        ),
    ),
    Table(
        "indicators",
        "indicators.csv",
        "Indicators",
        (
            _dim("indicator"),
            _dim("article_ref"),
            _dim("description"),
            _num("female"),
            _num("male"),
            _num("gap"),
            _dim("pay_basis"),
        ),
    ),
)
TABLE_BY_KEY = {t.key: t for t in TABLES}


@dataclass(frozen=True)
class Calc:
    name: str
    formula: str
    datatype: str = "real"


MEAN_M = "AVG(IF [gender] = 'M' THEN [hourly_total] END)"
MEAN_F = "AVG(IF [gender] = 'F' THEN [hourly_total] END)"

CALCS = (
    Calc("Mean Hourly Male", MEAN_M),
    Calc("Mean Hourly Female", MEAN_F),
    Calc("Mean Gap %", "([Mean Hourly Male] - [Mean Hourly Female]) / [Mean Hourly Male]"),
    Calc("Median Hourly Male", "MEDIAN(IF [gender] = 'M' THEN [hourly_total] END)"),
    Calc("Median Hourly Female", "MEDIAN(IF [gender] = 'F' THEN [hourly_total] END)"),
    Calc(
        "Median Gap %",
        "([Median Hourly Male] - [Median Hourly Female]) / [Median Hourly Male]",
    ),
    Calc("Mean Complementary Male", "AVG(IF [gender] = 'M' THEN [hourly_complementary] END)"),
    Calc("Mean Complementary Female", "AVG(IF [gender] = 'F' THEN [hourly_complementary] END)"),
    Calc(
        "Complementary Gap %",
        "([Mean Complementary Male] - [Mean Complementary Female]) / [Mean Complementary Male]",
    ),
    Calc("Receives Complementary %", "AVG(IF [receives_complementary] = 1 THEN 1 ELSE 0 END)"),
    Calc("Women Count", "SUM(IF [gender] = 'F' THEN 1 END)"),
    Calc("Men Count", "SUM(IF [gender] = 'M' THEN 1 END)"),
)
CALC_BY_NAME = {c.name: c for c in CALCS}

WORKSHEETS = ("Category Gaps", "Quartile Bands", "Explained vs Unexplained", "Indicator Table")
DASHBOARD = "Pay Transparency"


def _ds_name(key: str) -> str:
    return "federated." + hashlib.sha1(f"pay-gap-reporter/{key}".encode()).hexdigest()[:26]


def _conn_name(key: str) -> str:
    return "textscan." + hashlib.sha1(f"conn/{key}".encode()).hexdigest()[:26]


_REMOTE_TYPE = {"string": "129", "integer": "20", "real": "5"}
_LOCAL_TYPE = {"string": "string", "integer": "integer", "real": "real"}


def _datasource(table: Table, data_dir: str) -> ET.Element:
    ds = ET.Element(
        "datasource",
        {
            "caption": table.caption,
            "inline": "true",
            "name": _ds_name(table.key),
            "version": WORKBOOK_VERSION,
        },
    )
    conn = ET.SubElement(ds, "connection", {"class": "federated"})
    named = ET.SubElement(conn, "named-connections")
    nc = ET.SubElement(
        named, "named-connection", {"caption": "data", "name": _conn_name(table.key)}
    )
    ET.SubElement(
        nc,
        "connection",
        {
            "class": "textscan",
            "directory": data_dir,
            "filename": table.filename,
            "password": "",
            "server": "",
        },
    )
    relation = ET.SubElement(
        conn,
        "relation",
        {
            "connection": _conn_name(table.key),
            "name": table.filename,
            "table": f"[{table.filename.replace('.', '#')}]",
            "type": "table",
        },
    )
    cols = ET.SubElement(
        relation,
        "columns",
        {"character-set": "UTF-8", "header": "yes", "locale": "en_US", "separator": ","},
    )
    for i, col in enumerate(table.columns):
        ET.SubElement(
            cols, "column", {"datatype": col.datatype, "name": col.name, "ordinal": str(i)}
        )
    meta = ET.SubElement(conn, "metadata-records")
    for i, col in enumerate(table.columns):
        rec = ET.SubElement(meta, "metadata-record", {"class": "column"})
        for tag, text in (
            ("remote-name", col.name),
            ("remote-type", _REMOTE_TYPE[col.datatype]),
            ("local-name", f"[{col.name}]"),
            ("parent-name", f"[{table.filename}]"),
            ("remote-alias", col.name),
            ("ordinal", str(i)),
            ("local-type", _LOCAL_TYPE[col.datatype]),
            ("aggregation", "Sum" if col.role == "measure" else "Count"),
            ("contains-null", "true"),
        ):
            ET.SubElement(rec, tag).text = text
    for col in table.columns:
        ET.SubElement(
            ds,
            "column",
            {
                "datatype": col.datatype,
                "name": f"[{col.name}]",
                "role": col.role,
                "type": "quantitative" if col.role == "measure" else "nominal",
            },
        )
    if table.key == "workers":
        for calc in CALCS:
            col = ET.SubElement(
                ds,
                "column",
                {
                    "caption": calc.name,
                    "datatype": calc.datatype,
                    "name": f"[{calc.name}]",
                    "role": "measure",
                    "type": "quantitative",
                },
            )
            ET.SubElement(col, "calculation", {"class": "tableau", "formula": calc.formula})
    return ds


def _dependencies(view: ET.Element, table: Table, dims: list[str], measures: list[tuple]) -> None:
    """Add datasource-dependencies; measures are (field, derivation, instance-name)."""
    dep = ET.SubElement(view, "datasource-dependencies", {"datasource": _ds_name(table.key)})
    for field_name in dict.fromkeys(dims + [m[0] for m in measures]):
        if field_name in CALC_BY_NAME and table.key == "workers":
            calc = CALC_BY_NAME[field_name]
            col = ET.SubElement(
                dep,
                "column",
                {
                    "caption": calc.name,
                    "datatype": calc.datatype,
                    "name": f"[{calc.name}]",
                    "role": "measure",
                    "type": "quantitative",
                },
            )
            ET.SubElement(col, "calculation", {"class": "tableau", "formula": calc.formula})
        else:
            column = next(c for c in table.columns if c.name == field_name)
            ET.SubElement(
                dep,
                "column",
                {
                    "datatype": column.datatype,
                    "name": f"[{field_name}]",
                    "role": column.role,
                    "type": "quantitative" if column.role == "measure" else "nominal",
                },
            )
    for field_name in dims:
        ET.SubElement(
            dep,
            "column-instance",
            {
                "column": f"[{field_name}]",
                "derivation": "None",
                "name": f"[none:{field_name}:nk]",
                "pivot": "key",
                "type": "nominal",
            },
        )
    for field_name, derivation, instance in measures:
        ET.SubElement(
            dep,
            "column-instance",
            {
                "column": f"[{field_name}]",
                "derivation": derivation,
                "name": instance,
                "pivot": "key",
                "type": "quantitative",
            },
        )


def _shelf(table: Table, instance: str) -> str:
    return f"[{_ds_name(table.key)}].{instance}"


def _worksheet(name, table, dims, measures, rows, cols, mark, extra=None) -> ET.Element:
    ws = ET.Element("worksheet", {"name": name})
    tbl = ET.SubElement(ws, "table")
    view = ET.SubElement(tbl, "view")
    sources = ET.SubElement(view, "datasources")
    ET.SubElement(sources, "datasource", {"caption": table.caption, "name": _ds_name(table.key)})
    _dependencies(view, table, dims, measures)
    if extra is not None:
        extra(view)
    ET.SubElement(view, "aggregation", {"value": "true"})
    ET.SubElement(tbl, "style")
    panes = ET.SubElement(tbl, "panes")
    pane = ET.SubElement(
        panes, "pane", {"selection-relaxation-option": "selection-relaxation-allow"}
    )
    pview = ET.SubElement(pane, "view")
    ET.SubElement(pview, "breakdown", {"value": "auto"})
    ET.SubElement(pane, "mark", {"class": mark})
    if name == "Category Gaps":
        ET.SubElement(
            pane,
            "reference-line",
            {
                "axis-column": _shelf(table, "[usr:Mean Gap %:qk]"),
                "enable-instant-analytics": "true",
                "formula": "constant",
                "id": "refline1",
                "label-type": "custom",
                "label": "5% threshold",
                "scope": "per-pane",
                "value": str(THRESHOLD_LINE),
                "z-order": "1",
            },
        )
    ET.SubElement(tbl, "rows").text = rows
    ET.SubElement(tbl, "cols").text = cols
    return ws


def _worksheets() -> list[ET.Element]:
    workers = TABLE_BY_KEY["workers"]
    quart = TABLE_BY_KEY["quartiles"]
    deco = TABLE_BY_KEY["decomposition"]
    ind = TABLE_BY_KEY["indicators"]

    def decomposition_filter(view):
        flt = ET.SubElement(
            view,
            "filter",
            {"class": "categorical", "column": f"[{_ds_name('decomposition')}].[variant]"},
        )
        ET.SubElement(
            flt,
            "groupfilter",
            {"function": "member", "level": "[variant]", "member": '"all_criteria"'},
        )

    sheets = [
        _worksheet(
            "Category Gaps",
            workers,
            ["category"],
            [("Mean Gap %", "User", "[usr:Mean Gap %:qk]")],
            _shelf(workers, "[usr:Mean Gap %:qk]"),
            _shelf(workers, "[none:category:nk]"),
            "Bar",
        ),
        _worksheet(
            "Quartile Bands",
            quart,
            ["quartile"],
            [("female_share", "Sum", "[sum:female_share:qk]")],
            _shelf(quart, "[sum:female_share:qk]"),
            _shelf(quart, "[none:quartile:nk]"),
            "Bar",
        ),
        _worksheet(
            "Explained vs Unexplained",
            deco,
            ["category", "component", "variant"],
            [("gap_pct", "Sum", "[sum:gap_pct:qk]")],
            _shelf(deco, "[sum:gap_pct:qk]"),
            f"({_shelf(deco, '[none:category:nk]')} * {_shelf(deco, '[none:component:nk]')})",
            "Bar",
            decomposition_filter,
        ),
        _worksheet(
            "Indicator Table",
            ind,
            ["indicator", "description"],
            [
                ("female", "Sum", "[sum:female:qk]"),
                ("male", "Sum", "[sum:male:qk]"),
                ("gap", "Sum", "[sum:gap:qk]"),
            ],
            f"({_shelf(ind, '[none:indicator:nk]')} * {_shelf(ind, '[none:description:nk]')})",
            f"({_shelf(ind, '[sum:female:qk]')} + {_shelf(ind, '[sum:male:qk]')} "
            f"+ {_shelf(ind, '[sum:gap:qk]')})",
            "Text",
        ),
    ]
    assert tuple(s.get("name") for s in sheets) == WORKSHEETS
    return sheets


def _dashboard() -> ET.Element:
    dash = ET.Element("dashboard", {"name": DASHBOARD})
    ET.SubElement(dash, "style")
    ET.SubElement(
        dash,
        "size",
        {"maxheight": "900", "maxwidth": "1400", "minheight": "900", "minwidth": "1400"},
    )
    zones = ET.SubElement(dash, "zones")
    root = ET.SubElement(
        zones,
        "zone",
        {"h": "100000", "id": "1", "type-v2": "layout-basic", "w": "100000", "x": "0", "y": "0"},
    )
    positions = [(0, 0), (50000, 0), (0, 50000), (50000, 50000)]
    for i, (sheet, (x, y)) in enumerate(zip(WORKSHEETS, positions, strict=True)):
        ET.SubElement(
            root,
            "zone",
            {"h": "50000", "id": str(i + 2), "name": sheet, "w": "50000", "x": str(x), "y": str(y)},
        )
    return dash


def build_twb(data_dir: str = "data") -> bytes:
    """Serialise the workbook; the output is deterministic."""
    wb = ET.Element(
        "workbook",
        {
            "original-version": WORKBOOK_VERSION,
            "source-platform": "win",
            "version": WORKBOOK_VERSION,
            "xmlns:user": "http://www.tableausoftware.com/xml/user",
        },
    )
    ET.SubElement(wb, "preferences")
    datasources = ET.SubElement(wb, "datasources")
    for table in TABLES:
        datasources.append(_datasource(table, data_dir))
    worksheets = ET.SubElement(wb, "worksheets")
    for sheet in _worksheets():
        worksheets.append(sheet)
    dashboards = ET.SubElement(wb, "dashboards")
    dashboards.append(_dashboard())
    windows = ET.SubElement(wb, "windows", {"source-height": "30"})
    for sheet in WORKSHEETS + (DASHBOARD,):
        w = ET.SubElement(
            windows,
            "window",
            {"class": "dashboard" if sheet == DASHBOARD else "worksheet", "name": sheet},
        )
        ET.SubElement(w, "cards")
    ET.indent(wb, space="  ")
    body = ET.tostring(wb, encoding="unicode")
    return ("<?xml version='1.0' encoding='utf-8' ?>\n\n" + body + "\n").encode("utf-8")
