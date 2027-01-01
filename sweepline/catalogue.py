"""What the research database knows about each variable, check and derived variable.

Everything that describes the data lives here once. The database tables, the checks, the release
files, the data dictionary and the DDI metadata are all generated from it.
"""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Var:
    name: str
    label: str
    topic: str
    low: float | None = None
    high: float | None = None
    codes: dict[int, str] = field(default_factory=dict)
    decimals: int = 0
    sql: str = ""  # set for derived variables
    why: str = ""


NO_YES = {0: "No", 1: "Yes"}
INDUSTRY = {n: f"Industry group {n}" for n in range(1, 13)}
OCCUPATION = {n: f"Occupation group {n}" for n in range(1, 14)}

SURVEY = [
    Var("birth_yr", "Year of birth", "Person", 1941, 1954),
    Var("age", "Age at interview", "Person", 14, 47),
    Var("race", "Ethnic group, as recorded by the survey", "Person", codes={1: "White", 2: "Black", 3: "Other"}),
    Var("msp", "Married, spouse present", "Family", codes=NO_YES),
    Var("nev_mar", "Never married", "Family", codes=NO_YES),
    Var("grade", "Years of schooling completed", "Education", 0, 18),
    Var("collgrad", "College graduate", "Education", codes=NO_YES),
    Var("not_smsa", "Lives outside a metropolitan area", "Place", codes=NO_YES),
    Var("c_city", "Lives in a central city", "Place", codes=NO_YES),
    Var("south", "Lives in the South", "Place", codes=NO_YES),
    Var("ind_code", "Industry of employment", "Work", codes=INDUSTRY),
    Var("occ_code", "Occupation", "Work", codes=OCCUPATION),
    Var("union", "Union member", "Work", codes=NO_YES),
    Var("wks_ue", "Weeks unemployed last year", "Work", 0, 104),
    Var("ttl_exp", "Total work experience, years", "Work", 0, 40, decimals=4),
    Var("tenure", "Time in current job, years", "Work", 0, 40, decimals=4),
    Var("hours", "Usual hours worked a week", "Work", 1, 168),
    Var("wks_work", "Weeks worked last year", "Work", 0, 104),
    Var("ln_wage", "Hourly wage, natural log, constant dollars", "Pay", 0, 7, decimals=6),
]

BEFORE = "lag({}) OVER (PARTITION BY pid ORDER BY year)"
SINCE = f"(year - {BEFORE.format('year')})"
DERIVED = [
    Var(
        "marital",
        "Marital status",
        "Family",
        codes={1: "Never married", 2: "Married, spouse present", 3: "Married before, or spouse absent"},
        sql="CASE WHEN nev_mar = 1 THEN 1 WHEN msp = 1 THEN 2 WHEN msp = 0 THEN 3 END",
        why="Combines two yes or no questions into one status. Never married is read first.",
    ),
    Var(
        "wage",
        "Hourly wage, constant dollars",
        "Pay",
        1,
        1100,
        decimals=2,
        sql="round(exp(ln_wage)::numeric, 2)::float8",
        why="The deposit holds the natural log. This turns it back into dollars.",
    ),
    Var(
        "gap",
        "Years since the previous interview",
        "Person",
        1,
        20,
        sql=SINCE,
        why="Rounds are one or two years apart, and people miss rounds. Missing at the first interview.",
    ),
    Var(
        "times_seen",
        "Interviews completed so far",
        "Person",
        1,
        15,
        sql="row_number() OVER (PARTITION BY pid ORDER BY year)",
        why="Counts this interview. Use it to select people with enough rounds for a model.",
    ),
    Var(
        "new_job",
        "Started a new job since the previous interview",
        "Work",
        codes=NO_YES,
        sql=f"CASE WHEN tenure < {SINCE} THEN 1 WHEN tenure >= {SINCE} THEN 0 END",
        why="True when time in the current job is shorter than the time between interviews.",
    ),
    Var(
        "union_entry",
        "Joined a union since the previous interview",
        "Work",
        codes=NO_YES,
        sql=f"""CASE WHEN {BEFORE.format('"union"')} = 0 AND "union" = 1 THEN 1
      WHEN "union" IS NOT NULL AND {BEFORE.format('"union"')} IS NOT NULL THEN 0 END""",
        why="Missing when the question was not answered in this interview or the one before.",
    ),
]
VARS = {v.name: v for v in SURVEY + DERIVED}
FIXED = ("birth_yr", "race")


@dataclass(frozen=True)
class Rule:
    id: str
    title: str
    must: bool  # a person has to decide before a release
    why: str
    sql: str  # returns pid, year, detail


