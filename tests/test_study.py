import csv
import hashlib
import io
import json
import zipfile

import pandas as pd
import psycopg
import pyreadstat
import pytest

from sweepline import db, ingest, release
from sweepline.catalogue import DERIVED, RULES, SURVEY, VARS
from sweepline.ingest import Refused, pseudonym


def rows(blob):
    return list(csv.DictReader(io.StringIO(blob.decode())))


def text(table):
    buf = io.StringIO()
    w = csv.DictWriter(buf, table[0].keys())
    w.writeheader()
    w.writerows(table)
    return buf.getvalue().encode()


# ---------- the sample is the real file ----------
def test_sample_matches_the_public_file(sample, http):
    from sweepline.seed import source

    df = source()
    with db.work(sample.id) as c:
        got = c.execute('SELECT i.study_id, r.year, r.grade, r.ln_wage, r."union" FROM response r JOIN identity i USING (pid) ORDER BY 1, 2').fetchall()
    want = df[df.year < 88]
    assert len(got) == len(want) == 26262
    for g, w in zip(got, want.itertuples()):
        assert (g["study_id"], g["year"]) == (f"YW{int(w.idcode):05}", 1900 + w.year)
        assert g["ln_wage"] == w.ln_wage and (g["grade"] == w.grade or w.grade != w.grade) and (g["union"] == w.union or w.union != w.union)


# ---------- loading ----------
def test_planted_faults_are_found_and_nothing_else_is_blamed_on_them(sample):
    from sweepline.seed import deposit, source

    clean, faulty = rows(deposit(source(), 1988)), rows(sample.deposit(1988))
    assert len(faulty) == len(clean) + 1
    changed = {r["study_id"] for r, c in zip([r for i, r in enumerate(faulty) if i != 40], clean) if {**r, "interviewer_note": ""} != c}
    assert len(changed) == 5
    report = sample.load(sample.deposit(1988), "young_women_1988.csv")
    assert (report["repeats"], report["loaded"], report["new_people"]) == (1, 2272, 114)
    assert report["identity"] == ["name", "dob", "postcode"] and report["not_loaded"] == ["interviewer_note"]
    assert "phone" in report["identifiers"][0] and "email" in report["identifiers"][0]
    planted = {pseudonym(s) for s in changed}
    hit = {r: {f["pid"] for f in sample.open(r) if f["year"] == 1988} for r in ("limits", "fixed", "school", "experience", "age")}
    assert set().union(*hit.values()) == planted
    assert [len(hit[r]) for r in ("limits", "fixed", "school", "experience")] == [2, 1, 1, 1]


def test_a_clean_round_raises_none_of_the_planted_kinds(sample):
    from sweepline.seed import deposit, source

    sample.load(deposit(source(), 1988))
    assert all(r["open"] == 0 for r in sample.view["rules"] if r["id"] in ("limits", "fixed", "school", "experience", "age"))


@pytest.mark.parametrize("edit, says", [
    (lambda t: t[:2] + [{**t[1], "hours": "39"}], "appears twice with different answers"),
    (lambda t: [{**t[0], "hours": "forty"}], "should be a whole number"),
    (lambda t: [{**t[0], "ttl_exp": "nan"}], "should be a number"),
    (lambda t: [{**t[0], "dob": "31/05/1946"}], "should be a date"),
    (lambda t: [{**t[0], "year": "1987"}], "already loaded"),
    (lambda t: [t[0], {**t[1], "year": "1990"}], "more than one year"),
    (lambda t: [{**t[0], "study_id": ""}], "no study_id"),
    (lambda t: [{k: v for k, v in t[0].items() if k != "study_id"}], "needs a study_id"),
])  # fmt: skip
def test_bad_files_are_refused_and_change_nothing(sample, edit, says):
    before = sample.view["records"]
    assert says in sample.load(text(edit(rows(sample.deposit(1988))[:5])), expect=409)
    assert sample.get("view").json()["records"] == before


