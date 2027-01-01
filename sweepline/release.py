"""Turns the research view into two files for a data archive: a controlled file and a coarser open one.

Everything here runs as the role that cannot read identities. The same data always gives the same bytes.
"""

import csv
import hashlib
import io
import json
import zipfile
from datetime import datetime
from html import escape
from pathlib import Path
from xml.etree import ElementTree as ET

import pandas as pd

from .catalogue import BEFORE, DERIVED, RULE, RULES, SURVEY, VARS, Var
from .ingest import pseudonym

K = 5  # the smallest group a record may sit in
TRAITS = ["birth_yr", "race", "grade", "south", "c_city", "not_smsa"]
OPEN_TRAITS = ["birth_band", "ethnic2", "school", "south"]
EDITIONS = {"controlled": "Controlled file", "open": "Open file"}
STAMP = datetime(2000, 1, 1)

OPEN_VARS = [
    Var("birth_band", "Year of birth, grouped", "Person", codes={1: "1941 to 1945", 2: "1946 to 1950", 3: "1951 to 1954"}),
    Var("ethnic2", "Ethnic group, two groups", "Person", codes={1: "White", 2: "Black or other"}),
    Var("school", "Schooling completed, grouped", "Education",
        codes={1: "Under 12 years", 2: "12 years", 3: "13 to 15 years", 4: "16 years or more"}),
    Var("hours_top", "Usual hours worked a week, 60 means 60 or more", "Work", 1, 60),
    Var("wage_top", "Hourly wage, constant dollars, highest 0.5% set to one value", "Pay", 1, 1100, decimals=2),
]  # fmt: skip
OPEN_KEEP = ["marital", "south", "ind_code", "occ_code", "union", "gap", "times_seen", "new_job", "union_entry", "wks_ue", "wks_work"]


def frame(c) -> pd.DataFrame:
    cur = c.execute("SELECT * FROM research ORDER BY pid, year")
    cols = [d.name for d in cur.description]
    rows = cur.fetchall()
    df = pd.DataFrame({k: [r[k] for r in rows] for k in cols})
    for k in cols[2:]:
        df[k] = pd.to_numeric(df[k]).astype("float64")
    return df


def group_sizes(df, traits):
    return df.groupby(["year", *traits], dropna=False)["pid"].transform("size")


def risk(df, traits) -> dict:
    if df.empty:
        return {"traits": traits, "records": 0, "unique": 0, "small": 0}
    n = group_sizes(df, traits).where(df[traits].notna().any(axis=1))  # with every trait withheld there is nothing to match on
    return {"traits": traits, "records": len(df), "unique": int((n == 1).sum()), "small": int((n < K).sum())}


def controlled(df) -> tuple[pd.DataFrame, list[Var], dict]:
    return df, [*SURVEY, *DERIVED], risk(df, TRAITS) | {"withheld": {}}


def opened(df) -> tuple[pd.DataFrame, list[Var], dict]:
    """Fewer details. Then any record still in a group smaller than K loses one trait after another until it is not."""
    o = pd.DataFrame({"pid": [pseudonym(p, "open") for p in df.pid], "year": df.year})
    o["birth_band"] = pd.cut(df.birth_yr, [1940, 1945, 1950, 1954], labels=False) + 1.0
    o["ethnic2"] = df.race.map({1: 1.0, 2: 2.0, 3: 2.0})
    o["school"] = pd.cut(df.grade, [-1, 11, 12, 15, 99], labels=False) + 1.0
    o["hours_top"] = df.hours.clip(upper=60)
    o["wage_top"] = df.wage.clip(upper=round(df.wage.quantile(0.995), 2)) if len(df) else df.wage
    for k in OPEN_KEEP:
        o[k] = df[k]
    withheld = {}
    for k in ("south", "school", "ethnic2", "birth_band"):
        if len(o):
            low = (group_sizes(o, OPEN_TRAITS) < K) & o[k].notna()
            o.loc[low, k] = float("nan")
            withheld[k] = int(low.sum())
    o = o.sort_values(["pid", "year"], ignore_index=True)
    variables = OPEN_VARS + [VARS[k] for k in OPEN_KEEP]
    return o[["pid", "year", *(v.name for v in variables)]], variables, risk(o, OPEN_TRAITS) | {"withheld": withheld}


