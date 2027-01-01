"""What the screens need: the overview, one variable, one person, releases and access requests."""

import html
import io
import shutil
import threading
import zipfile
from pathlib import Path

from . import checks, db
from .catalogue import DERIVED, RULES, SURVEY, VARS
from .config import settings
from .ingest import Refused

building = threading.Semaphore(1)  # a release holds the whole file in memory, so one at a time


def folder(w: str) -> Path:
    return settings.data / "releases" / w


def start(kind: str) -> str:
    w, old = db.create(kind)
    for o in old:
        shutil.rmtree(folder(o), ignore_errors=True)
    if kind == "sample":
        shutil.copytree(folder("seed"), folder(w))
    return w


def view(w: str) -> dict:
    with db.work(w) as c:
        sweeps = c.execute("SELECT year, source, sha256, records, released, loaded_by, loaded_at, report FROM sweep ORDER BY year").fetchall()
        counts = ", ".join(f'count("{v}") AS "{v}"' for v in VARS)
        cover = c.execute(f"SELECT year, count(*) AS records, {counts} FROM research GROUP BY year ORDER BY year").fetchall()
        tally = {r.id: {"open": 0, "kept": 0} for r in RULES}
        for r in c.execute("SELECT rule, status, count(*) AS n FROM finding WHERE status <> 'cleared' GROUP BY rule, status"):
            tally[r["rule"]][r["status"]] = r["n"]
        releases = c.execute("SELECT * FROM release ORDER BY number DESC").fetchall()
        people = c.execute("SELECT count(*) AS n FROM person").fetchone()["n"]
        fixes = c.execute("SELECT * FROM correction ORDER BY id DESC LIMIT 50").fetchall()
        return {
            "sweeps": sweeps, "people": people, "records": sum(s["records"] for s in sweeps), "blockers": checks.blockers(c),
            "pending": [s["year"] for s in sweeps if not s["released"]],
            "unreleased_fixes": c.execute("SELECT count(*) AS n FROM correction WHERE made_at > coalesce((SELECT max(made_at) FROM release), '-infinity')").fetchone()["n"],
            "variables": [{"name": v.name, "label": v.label, "topic": v.topic, "derived": bool(v.sql), "answered": {r["year"]: round(r[v.name] / r["records"], 3) for r in cover}} for v in VARS.values()],
            "rules": [{"id": r.id, "title": r.title, "why": r.why, "must": r.must} | tally[r.id] for r in RULES],
            "corrections": fixes, "releases": releases,
            "history": c.execute("SELECT at, who, what FROM history ORDER BY id DESC LIMIT 40").fetchall(),
        }  # fmt: skip


def findings(w: str, rule: str, status: str, offset: int) -> dict:
    with db.work(w) as c:
        rows = c.execute(
            "SELECT id, pid, year, detail, status, reason, decided_by FROM finding WHERE rule = %s AND status = %s ORDER BY year DESC NULLS LAST, id LIMIT 50 OFFSET %s",
            (rule, status, offset),
        ).fetchall()
        sql = next((r.sql for r in RULES if r.id == rule), "")
        return {
            "rows": rows,
            "sql": sql,
            "total": c.execute("SELECT count(*) AS n FROM finding WHERE rule = %s AND status = %s", (rule, status)).fetchone()["n"],
        }


def person(w: str, pid: str) -> dict:
    with db.work(w, research=True) as c:
        rows = c.execute("SELECT * FROM research WHERE pid = %s ORDER BY year", (pid,)).fetchall()
        if not rows:
            raise Refused("No record has that research identifier.")
        return {
            "pid": pid, "rows": rows,
            "findings": c.execute("SELECT rule, year, detail, status, reason FROM finding WHERE pid = %s AND status <> 'cleared' ORDER BY year", (pid,)).fetchall(),
            "corrections": c.execute("SELECT year, variable, old, new, reason, made_by FROM correction WHERE pid = %s ORDER BY id", (pid,)).fetchall(),
        }  # fmt: skip


def variable(w: str, name: str) -> dict:
    v = VARS.get(name)
    if not v:
        raise Refused("That variable does not exist.")
    with db.work(w, research=True) as c:
        if v.codes:
            rows = c.execute(f'SELECT year, "{name}"::int AS code, count(*) AS n FROM research GROUP BY 1, 2 ORDER BY 1, 2').fetchall()
            years = {}
            for r in rows:
                years.setdefault(r["year"], {})[r["code"] if r["code"] is not None else "missing"] = r["n"]
            stats = [{"year": y, "counts": k} for y, k in years.items()]
        else:
            stats = c.execute(
                f"""SELECT year, count("{name}") AS n, count(*) - count("{name}") AS missing, min("{name}")::float8 AS low, max("{name}")::float8 AS high,
                percentile_cont(ARRAY[0.25, 0.5, 0.75]) WITHIN GROUP (ORDER BY "{name}") AS q FROM research GROUP BY year ORDER BY year"""
            ).fetchall()
    return {"name": name, "label": v.label, "topic": v.topic, "codes": v.codes, "low": v.low, "high": v.high, "sql": v.sql, "why": v.why, "stats": stats}


def disclosure(w: str) -> dict:
    from . import release as files

    with building, db.work(w, research=True) as c:
        df = files.frame(c)
        return {"k": files.K, "controlled": files.controlled(df)[2], "open": files.opened(df)[2]} if len(df) else {"k": files.K}