def test_unreadable_files(sample):
    assert "CSV, Stata" in sample.load(b"x", "notes.docx", 409)
    assert "could not be read" in sample.load(b"not stata", "round.dta", 409)
    assert "no records" in sample.load(b"study_id,year\n", expect=409)
    assert "has 1 values" in sample.load(b"study_id,year\nYW1\n", expect=409)
    assert "same name" in sample.load(b"study_id,year,year\nYW1,1988,1988\n", expect=409)
    sample.load(b"x" * (4096 * 1024 + 1), expect=413)


@pytest.mark.parametrize("kind", ["dta", "sav"])
def test_stata_and_spss_files_load_like_csv(blank, kind, tmp_path):
    t = pd.read_csv(io.BytesIO(blank.deposit(1970)), dtype={"study_id": str}).drop(columns="interviewer_note")
    path = tmp_path / f"r.{kind}"
    (pyreadstat.write_dta if kind == "dta" else pyreadstat.write_sav)(t, str(path))
    assert blank.load(path.read_bytes(), path.name)["loaded"] == len(t) == 1686
    with db.work(blank.id) as c:
        assert abs(c.execute("SELECT avg(ttl_exp) AS m FROM response").fetchone()["m"] - t.ttl_exp.mean()) < 1e-5


def test_unseen_study_from_nothing_to_release(blank):
    assert blank.view["records"] == 0 and "Load a round" in blank.post("releases", 409, note="Nothing yet")
    me = {"study_id": "X1", "name": "Ana", "dob": "1950-02-03", "birth_yr": "1950", "race": "3", "grade": "12", "hours": "38", "ln_wage": "1.5"}
    other = {**me, "study_id": "X2", "name": "Bea", "grade": ""}
    blank.load(text([{**me, "year": "1979", "age": "29"}, {**other, "year": "1979", "age": "29"}]))
    blank.load(text([{**me, "year": "1981", "age": "31", "grade": "11"}]))
    assert blank.open("school")[0]["detail"] == "grade fell from 12 to 11"
    blank.settle()
    assert blank.post("releases", note="First release") == 1
    z = zipfile.ZipFile(io.BytesIO(blank.get("releases/1/open.zip").content))
    o = pd.read_csv(io.BytesIO(z.read("data/open.csv")))
    assert len(o) == 3 and o[["south", "school", "ethnic2", "birth_band"]].isna().all().all()  # every group is tiny


def test_a_pending_round_can_be_removed_but_a_released_one_cannot(sample):
    people = sample.view["people"]
    sample.load(sample.deposit(1988))
    assert sample.view["people"] == people + 114
    r = sample.http.delete("/api/sweeps/1988?who=Tester", headers=sample.head)
    assert r.json()["view"]["people"] == people and r.json()["view"]["blockers"] == 0
    r = sample.http.delete("/api/sweeps/1987?who=Tester", headers=sample.head)
    assert r.status_code == 409 and "is in a release" in r.json()["detail"]


# ---------- identities ----------
def test_pseudonyms_are_keyed_letters_and_differ_by_purpose():
    many = {pseudonym(f"YW{n:05}") for n in range(20000)}
    assert len(many) == 20000 and all(p.isalpha() and len(p) == 12 for p in many)
    assert pseudonym("YW00001") == pseudonym("YW00001") != pseudonym("YW00001", "open")


def test_the_research_role_cannot_read_identities(sample):
    with db.work(sample.id, research=True) as c:
        assert c.execute("SELECT count(*) AS n FROM research").fetchone()["n"] == 26262
    for table in ("identity", "access_log"):
        with pytest.raises(psycopg.errors.Error) as err, db.work(sample.id, research=True) as c:
            c.execute(f'SELECT * FROM "w_{sample.id}_id".{table}')
        assert isinstance(err.value, psycopg.errors.InsufficientPrivilege)
    with pytest.raises(psycopg.errors.InsufficientPrivilege), db.work(sample.id, research=True) as c:
        c.execute("DELETE FROM response")


