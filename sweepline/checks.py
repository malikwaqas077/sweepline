"""Runs every check as SQL over the whole study, and records what people decide about each finding."""

from .catalogue import RULE, RULES, SURVEY
from .db import log


def run(c) -> dict[str, int]:
    """New findings open. Ones that no longer apply are cleared. Earlier decisions are kept."""
    c.execute("CREATE TEMP TABLE hit (rule text, pid text, year integer, detail text) ON COMMIT DROP")
    for r in RULES:
        c.execute(f"INSERT INTO hit SELECT '{r.id}', * FROM ({r.sql}) q")
    new = c.execute(
        """INSERT INTO finding (rule, pid, year, detail) SELECT * FROM hit
        ON CONFLICT (rule, pid, year) DO UPDATE SET detail = excluded.detail, status = 'open', reason = NULL, decided_by = NULL, decided_at = NULL
        WHERE finding.detail <> excluded.detail OR finding.status = 'cleared' RETURNING rule"""
    ).fetchall()
    c.execute(
        """UPDATE finding f SET status = 'cleared' WHERE status <> 'cleared' AND NOT EXISTS
        (SELECT 1 FROM hit h WHERE h.rule = f.rule AND h.pid IS NOT DISTINCT FROM f.pid AND h.year IS NOT DISTINCT FROM f.year)"""
    )
    c.execute("DROP TABLE hit")
    out = {}
    for r in new:
        out[r["rule"]] = out.get(r["rule"], 0) + 1
    return out


def keep(c, rule: str, ids: list[int] | None, reason: str, who: str) -> int:
    from .ingest import Refused

    if rule not in RULE:
        raise Refused("That check does not exist.")
    n = c.execute(
        """UPDATE finding SET status = 'kept', reason = %s, decided_by = %s, decided_at = now()
        WHERE rule = %s AND status = 'open' AND (%s::bigint[] IS NULL OR id = ANY(%s))""",
        (reason, who, rule, ids, ids),
    ).rowcount
    if not n:
        raise Refused("Nothing is open for that check.")
    log(c, who, f"Kept as deposited: {n} under “{RULE[rule].title}”. Reason: {reason}")
    return n


def correct(c, pid: str, year: int, variable: str, new: float | None, reason: str, who: str):
    from .ingest import Refused

    v = next((v for v in SURVEY if v.name == variable), None)
    if not v:
        raise Refused("Only survey variables can be corrected. Derived ones follow on their own.")
    if new is not None:
        if (v.codes and new not in v.codes) or (not v.codes and not v.low <= new <= v.high):
            raise Refused(f"{new:g} is outside the dictionary for {variable}.")
        if not v.decimals and new != int(new):
            raise Refused(f"{variable} takes whole numbers.")
    row = c.execute(f'SELECT "{variable}" AS old FROM response WHERE pid = %s AND year = %s FOR UPDATE', (pid, year)).fetchone()
    if not row:
        raise Refused("That record does not exist.")
    if row["old"] == new:
        raise Refused("That is already the value.")
    c.execute(f'UPDATE response SET "{variable}" = %s WHERE pid = %s AND year = %s', (new, pid, year))
    c.execute(
        "INSERT INTO correction (pid, year, variable, old, new, reason, made_by) VALUES (%s, %s, %s, %s, %s, %s, %s)",
        (pid, year, variable, row["old"], new, reason, who),
    )
    show = lambda x: "missing" if x is None else f"{x:g}"  # noqa: E731
    log(c, who, f"Corrected {variable} for {pid} in {year}: {show(row['old'])} to {show(new)}. Reason: {reason}")
    run(c)


def blockers(c) -> int:
    must = [r.id for r in RULES if r.must]
    return c.execute("SELECT count(*) AS n FROM finding WHERE status = 'open' AND rule = ANY(%s)", (must,)).fetchone()["n"]
