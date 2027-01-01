"""Takes a deposited file apart: identities one way, research answers the other, anything doubtful into a report."""

import csv
import hashlib
import hmac
import io
import json
import re
import tempfile
from datetime import date
from pathlib import Path

from . import checks
from .catalogue import SURVEY
from .config import settings
from .db import log

IDENTITY = ("name", "dob", "postcode")
NAMES = re.compile(r"(^|_)(name|dob|birth_?date|address|post_?code|phone|mobile|telephone|email|nhs|nhs_?number|nino)($|_)", re.I)
PATTERNS = {
    "an email address": re.compile(r"[\w.+-]+@[\w-]+\.\w+"),
    "a UK phone number": re.compile(r"(?<!\d)(?:\+44 ?|0)\d(?:[ -]?\d){8,9}(?!\d)"),
    "a full postcode": re.compile(r"\b[A-Z]{1,2}\d[A-Z\d]? ?\d[A-Z]{2}\b", re.I),
}
LETTERS = str.maketrans("0123456789", "ghijklmnop")


class Refused(ValueError):
    """Something the user can put right. The message is shown as it is."""


def key() -> bytes:
    path = settings.data / "pseudonym.key"
    if not path.exists():
        import secrets

        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(0o600)
        path.write_bytes(secrets.token_bytes(32))
    return path.read_bytes()


def pseudonym(study_id: str, purpose="research") -> str:
    """Keyed, so nobody can rebuild it from the study number. Letters only, so it is never mistaken for a phone number."""
    return hmac.new(key(), f"{purpose}:{study_id}".encode(), hashlib.sha256).hexdigest()[:12].translate(LETTERS)


def read(name: str, blob: bytes) -> list[dict]:
    """CSV, Stata or SPSS, as rows of text."""
    kind = Path(name).suffix.lower()
    if kind == ".csv":
        try:
            lines = csv.reader(io.StringIO(blob.decode("utf-8-sig")))
            head = [h.strip() for h in next(lines)]
            rows = [r for r in lines if any(v.strip() for v in r)]
        except (UnicodeDecodeError, csv.Error, StopIteration) as err:
            raise Refused("This is not a readable CSV file.") from err
        for n, r in enumerate(rows, 2):
            if len(r) != len(head):
                raise Refused(f"Row {n} has {len(r)} values but the header has {len(head)}.")
    elif kind in (".dta", ".sav"):
        import pyreadstat

        with tempfile.NamedTemporaryFile(suffix=kind) as f:
            f.write(blob)
            f.flush()
            try:
                frame, _ = (pyreadstat.read_dta if kind == ".dta" else pyreadstat.read_sav)(f.name)
            except Exception as err:
                raise Refused(f"This {kind} file could not be read.") from err
        head = list(frame.columns)
        rows = [["" if v is None or v != v else str(v) for v in r] for r in frame.itertuples(index=False)]
    else:
        raise Refused("Please use a CSV, Stata (.dta) or SPSS (.sav) file.")
    if len(set(head)) != len(head):
        raise Refused("Two columns have the same name.")
    if not rows:
        raise Refused("The file has a header but no records.")
    for need in ("study_id", "year"):
        if need not in head:
            raise Refused(f"The file needs a {need} column.")
    return [dict(zip(head, (v.strip() for v in r))) for r in rows]


def number(text: str, whole: bool, where: str):
    if text == "":
        return None
    try:
        x = float(text)
        if x != x or abs(x) > 1e9 or (whole and x != int(x)):
            raise ValueError
        return int(x) if whole else x
    except ValueError as err:
        raise Refused(f"{where} should be a {'whole number' if whole else 'number'}. Found: {text[:30]}") from err


def day(text: str, where: str) -> date | None:
    try:
        return date.fromisoformat(text) if text else None
    except ValueError as err:
        raise Refused(f"{where} should be a date like 1946-05-31.") from err