def test_access_request_holds_one_person_and_is_logged(sample):
    found = sample.get("identities", q="Ada").json()["people"]
    who = max(found, key=lambda p: p["interviews"])
    body = {"who": "Tester", "study_id": who["study_id"], "reason": "Letter received 4 January"}
    z = zipfile.ZipFile(io.BytesIO(sample.http.post("/api/access-requests", json=body, headers=sample.head).content))
    page, table = z.read("your_data.html").decode(), list(csv.reader(io.StringIO(z.read("your_data.csv").decode())))
    assert who["name"] in page and who["pid"] not in page and "ln_wage" not in page
    assert len(table[0]) == who["interviews"] + 1 and len(table) == len(VARS) + 1
    assert not any(p["name"] in page for p in found if p["name"] != who["name"])
    log = sample.get("access-log").json()
    assert "Letter received" in log[0]["purpose"] and "Searched" in log[1]["purpose"]
    assert "No participant" in sample.post("access-requests", 409, study_id="YW99999", reason="Testing this")
    assert sample.get("identities", q="'; DROP TABLE person; --").json()["people"] == []


# ---------- checks and corrections ----------
def test_every_check_is_described_and_runs(sample):
    assert len({r.id for r in RULES}) == len(RULES)
    for r in RULES:
        assert sample.get(f"findings/{r.id}", status="kept").json()["sql"] == r.sql
    kept = {r["id"]: r["kept"] for r in sample.view["rules"]}
    assert (kept["graduate"], kept["married"], kept["fast"]) == (322, 13, 17) and sample.view["blockers"] == 0


def test_a_correction_clears_its_finding_and_keeps_the_old_value(sample):
    sample.load(sample.deposit(1988))
    f = sample.open("school")[0]
    was = int(f["detail"].split()[3])
    assert "outside the dictionary" in sample.post("corrections", 409, pid=f["pid"], year=1988, variable="grade", value=40, reason="Typing error")
    assert "whole numbers" in sample.post("corrections", 409, pid=f["pid"], year=1988, variable="grade", value=12.5, reason="Typing error")
    assert "Derived" in sample.post("corrections", 409, pid=f["pid"], year=1988, variable="wage", value=5, reason="Typing error")
    sample.post("corrections", pid=f["pid"], year=1988, variable="grade", value=was, reason="Agency confirmed a keying error")
    assert sample.open("school") == []
    p = sample.get(f"people/{f['pid']}").json()
    assert p["corrections"][0]["old"] == was - 4 and p["rows"][-1]["grade"] == was
    assert "already the value" in sample.post("corrections", 409, pid=f["pid"], year=1988, variable="grade", value=was, reason="Typing error")


def test_decisions_survive_a_new_check_run(sample):
    sample.load(sample.deposit(1988))
    f = sample.open("limits")[0]
    sample.post("findings/keep", rule="limits", ids=[f["id"]], reason="Waiting for the agency")
    other = sample.open("limits")[0]
    sample.post("corrections", pid=other["pid"], year=1988, variable=other["detail"].split()[0], value=None, reason="No way to recover it")
    assert sample.open("limits") == []
    assert sample.get("findings/limits", status="kept").json()["rows"][0]["reason"] == "Waiting for the agency"
    assert "Nothing is open" in sample.post("findings/keep", 409, rule="limits", reason="Nothing left here")