MAKE = {"controlled": controlled, "open": opened}


def to_csv(df, variables) -> bytes:
    out = df.copy()
    for v in variables:
        out[v.name] = [("" if x != x else f"{x:.{v.decimals}f}") for x in df[v.name]]
    return out.to_csv(index=False, lineterminator="\n").encode()


def to_stata(df, variables) -> bytes:
    buf = io.BytesIO()
    df.to_stata(
        buf,
        write_index=False,
        version=118,
        time_stamp=STAMP,
        data_label="Longitudinal research file",
        variable_labels={"pid": "Research identifier", "year": "Interview year"} | {v.name: v.label[:80] for v in variables},
        value_labels={v.name: v.codes for v in variables if v.codes},
    )
    return buf.getvalue()


def dictionary(df, variables) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["variable", "label", "topic", "kind", "values", "answered", "missing", "years_answered", "how_derived"])
    for v in variables:
        has = df[v.name].notna()
        span = "; ".join(f"{k} = {t}" for k, t in v.codes.items()) or f"{v.low:g} to {v.high:g}"
        kind = "derived" if v.sql else "grouped" if v in OPEN_VARS else "survey"
        w.writerow([v.name, v.label, v.topic, kind, span, int(has.sum()), int((~has).sum()), " ".join(map(str, sorted(df.year[has].unique()))), v.why])
    return buf.getvalue().encode()


def ddi(df, variables, title) -> bytes:
    """DDI Codebook 2.5, the metadata layout that data archives exchange."""
    ns = "ddi:codebook:2_5"
    ET.register_namespace("", ns)

    def el(parent, tag, text=None, **attrs):
        e = ET.SubElement(parent, f"{{{ns}}}{tag}", attrs)
        e.text = text
        return e

    root = ET.Element(f"{{{ns}}}codeBook", {"version": "2.5"})
    study = el(root, "stdyDscr")
    el(el(el(study, "citation"), "titlStmt"), "titl", title)
    about = el(el(study, "stdyInfo"), "sumDscr")
    for y, event in ((df.year.min(), "start"), (df.year.max(), "end")):
        el(about, "collDate", str(y), date=str(y), event=event)
    dims = el(el(el(root, "fileDscr", ID="F1"), "fileTxt"), "dimensns")
    el(dims, "caseQnty", str(len(df)))
    el(dims, "varQnty", str(len(variables) + 2))
    data = el(root, "dataDscr")
    for topic in dict.fromkeys(v.topic for v in variables):
        g = el(data, "varGrp", ID="G_" + topic, var=" ".join("V_" + v.name for v in variables if v.topic == topic))
        el(g, "labl", topic)
    for name, label in (("pid", "Research identifier"), ("year", "Interview year")):
        el(el(data, "var", ID="V_" + name, name=name, files="F1"), "labl", label)
    for v in variables:
        x = df[v.name]
        e = el(data, "var", ID="V_" + v.name, name=v.name, files="F1", intrvl="discrete" if v.codes else "contin", dcml=str(v.decimals))
        el(e, "labl", v.label)
        if not v.codes:
            el(el(e, "valrng"), "range", min=f"{v.low:g}", max=f"{v.high:g}")
        el(e, "sumStat", str(int(x.notna().sum())), type="vald")
        el(e, "sumStat", str(int(x.isna().sum())), type="invd")
        for code, text in v.codes.items():
            cat = el(e, "catgry")
            el(cat, "catValu", str(code))
            el(cat, "labl", text)
            el(cat, "catStat", str(int((x == code).sum())), type="freq")
        if v.why:
            el(e, "derivation").append(_text(ns, "drvdesc", v.why))
        el(e, "varFormat", type="numeric", schema="other")
    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _text(ns, tag, text):
    e = ET.Element(f"{{{ns}}}{tag}")
    e.text = text
    return e


