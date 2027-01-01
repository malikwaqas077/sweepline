# SweepLine

From a raw survey file to a documented research release, for a study that interviews the same people for decades. Built on **PostgreSQL and Python**.

**[Try it live](https://waqas-thinkcentre-m91p.tail92ae0.ts.net/sweepline/)** · [Video](https://github.com/malikwaqas077/sweepline/releases/latest)

![The study page, showing who answered what in each year](docs/study.png)

## What it does

| Job | Where | How | Proven by |
|---|---|---|---|
| Load a round | Load a round | CSV, Stata or SPSS. Repeats, conflicts, wrong types and unknown columns are reported | `test_bad_files_are_refused_and_change_nothing` |
| Take identities out | Load a round | Names, birth dates and postcodes go to a second schema. The role used for research has no right to read it | `test_the_research_role_cannot_read_identities` |
| Check against earlier rounds | Checks | Ten checks in SQL, using window functions over each person's history | `test_planted_faults_are_found_and_nothing_else_is_blamed_on_them` |
| Correct with a record | Checks, then a person | The old value, the reason and the name are kept | `test_a_correction_clears_its_finding_and_keeps_the_old_value` |
| Derive variables | Variables | One SQL view, from one catalogue | `test_derived_variables_agree_with_an_independent_calculation` |
| Release to an archive | Releases | CSV, Stata, user guide, data dictionary, DDI Codebook 2.5, SQL, checksums, and what changed | `test_release_one_holds_what_it_says` |
| Protect people | Releases | A controlled file, and a coarser open file with no group under five | `test_open_file_leaves_nobody_in_a_small_group` |
| Answer an access request | Access requests | One person's data in plain words, with every search logged | `test_access_request_holds_one_person_and_is_logged` |

The same data always gives the same bytes, so a release can be rebuilt and compared by checksum.

## What the real data showed

The answers are a public extract of the US National Longitudinal Survey of Young Women: 4,711 women, 28,534 interviews, 15 rounds from 1968 to 1988.

- 342 records say college graduate with fewer than 16 years of schooling.
- Weeks worked *last year* goes up to 104, so some rounds must cover two years. The label does not say so.
- The union question has no answers in 1975, between two rounds that have them.
- In release 1 (to 1987), 5,079 of 26,262 records in the detailed file are the only one of their kind in their year on six traits. In the open file, none are.

## What is real and what is not

- **Real:** the survey answers, and every finding not listed below.
- **Invented:** names, birth dates and postcodes. The dates only share the real birth year.
- **Planted:** the 1988 file has seven faults that I added, listed on the Load page.
- **Not a finished system:** there is no sign-in, so the name in the history is whatever a visitor types. Disclosure is judged one interview at a time. Whole life histories can still be distinctive, so a real release needs a wider review. Ten checks are a start, not a full set. I have not used data from any UK cohort study.

## How it fits together

```mermaid
flowchart LR
  F[Round file] --> L[ingest.py]
  L -->|names, dates, postcodes| I[(identity schema)]
  L -->|answers| R[(research schema)]
  K[catalogue.py] --> L & C[checks.py] & V[research view] & P[release.py]
  R --> C --> R
  R --> V --> P --> Z[Controlled and open files]
  I --> A[Access request]
  V --> A
```

`catalogue.py` describes each variable, check and derived variable once. The tables, checks, view, data dictionary, guide and metadata are all made from it, so they cannot drift apart. PostgreSQL does the joining and checking, because the rules are about rows over time. pandas only shapes the release files.

## Run it

```sh
docker compose up --build        # then open http://localhost:8000
```

Or with your own PostgreSQL 15 or later, and [uv](https://docs.astral.sh/uv/):

```sh
export SWEEPLINE_DATABASE=postgresql://postgres@localhost/postgres
uv sync && uv run uvicorn sweepline.api:app
uv run pytest -n 2               # makes and drops its own databases
```

The first start downloads the public Stata file (1 MB), checks its SHA-256 and builds the sample.

## Source

Center for Human Resource Research, *National Longitudinal Survey of Labor Market Experience, Young Women 14 to 24 years of age in 1968*, Ohio State University, 1989, as distributed by [Stata Press](https://www.stata-press.com/data/r18/nlswork.dta). The file is downloaded, not copied into this repository.

An independent project by Waqas Ahmad. MIT licence.