def load(c, name: str, blob: bytes, who: str, released=False) -> dict:
    rows = read(name, blob)
    years = {r["year"] for r in rows}
    if len(years) > 1:
        raise Refused("The file holds more than one year. Load one round at a time.")
    year = number(years.pop(), True, "Year")
    if year is None or not 1900 < year < 2100:
        raise Refused("Year should have four digits.")
    if c.execute("SELECT 1 FROM sweep WHERE year = %s", (year,)).fetchone():
        raise Refused(f"{year} is already loaded. Remove it first if this file replaces it.")

    seen, unique, repeats = {}, [], 0
    for n, r in enumerate(rows, 2):
        sid = r["study_id"]
        if not sid:
            raise Refused(f"Row {n} has no study_id.")
        if sid in seen:
            if seen[sid] != r:
                raise Refused(f"{sid} appears twice with different answers. Ask the depositor which row is right.")
            repeats += 1
            continue
        seen[sid] = r
        unique.append((n, r))

    head, known = list(rows[0]), {v.name for v in SURVEY}
    extra = [h for h in head if h not in known and h not in ("study_id", "year", *IDENTITY)]
    hits = []
    for h in [*extra, *(v for v in known if v in head)]:
        why = {w for _, r in unique for w, p in PATTERNS.items() if p.search(r[h])} if h in extra else set()
        if why:
            hits.append(f"{h} contains {' and '.join(sorted(why))}")
        elif h in extra and NAMES.search(h):
            hits.append(f"{h} looks like an identifier, by its name")

    people, answers = [], []
    for n, r in unique:
        pid = pseudonym(r["study_id"])
        people.append((r["study_id"], pid, r.get("name") or None, day(r.get("dob", ""), f"Row {n}, dob"), r.get("postcode") or None))
        answers.append((pid, year, *(number(r.get(v.name, ""), not v.decimals, f"Row {n}, {v.name}") for v in SURVEY)))

    digest = hashlib.sha256(blob).hexdigest()
    before = c.execute("SELECT count(*) AS n FROM person").fetchone()["n"]
    c.execute("CREATE TEMP TABLE new_id (LIKE identity) ON COMMIT DROP; CREATE TEMP TABLE new_answer (LIKE response) ON COMMIT DROP")
    with c.cursor().copy("COPY new_id FROM STDIN") as copy:
        for p in people:
            copy.write_row(p)
    with c.cursor().copy("COPY new_answer FROM STDIN") as copy:
        for a in answers:
            copy.write_row(a)
    report = {
        "file": name, "rows": len(rows), "loaded": len(unique), "repeats": repeats,
        "identity": [h for h in IDENTITY if h in head], "not_loaded": extra, "identifiers": hits,
        "absent": [v.name for v in SURVEY if v.name not in head],
    }  # fmt: skip
    c.execute(
        "INSERT INTO sweep (year, source, sha256, records, released, loaded_by, report) VALUES (%s, %s, %s, %s, %s, %s, %s)",
        (year, name, digest, len(unique), released, who, json.dumps(report)),
    )
    c.execute(
        """INSERT INTO identity SELECT * FROM new_id ON CONFLICT (study_id) DO UPDATE
        SET name = coalesce(excluded.name, identity.name), dob = coalesce(excluded.dob, identity.dob), postcode = coalesce(excluded.postcode, identity.postcode);
        INSERT INTO person SELECT pid, birth_yr, race, year FROM new_answer ON CONFLICT DO NOTHING;
        INSERT INTO response SELECT * FROM new_answer;
        DROP TABLE new_id, new_answer"""
    )
    report["new_people"] = c.execute("SELECT count(*) AS n FROM person").fetchone()["n"] - before
    c.execute("UPDATE sweep SET report = %s WHERE year = %s", (json.dumps(report), year))
    log(c, who, f"Loaded {year} from {name}: {len(unique):,} records. SHA-256 {digest[:12]}")
    if not released:
        report["found"] = checks.run(c)
    return report | {"year": year}


def remove(c, year: int, who: str):
    row = c.execute("SELECT released FROM sweep WHERE year = %s", (year,)).fetchone()
    if not row:
        raise Refused(f"{year} is not loaded.")
    if row["released"]:
        raise Refused(f"{year} is in a release, so it stays. Corrections go into the next release.")
    c.execute("DELETE FROM sweep WHERE year = %s", (year,))
    c.execute("DELETE FROM finding WHERE year = %s", (year,))
    c.execute("DELETE FROM person p WHERE NOT EXISTS (SELECT 1 FROM response r WHERE r.pid = p.pid)")
    c.execute("DELETE FROM identity i WHERE NOT EXISTS (SELECT 1 FROM person p WHERE p.pid = i.pid)")
    checks.run(c)
    log(c, who, f"Removed {year}")
