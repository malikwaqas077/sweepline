"""Builds the sample: real survey answers, invented identities, and a last round that arrives with known faults."""

import csv
import hashlib
import io
import random
import urllib.request

import pyreadstat

from . import checks, db, service
from .catalogue import SURVEY
from .config import settings
from .ingest import Refused, load

FIRST = "Ada Beryl Carol Doris Edith Flora Grace Hazel Irene Joan Kathleen Lorna Mabel Norma Olive Pearl Ruth Sylvia Thelma Vera Wanda Yvonne".split()
LAST = "Ashdown Barlow Cresswell Dunmore Eastgate Farrow Garside Holloway Ingham Jessop Kirkby Langdale Merriton Northcott Oakshott Pemberley Quarrington Ravenhill Stanhope Thornley Underhay Whitlock".split()
LAST_ROUND = 1988
# What was changed in the 1988 deposit. Used by the tests to confirm the checks find exactly these.
PLANTED = {
    "repeat": "One record appears twice",
    "fixed": "One birth year differs from the first interview",
    "school": "One person's schooling falls by four years",
    "experience": "One person's work experience falls to one year",
    "hours": "One person works 400 hours a week",
    "union": "One union answer is coded 9, which the dictionary does not allow",
    "note": "The interviewer's notes hold a phone number and an email address",
}


def source():
    """The public Stata file, downloaded once and checked."""
    path = settings.data / "nlswork.dta"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        # Stata Press refuses urllib's default client name, so this says what is asking.
        request = urllib.request.Request(settings.source_url, headers={"User-Agent": "sweepline"})
        with urllib.request.urlopen(request, timeout=60) as r:
            path.write_bytes(r.read())
    if hashlib.sha256(path.read_bytes()).hexdigest() != settings.source_sha256:
        path.unlink()
        raise RuntimeError("The source file is not the one this project was built on.")
    return pyreadstat.read_dta(str(path))[0].sort_values(["idcode", "year"], ignore_index=True)


def identity(idcode: int, birth_yr: int) -> dict:
    r = random.Random(idcode)
    return {
        "study_id": f"YW{idcode:05}",
        "name": f"{r.choice(FIRST)} {r.choice(LAST)}",
        "dob": f"19{birth_yr}-{r.randint(1, 12):02}-{r.randint(1, 28):02}",
        "postcode": f"ZZ{r.randint(1, 99)} {r.randint(1, 9)}ZZ",  # ZZ is not a real postcode area
    }


def deposit(df, year: int, faults=False) -> bytes:
    """One round as a survey agency might send it, identities included."""
    rows = []
    part = df[df.year == year - 1900]
    for r in part.to_dict("records"):
        out = identity(int(r["idcode"]), int(r["birth_yr"])) | {"year": year}
        for v in SURVEY:
            x = r[v.name] + 1900 if v.name == "birth_yr" else r[v.name]
            out[v.name] = "" if x != x else repr(float(x)) if v.decimals else int(x)
        rows.append(out | {"interviewer_note": ""})
    if faults:
        before = df[df.year < year - 1900].groupby("idcode").last()
        steady = [
            o
            for o in rows
            if (i := int(o["study_id"][2:])) in before.index and before.grade[i] >= 12 and before.ttl_exp[i] > 5 and o["union"] != "" and o["collgrad"] == 0
        ]
        a, b, c, d, e, f, g = steady[5:705:100]
        a["birth_yr"] += 3
        a["age"] -= 3
        b["grade"] = int(before.grade[int(b["study_id"][2:])]) - 4
        c["ttl_exp"], c["tenure"] = "1.0", "0.5"
        d["hours"] = 400
        e["union"] = 9
        f["interviewer_note"] = "Prefers evenings, call 01632 960123"
        g["interviewer_note"] = "Send the results to vera@example.com"
        rows.insert(40, dict(rows[39]))
    buf = io.StringIO()
    w = csv.DictWriter(buf, rows[0].keys(), lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue().encode()


REASONS = {
    "graduate": "Both answers are as given. Use one education question, not both.",
    "married": "Answers conflict between rounds. No other record shows which is right.",
    "fast": "Within rounding of interview dates, which the public file does not hold.",
}


def build():
    """Fills the seed workspace with every round up to 1987 and makes release 1."""
    df = source()
    (settings.data / "deposits").mkdir(exist_ok=True)
    years = [1900 + int(y) for y in sorted(df.year.unique())]
    for y in years:
        (settings.data / "deposits" / f"young_women_{y}.csv").write_bytes(deposit(df, y, faults=y == LAST_ROUND))
    who = "Sample data"
    with db.pool.connection() as c:
        db.drop(c, "seed")
        db.make(c, "seed")
        for y in years[:-1]:
            load(c, f"young_women_{y}.csv", (settings.data / "deposits" / f"young_women_{y}.csv").read_bytes(), who, released=True)
        checks.run(c)
        for rule, reason in REASONS.items():
            checks.keep(c, rule, None, reason, who)
        if n := checks.blockers(c):
            raise Refused(f"The sample has {n} findings nobody has decided on.")
    service.release("seed", "All rounds to 1987.", who)


def ready() -> bool:
    with db.pool.connection() as c:
        return bool(c.execute("SELECT to_regclass('w_seed.release') AS t").fetchone()["t"] and c.execute("SELECT 1 FROM w_seed.release").fetchone())


if __name__ == "__main__":
    db.prepare()
    build()
    print("Sample ready")