def compare(old: pd.DataFrame | None, new: pd.DataFrame) -> dict:
    """What a user of the last release would find different in this one."""
    if old is None:
        return {"first": True, "records_added": len(new), "records_removed": 0, "years_added": sorted(map(int, new.year.unique())), "values": {}}
    a, b = old.set_index(["pid", "year"]), new.set_index(["pid", "year"])
    both = a.index.intersection(b.index)
    values = {}
    for k in a.columns.intersection(b.columns):
        places = VARS[k].decimals
        x, y = a.loc[both, k].round(places), b.loc[both, k].round(places)
        n = int((~((x == y) | (x.isna() & y.isna()))).sum())
        if n:
            values[k] = n
    return {
        "first": False, "records_added": len(b.index.difference(a.index)), "records_removed": len(a.index.difference(b.index)),
        "years_added": sorted(map(int, set(new.year) - set(old.year))), "values": values,
    }  # fmt: skip


def read_back(path: Path) -> pd.DataFrame:
    with zipfile.ZipFile(path) as z:
        return pd.read_csv(io.BytesIO(z.read("data/controlled.csv")), dtype={"pid": str})


def _list(items):
    return "<ul>" + "".join(f"<li>{escape(i)}</li>" for i in items) + "</ul>"


def guide(number, edition, df, variables, stats, notes, changes) -> bytes:
    years = ", ".join(map(str, sorted(df.year.unique())))
    never = [f"{v.name}: no answers in " + ", ".join(str(y) for y, g in df.groupby("year") if g[v.name].isna().all())
             for v in variables if any(g[v.name].isna().all() for _, g in df.groupby("year")) and v.name not in ("gap", "new_job", "union_entry")]  # fmt: skip
    kept = [f"{RULE[n['rule']].title}: {n['n']:,} record{'s' if n['n'] != 1 else ''} kept as deposited. {n['reason']}" for n in notes["kept"]]
    period = [f"{n['year']}: {n['detail']}" for n in notes["open"]]
    derived = "".join(f"<tr><th scope=row>{v.name}<td>{escape(v.label)}<td>{escape(v.why)}" for v in variables if v.sql)
    safe = (
        "<p>Birth year, ethnic group and schooling are grouped. Age, city and metropolitan area are left out. Hours are capped at 60 and the "
        f"highest 0.5% of wages share one value. Any record still in a group smaller than {K} lost one trait after another until it was not: "
        f"{', '.join(f'{k} for {n:,}' for k, n in stats['withheld'].items())}.</p>"
        f"<p>{stats['small']:,} records are left in a group smaller than {K}, judged within one year on {', '.join(stats['traits'])}. This looks at one interview at a time. "
        "A person followed for many years can still be distinctive, so a full review would also look at whole histories.</p>"
        if edition == "open"
        else f"<p>Names, dates of birth, postcodes and free text are not in this file. It still holds fine detail: {stats['unique']:,} of {stats['records']:,} "
        f"records are the only one of their kind in their year on {', '.join(stats['traits'])}. Share it only under controlled access.</p>"
    )
    diff = ["First release."] if changes["first"] else [
        f"{changes['records_added']:,} records added" + (f" ({', '.join(map(str, changes['years_added']))})" if changes["years_added"] else ""),
        f"{changes['records_removed']:,} records removed",
        *[f"{k}: {n:,} value{'s' if n != 1 else ''} changed in earlier records" for k, n in changes["values"].items()],
    ]  # fmt: skip
    return f"""<!doctype html><html lang=en><meta charset=utf-8><title>User guide, release {number}, {EDITIONS[edition].lower()}</title>
<style>body{{font:16px/1.55 system-ui,sans-serif;max-width:46rem;margin:2rem auto;padding:0 1rem;color:#1b2430}}table{{border-collapse:collapse}}td,th{{text-align:left;vertical-align:top;padding:.35rem .8rem .35rem 0;border-bottom:1px solid #ccd}}</style>
<h1>User guide: release {number}, {EDITIONS[edition].lower()}</h1>
<p>{len(df):,} interviews with {df.pid.nunique():,} women, one row for each interview. Years: {years}.</p>
<p>Source: a public extract of the National Longitudinal Survey of Young Women (US), distributed by Stata Press. Names, dates of birth and postcodes in this demonstration are invented and are never in a release.</p>
<h2>What changed</h2>{_list(diff)}
<h2>Before you use it</h2>{_list(kept + period + never) if kept or period or never else "<p>No cautions.</p>"}
<h2>Protecting people</h2>{safe}
<h2>Derived variables</h2><table><tr><th scope=col>Name<th scope=col>Label<th scope=col>How{derived}</table>
<p>The SQL that made them is in syntax/derived.sql. Every variable is in docs/data_dictionary.csv.</p>""".encode()