# ---------- derived variables, worked out a second way in pandas ----------
def test_derived_variables_agree_with_an_independent_calculation(sample):
    with db.work(sample.id, research=True) as c:
        d = release.frame(c)
    g = d.groupby("pid")
    gap = g.year.diff()
    assert (d.gap.fillna(-1) == gap.fillna(-1)).all()
    assert (d.times_seen == g.cumcount() + 1).all()
    new = (d.tenure < gap).astype(float).where(gap.notna() & d.tenure.notna())
    assert (d.new_job.fillna(-1) == new.fillna(-1)).all()
    was = g["union"].shift()
    joined = ((was == 0) & (d["union"] == 1)).astype(float).where(was.notna() & d["union"].notna())
    assert (d.union_entry.fillna(-1) == joined.fillna(-1)).all() and joined.sum() > 500
    assert ((d.wage - 2.718281828459045**d.ln_wage).abs() < 0.00501).all()
    assert (d.marital[d.nev_mar == 1] == 1).all() and (d.marital[(d.nev_mar == 0) & (d.msp == 1)] == 2).all()


# ---------- releases ----------
def test_release_needs_decisions_then_reports_what_changed(sample):
    assert "Nothing has changed" in sample.post("releases", 409, note="Same again")
    sample.load(sample.deposit(1988))
    assert "still need a decision" in sample.post("releases", 409, note="Too early")
    f = sample.open("school")[0]
    sample.post("corrections", pid=f["pid"], year=1988, variable="grade", value=12, reason="Agency confirmed a keying error")
    old = sample.get(f"people/{f['pid']}").json()["rows"][0]
    sample.post("corrections", pid=f["pid"], year=old["year"], variable="hours", value=33 if old["hours"] != 33 else 34, reason="Found on the paper form")
    sample.settle()
    assert sample.post("releases", note="Adds 1988") == 2
    m = sample.view["releases"][0]["manifest"]
    assert m["changes"] == {"first": False, "records_added": 2272, "records_removed": 0, "years_added": [1988], "values": {"hours": 1}}
    assert sample.view["pending"] == []


def test_release_one_holds_what_it_says(sample):
    seen = {}
    for edition in ("controlled", "open"):
        z = zipfile.ZipFile(io.BytesIO(sample.get(f"releases/1/{edition}.zip").content))
        m = json.loads(z.read("manifest.json"))
        assert all(hashlib.sha256(z.read(n)).hexdigest() == h for n, h in m["sha256"].items())
        t = pd.read_csv(io.BytesIO(z.read(f"data/{edition}.csv")))
        s = pd.read_stata(io.BytesIO(z.read(f"data/{edition}.dta")), convert_categoricals=False)
        assert list(t) == list(s) and len(t) == len(s) == 26262
        for v in t.columns[2:]:
            assert ((t[v] - s[v]).abs().fillna(0) < 1e-9).all() and (t[v].isna() == s[v].isna()).all()
        with pd.read_stata(io.BytesIO(z.read(f"data/{edition}.dta")), iterator=True) as r:
            assert r.variable_labels()["marital"] == "Marital status" and r.value_labels()["marital"][1] == "Never married"
        d = list(csv.DictReader(io.StringIO(z.read("docs/data_dictionary.csv").decode())))
        assert [x["variable"] for x in d] == list(t)[2:]
        assert all(int(x["answered"]) == t[x["variable"]].notna().sum() for x in d)
        everything = b"".join(z.read(n) for n in z.namelist())
        for secret in (b"ZZ", b"YW0", b"Merriton", b"interviewer_note"):
            assert secret not in everything.replace(b"ZZZ", b"")
        guide = z.read("docs/user_guide.html").decode()
        assert "Use one education question" in guide and "No answers to union" in guide
        seen[edition] = t
    assert not {"birth_yr", "age", "grade", "c_city", "race", "ln_wage"} & set(seen["open"])
    assert not set(seen["open"].pid) & set(seen["controlled"].pid) and seen["open"].pid.nunique() == seen["controlled"].pid.nunique()
    assert seen["open"].hours_top.max() == 60