def release(w: str, note: str, who: str) -> int:
    from . import release as files

    with building, db.work(w) as c:
        c.execute("LOCK TABLE release, sweep, response, finding IN SHARE ROW EXCLUSIVE MODE")
        if not c.execute("SELECT 1 FROM sweep").fetchone():
            raise Refused("Load a round first.")
        if n := checks.blockers(c):
            raise Refused(f"{n:,} finding{'s' if n != 1 else ''} still need a decision.")
        last = c.execute("SELECT max(number) AS n FROM release").fetchone()["n"]
        if (
            last
            and not c.execute(
                "SELECT 1 WHERE EXISTS (SELECT 1 FROM sweep WHERE NOT released) OR EXISTS (SELECT 1 FROM correction WHERE made_at > (SELECT max(made_at) FROM release))"
            ).fetchone()
        ):
            raise Refused(f"Nothing has changed since release {last}.")
        number = (last or 0) + 1
        c.execute(f"SET LOCAL ROLE {db.ROLE}")
        manifest, zips = files.build(c, number, folder(w) / f"{last}-controlled.zip" if last else None)
        c.execute("RESET ROLE")
        folder(w).mkdir(parents=True, exist_ok=True)
        for edition, body in zips.items():
            (folder(w) / f"{number}-{edition}.zip").write_bytes(body)
        import json

        c.execute("INSERT INTO release (number, note, made_by, manifest) VALUES (%s, %s, %s, %s)", (number, note, who, json.dumps(manifest)))
        c.execute("UPDATE sweep SET released = true")
        db.log(c, who, f"Made release {number}: {manifest['files']['controlled']['records']:,} records")
        return number


def find_people(w: str, q: str, who: str) -> list[dict]:
    with db.work(w) as c:
        rows = c.execute(
            "SELECT i.study_id, i.pid, i.name, i.dob, count(r.year) AS interviews FROM identity i LEFT JOIN response r USING (pid) "
            "WHERE lower(i.name) LIKE %s OR i.study_id = upper(%s) GROUP BY i.study_id, i.pid, i.name, i.dob ORDER BY i.name, i.study_id LIMIT 20",
            (q.lower().replace("%", "").replace("_", "") + "%", q),
        ).fetchall()
        c.execute("INSERT INTO access_log (who, purpose) VALUES (%s, %s)", (who, f"Searched identities for “{q}”"))
        return rows


def access_log(w: str) -> list[dict]:
    with db.work(w) as c:
        return c.execute("SELECT at, who, pid, purpose FROM access_log ORDER BY id DESC LIMIT 30").fetchall()


def show(v, x) -> str:
    if x is None:
        return "No answer"
    return v.codes.get(int(x), f"{x:g}") if v.codes else f"{x:.2f}" if v.decimals else f"{x:g}"


def access_request(w: str, study_id: str, reason: str, who: str) -> bytes:
    """Everything held about one person, in words they can read."""
    with db.work(w) as c:
        who_is = c.execute("SELECT * FROM identity WHERE study_id = %s", (study_id,)).fetchone()
        if not who_is:
            raise Refused("No participant has that study number.")
        rows = c.execute("SELECT * FROM research WHERE pid = %s ORDER BY year", (who_is["pid"],)).fetchall()
        fixes = c.execute("SELECT * FROM correction WHERE pid = %s ORDER BY id", (who_is["pid"],)).fetchall()
        c.execute("INSERT INTO access_log (who, pid, purpose) VALUES (%s, %s, %s)", (who, who_is["pid"], f"Made a copy of one person's data. {reason}"))
    e = html.escape
    head = "".join(f"<th scope=col>{r['year']}" for r in rows)

    def block(title, variables):
        body = "".join(f"<tr><th scope=row>{e(v.label)}" + "".join(f"<td>{e(show(v, r[v.name]))}" for r in rows) for v in variables)
        return f"<h2>{title}</h2><div><table><tr><td>{head}{body}</table></div>"

    changed = "".join(
        f"<li>{f['year']}, {e(VARS[f['variable']].label)}: {e(show(VARS[f['variable']], f['old']))} became {e(show(VARS[f['variable']], f['new']))}. {e(f['reason'])}"
        for f in fixes
    )
    page = f"""<!doctype html><html lang=en><meta charset=utf-8><title>Your data</title>
<style>body{{font:16px/1.5 system-ui,sans-serif;margin:2rem;color:#1b2430}}div{{overflow-x:auto}}table{{border-collapse:collapse}}td,th{{text-align:left;padding:.3rem .8rem .3rem 0;border-bottom:1px solid #ccd;white-space:nowrap}}</style>
<h1>The data we hold about you</h1>
<p>Name: {e(who_is["name"] or "not held")}<br>Date of birth: {who_is["dob"] or "not held"}<br>Postcode: {e(who_is["postcode"] or "not held")}<br>Study number: {e(study_id)}</p>
<p>You took part in {len(rows)} interview{"s" if len(rows) != 1 else ""}. Your name, date of birth and postcode are kept apart from your answers. Researchers never see them.</p>
{block("Your answers", SURVEY)}{block("What we worked out from your answers", DERIVED)}
<h2>Corrections we made</h2>{f"<ul>{changed}</ul>" if changed else "<p>None.</p>"}"""
    table = io.StringIO()
    import csv

    out = csv.writer(table, lineterminator="\n")
    out.writerow(["question", *(r["year"] for r in rows)])
    for v in VARS.values():
        out.writerow([v.label, *(show(v, r[v.name]) for r in rows)])
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("your_data.html", page)
        z.writestr("your_data.csv", table.getvalue())
    return buf.getvalue()
