import os
import shutil

import psycopg
import pytest

from sweepline.config import ROOT, settings

TEST_DB = os.environ.get("TEST_DATABASE", settings.database)


@pytest.fixture(scope="session")
def http(tmp_path_factory):
    """The whole application on its own empty database, with the sample built from the public file."""
    name = "sweepline_test_" + os.environ.get("PYTEST_XDIST_WORKER", "main")
    with psycopg.connect(TEST_DB, autocommit=True) as c:
        c.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
        c.execute(f"CREATE DATABASE {name}")
    settings.database = TEST_DB.rsplit("/", 1)[0] + "/" + name
    settings.data = tmp_path_factory.mktemp("data")
    if (ROOT / "data" / "nlswork.dta").exists():
        shutil.copy(ROOT / "data" / "nlswork.dta", settings.data)
    from fastapi.testclient import TestClient

    from sweepline import db
    from sweepline.api import app

    db.pool.conninfo = settings.database
    with TestClient(app) as client:
        yield client


class Study:
    def __init__(self, http, kind):
        r = http.post("/api/workspaces", json={"kind": kind}).json()
        self.http, self.id, self.head, self.view = http, r["id"], {"X-Workspace": r["id"]}, r["view"]

    def get(self, path, expect=200, **params):
        r = self.http.get(f"/api/{path}", params=params, headers=self.head)
        assert r.status_code == expect, r.text
        return r

    def post(self, path, expect=200, **body):
        r = self.http.post(f"/api/{path}", json={"who": "Tester"} | body, headers=self.head)
        assert r.status_code == expect, r.text
        if expect != 200:
            return r.json()["detail"]
        if "view" in (out := r.json()):
            self.view = out["view"]
        return out["result"]

    def load(self, blob, name="round.csv", expect=200):
        r = self.http.post("/api/sweeps?who=Tester", files={"file": (name, blob)}, headers=self.head)
        assert r.status_code == expect, r.text
        if expect != 200:
            return r.json()["detail"]
        self.view = r.json()["view"]
        return r.json()["result"]

    def deposit(self, year):
        return self.get(f"deposits/{year}.csv").content

    def open(self, rule):
        return self.get(f"findings/{rule}").json()["rows"]

    def settle(self):
        for r in self.view["rules"]:
            if r["must"] and r["open"]:
                self.post("findings/keep", rule=r["id"], reason="Agreed with the survey team")


@pytest.fixture
def sample(http):
    return Study(http, "sample")


@pytest.fixture
def blank(http):
    return Study(http, "blank")