def test_ddi_is_valid_codebook(sample):
    from xml.etree import ElementTree as ET

    z = zipfile.ZipFile(io.BytesIO(sample.get("releases/1/controlled.zip").content))
    root, ns = ET.fromstring(z.read("docs/ddi_codebook.xml")), {"d": "ddi:codebook:2_5"}
    names = [v.get("name") for v in root.iterfind(".//d:var", ns)]
    assert names == ["pid", "year", *(v.name for v in SURVEY + DERIVED)]
    union = root.find(".//d:var[@name='union']", ns)
    assert sum(int(x.text) for x in union.iterfind("d:catgry/d:catStat", ns)) == int(union.find("d:sumStat[@type='vald']", ns).text)


def test_the_same_data_gives_the_same_bytes(sample):
    with db.work(sample.id, research=True) as c:
        a, b = release.build(c, 1, None)[1], release.build(c, 1, None)[1]
    assert a == b
    assert hashlib.sha256(a["open"]).hexdigest() == sample.view["releases"][0]["manifest"]["files"]["open"]["sha256"]


def test_open_file_leaves_nobody_in_a_small_group(sample):
    d = sample.get("disclosure").json()
    assert d["controlled"]["unique"] > 4000 and d["open"]["small"] == d["open"]["unique"] == 0
    z = zipfile.ZipFile(io.BytesIO(sample.get("releases/1/open.zip").content))
    t = pd.read_csv(io.BytesIO(z.read("data/open.csv")))
    n = t.groupby(["year", *release.OPEN_TRAITS], dropna=False).pid.transform("size")
    assert t[n < release.K][release.OPEN_TRAITS].isna().all().all()  # anyone still alone has every trait withheld
    assert t[release.OPEN_TRAITS].notna().all(axis=1).mean() > 0.99  # and nearly all records keep all four


# ---------- exploring, and staying apart ----------
def test_variable_page_counts(sample):
    u = sample.get("variables/union").json()
    by = {s["year"]: s["counts"] for s in u["stats"]}
    assert by[1975] == {"missing": 2141} and sum(by[1987].values()) == 2164
    h = sample.get("variables/hours").json()["stats"][0]
    assert h["low"] >= 1 and h["q"][0] <= h["q"][1] <= h["q"][2]
    assert "does not exist" in sample.get('variables/x"; --', 409).text
    assert "No record" in sample.get("people/nobody", 409).text
    assert set(sample.get("dictionary").json()) == set(VARS)


def test_workspaces_do_not_touch_each_other_and_old_ones_go(http, sample):
    from conftest import Study

    from sweepline import service
    from sweepline.config import settings

    other = Study(http, "sample")
    other.load(other.deposit(1988))
    assert sample.get("view").json()["pending"] == []
    keep, settings.max_workspaces = settings.max_workspaces, 2
    try:
        third = Study(http, "blank")
        assert http.get("/api/view", headers=other.head).status_code == 404 and not service.folder(other.id).exists()
        assert http.get("/api/view", headers=third.head).status_code == 200
    finally:
        settings.max_workspaces = keep
    for bad in ("seed", "../x", "W_", "a" * 24 + '"'):
        assert http.get("/api/view", headers={"X-Workspace": bad}).status_code in (400, 404)
    assert http.get("/api/releases/1/open.zip", headers={"X-Workspace": "../seed"}).status_code == 404


def test_pages_and_health(http):
    assert http.get("/api/health").json()["ok"] and "SweepLine" in http.get("/").text
    assert http.get("/api/deposits").json()[-1] == 1988 and http.get("/api/deposits/1999.csv").status_code == 404


def test_source_is_checked(monkeypatch, tmp_path):
    from sweepline import seed
    from sweepline.config import settings

    monkeypatch.setattr(settings, "data", tmp_path)
    (tmp_path / "nlswork.dta").write_bytes(b"something else")
    with pytest.raises(RuntimeError):
        seed.source()
    assert ingest.number("", True, "x") is None
    with pytest.raises(Refused):
        ingest.number("1.5", True, "x")