def pack(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for name, body in files.items():
            z.writestr(zipfile.ZipInfo(name, (2000, 1, 1, 0, 0, 0)), body, zipfile.ZIP_DEFLATED)
    return buf.getvalue()


def notes(c) -> dict:
    must = {r.id for r in RULES if r.must}
    return {
        "kept": c.execute("SELECT rule, reason, count(*) AS n FROM finding WHERE status = 'kept' GROUP BY rule, reason ORDER BY rule, n DESC").fetchall(),
        "open": [
            r
            for r in c.execute("SELECT rule, year, detail FROM finding WHERE status <> 'cleared' AND pid IS NULL ORDER BY rule, year")
            if r["rule"] not in must
        ],
    }


def build(c, number: int, previous: Path | None) -> tuple[dict, dict[str, bytes]]:
    """Returns the manifest and one zip for each edition."""
    df, told = frame(c), notes(c)
    changes = compare(read_back(previous) if previous else None, df)
    derived = "\n\n".join(f"-- {v.name}: {v.label}. {v.why}\n{v.sql} AS {v.name}" for v in DERIVED)
    syntax = {
        "syntax/derived.sql": f"-- Columns of the research view. Window functions follow each person through the years.\n-- Previous value: {BEFORE.format('x')}\n\n{derived}\n".encode(),
        "syntax/checks.sql": "\n\n".join(f"-- {r.title}. {r.why}\n{r.sql};" for r in RULES).encode(),
    }
    manifest, zips = {"changes": changes, "files": {}}, {}
    for edition, make in MAKE.items():
        out, variables, stats = make(df)
        out = out.round({v.name: v.decimals for v in variables})  # so the CSV and Stata files hold the same values
        files = {
            f"data/{edition}.csv": to_csv(out, variables),
            f"data/{edition}.dta": to_stata(out, variables),
            "docs/user_guide.html": guide(number, edition, out, variables, stats, told, changes),
            "docs/data_dictionary.csv": dictionary(out, variables),
            "docs/ddi_codebook.xml": ddi(out, variables, f"Young Women, release {number}, {EDITIONS[edition].lower()}"),
            **syntax,
        }
        sums = {n: hashlib.sha256(b).hexdigest() for n, b in files.items()}
        files["manifest.json"] = json.dumps({"release": number, "edition": edition, "records": len(out), "sha256": sums}, indent=2).encode()
        zips[edition] = pack(files)
        manifest["files"][edition] = {
            "records": len(out),
            "people": int(out.pid.nunique()),
            "variables": len(variables),
            "risk": stats,
            "bytes": len(zips[edition]),
            "sha256": hashlib.sha256(zips[edition]).hexdigest(),
        }
    return manifest, zips