_limits = " UNION ALL ".join(
    f"SELECT pid, year, '{v.name} is ' || \"{v.name}\" AS detail FROM response WHERE "
    + (f'"{v.name}" NOT IN ({", ".join(map(str, v.codes))})' if v.codes else f'"{v.name}" NOT BETWEEN {v.low} AND {v.high}')
    for v in SURVEY
)
_seq = f"SELECT *, {SINCE} AS since, " + ", ".join(f"{BEFORE.format(v)} AS was_{v}" for v in ("grade", "ttl_exp", "nev_mar", "year"))

RULES = [
    Rule(
        "limits",
        "Value outside the dictionary",
        True,
        "A code or number that the dictionary does not allow.",
        f"SELECT pid, year, string_agg(detail, '; ' ORDER BY detail) FROM ({_limits}) x GROUP BY pid, year",
    ),
    Rule(
        "fixed",
        "A fact that cannot change has changed",
        True,
        "Year of birth and ethnic group are compared with the first interview.",
        """SELECT r.pid, r.year, concat_ws('; ',
  CASE WHEN r.birth_yr <> p.birth_yr THEN 'birth_yr is ' || r.birth_yr || ', first reported as ' || p.birth_yr END,
  CASE WHEN r.race <> p.race THEN 'race is ' || r.race || ', first reported as ' || p.race END)
FROM response r JOIN person p USING (pid) WHERE r.birth_yr <> p.birth_yr OR r.race <> p.race""",
    ),
    Rule(
        "age",
        "Age does not fit the year of birth",
        True,
        "Age should equal the interview year minus the birth year, or one less.",
        "SELECT pid, year, 'age is ' || age || ', birth_yr is ' || birth_yr FROM response WHERE year - birth_yr - age NOT IN (0, 1)",
    ),
    Rule(
        "school",
        "Years of schooling went down",
        True,
        "Completed schooling can only stay the same or rise.",
        f"SELECT pid, year, 'grade fell from ' || was_grade || ' to ' || grade FROM ({_seq} FROM response) s WHERE grade < was_grade",
    ),
    Rule(
        "experience",
        "Total work experience went down",
        True,
        "Experience adds up over life, so it cannot fall.",
        f"""SELECT pid, year, 'ttl_exp fell from ' || round(was_ttl_exp::numeric, 2) || ' to ' || round(ttl_exp::numeric, 2)
FROM ({_seq} FROM response) s WHERE ttl_exp < was_ttl_exp - 0.01""",
    ),
    Rule(
        "graduate",
        "Graduate with fewer than 16 years of schooling",
        True,
        "The two education questions disagree.",
        "SELECT pid, year, 'collgrad is 1, grade is ' || grade FROM response WHERE collgrad = 1 AND grade < 16",
    ),
    Rule(
        "married",
        "Never married, after having been married",
        True,
        "Never married cannot become true again.",
        f"SELECT pid, year, 'nev_mar went from 0 to 1 since ' || was_year FROM ({_seq} FROM response) s WHERE nev_mar = 1 AND was_nev_mar = 0",
    ),
    Rule(
        "fast",
        "Experience grew faster than time passed",
        True,
        "More experience was added than the years between interviews allow.",
        f"""SELECT pid, year, 'ttl_exp rose ' || round((ttl_exp - was_ttl_exp)::numeric, 1) || ' years in ' || since
FROM ({_seq} FROM response) s WHERE ttl_exp - was_ttl_exp > since + 1.01""",
    ),
    Rule(
        "weeks",
        "More than 52 weeks worked last year",
        False,
        "The label says last year, yet some answers cover two. Users need a note on the period.",
        """SELECT NULL::text, year, count(*) || ' of ' || (SELECT count(*) FROM response t WHERE t.year = r.year) || ' records are above 52'
FROM response r WHERE wks_work > 52 GROUP BY year""",
    ),
    Rule(
        "empty",
        "Question empty in a round between two that have it",
        False,
        "Either it was not asked or its answers were lost. The guide should say which.",
        """SELECT NULL::text, year, 'No answers to union' FROM (
  SELECT year, n, max(n) OVER (ORDER BY year ROWS UNBOUNDED PRECEDING) AS before,
         max(n) OVER (ORDER BY year ROWS BETWEEN CURRENT ROW AND UNBOUNDED FOLLOWING) AS after
  FROM (SELECT year, count("union") AS n FROM response GROUP BY year) a) b WHERE n = 0 AND before > 0 AND after > 0""",
    ),
]
RULE = {r.id: r for r in RULES}
