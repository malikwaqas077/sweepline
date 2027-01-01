"""One PostgreSQL database. Each visitor works in a copy of the sample, in two schemas:
the research tables, and the identities, which the research role has no right to read."""

import re
import secrets
from contextlib import contextmanager

from psycopg import sql
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .catalogue import DERIVED, SURVEY
from .config import settings

ROLE = "sweepline_research"
TABLES = ("sweep", "person", "response", "finding", "correction", "release", "history")
PRIVATE = ("identity", "access_log")

_columns = ",\n  ".join(f'"{v.name}" {"float8" if v.decimals else "integer"}' for v in SURVEY)
_derived = ",\n  ".join(f'{v.sql} AS "{v.name}"' for v in DERIVED)
SCHEMA = f"""
CREATE TABLE sweep (year integer PRIMARY KEY, source text NOT NULL, sha256 text NOT NULL, records integer NOT NULL,
  released boolean NOT NULL DEFAULT false, loaded_by text NOT NULL, loaded_at timestamptz NOT NULL DEFAULT now(), report jsonb NOT NULL);
CREATE TABLE person (pid text PRIMARY KEY, birth_yr integer, race integer, first_year integer NOT NULL);
CREATE TABLE response (pid text NOT NULL REFERENCES person ON DELETE CASCADE, year integer NOT NULL REFERENCES sweep ON DELETE CASCADE,
  {_columns},
  PRIMARY KEY (pid, year));
CREATE INDEX ON response (year);
CREATE TABLE finding (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, rule text NOT NULL, pid text, year integer, detail text NOT NULL,
  status text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'kept', 'cleared')), reason text, decided_by text, decided_at timestamptz,
  UNIQUE NULLS NOT DISTINCT (rule, pid, year));
CREATE TABLE correction (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, pid text NOT NULL, year integer NOT NULL, variable text NOT NULL,
  old float8, new float8, reason text NOT NULL, made_by text NOT NULL, made_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (pid, year) REFERENCES response ON DELETE CASCADE);
CREATE TABLE release (number integer PRIMARY KEY, note text NOT NULL, made_by text NOT NULL, made_at timestamptz NOT NULL DEFAULT now(), manifest jsonb NOT NULL);
CREATE TABLE history (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, at timestamptz NOT NULL DEFAULT now(), who text NOT NULL, what text NOT NULL);
CREATE VIEW research AS SELECT response.*,
  {_derived}
FROM response;
"""
SCHEMA_PRIVATE = """
CREATE TABLE identity (study_id text PRIMARY KEY, pid text NOT NULL UNIQUE, name text, dob date, postcode text);
CREATE INDEX ON identity (lower(name));
CREATE TABLE access_log (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, at timestamptz NOT NULL DEFAULT now(), who text NOT NULL, pid text, purpose text NOT NULL);
"""
pool = ConnectionPool(settings.database, min_size=1, max_size=6, open=False, kwargs={"row_factory": dict_row})


class Gone(Exception):
    pass


def names(w: str) -> tuple[sql.Identifier, sql.Identifier]:
    if not re.fullmatch(r"seed|[0-9a-f]{24}", w):
        raise Gone
    return sql.Identifier(f"w_{w}"), sql.Identifier(f"w_{w}_id")


def prepare():
    pool.open()
    with pool.connection() as c:
        c.execute("SELECT pg_advisory_xact_lock(7201)")
        # Roles belong to the whole server, so another copy of the application may be making this one too.
        c.execute(f"DO $$ BEGIN CREATE ROLE {ROLE} NOLOGIN; EXCEPTION WHEN duplicate_object OR unique_violation THEN NULL; END $$")
        c.execute("CREATE TABLE IF NOT EXISTS public.workspace (id text PRIMARY KEY, used_at timestamptz NOT NULL DEFAULT now())")


def make(c, w: str):
    a, b = names(w)
    c.execute(sql.SQL("CREATE SCHEMA {}; CREATE SCHEMA {}; SET LOCAL search_path TO {}").format(a, b, a))
    c.execute(SCHEMA)
    c.execute(
        sql.SQL("GRANT USAGE ON SCHEMA {0} TO {1}; GRANT SELECT ON ALL TABLES IN SCHEMA {0} TO {1}; SET LOCAL search_path TO {2}").format(
            a, sql.Identifier(ROLE), b
        )
    )
    c.execute(SCHEMA_PRIVATE)
    c.execute(sql.SQL("SET LOCAL search_path TO {}, {}").format(a, b))


def drop(c, w: str):
    c.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE; DROP SCHEMA IF EXISTS {} CASCADE").format(*names(w)))


def copy_seed(c, w: str):
    """Copies the sample into a new workspace. Generated ids are copied too, and the counters moved on."""
    for schema, seed, tables in zip(names(w), names("seed"), (TABLES, PRIVATE)):
        for t in tables:
            at = {"to": sql.SQL("{}.{}").format(schema, sql.Identifier(t)), "src": sql.SQL("{}.{}").format(seed, sql.Identifier(t))}
            c.execute(sql.SQL("INSERT INTO {to} OVERRIDING SYSTEM VALUE SELECT * FROM {src}").format(**at))
            if t in ("finding", "correction", "history", "access_log"):
                c.execute(
                    sql.SQL("SELECT setval(pg_get_serial_sequence(%s, 'id'), coalesce(max(id), 0) + 1) FROM {to}").format(**at),
                    (at["to"].as_string(c),),
                )


def create(kind: str) -> tuple[str, list[str]]:
    """Makes a workspace. Returns its id and the ids of the oldest ones removed to make room."""
    w = secrets.token_hex(12)
    with pool.connection() as c:
        c.execute("SELECT pg_advisory_xact_lock(7202)")
        old = [r["id"] for r in c.execute("SELECT id FROM public.workspace ORDER BY used_at DESC OFFSET %s", (settings.max_workspaces - 1,))]
        for o in old:
            drop(c, o)
            c.execute("DELETE FROM public.workspace WHERE id = %s", (o,))
        make(c, w)
        if kind == "sample":
            copy_seed(c, w)
        c.execute("INSERT INTO public.workspace (id) VALUES (%s)", (w,))
    return w, old


@contextmanager
def work(w: str, research=False):
    """A transaction inside one workspace. With research=True it runs as the role that cannot see identities."""
    a, b = names(w)
    with pool.connection() as c:
        if w != "seed" and not c.execute("UPDATE public.workspace SET used_at = now() WHERE id = %s RETURNING id", (w,)).fetchone():
            raise Gone
        c.execute(sql.SQL("SET LOCAL search_path TO {}, {}").format(a, b))
        if research:
            c.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(ROLE)))
        yield c


def log(c, who: str, what: str):
    c.execute("INSERT INTO history (who, what) VALUES (%s, %s)", (who, what))
