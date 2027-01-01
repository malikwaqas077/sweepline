from contextlib import asynccontextmanager
from typing import Annotated, Literal

import psycopg
from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, StringConstraints

from . import checks, db, ingest, seed, service
from .catalogue import VARS
from .config import settings


@asynccontextmanager
async def life(_):
    db.prepare()
    if not seed.ready():
        seed.build()
    yield
    db.pool.close()


app = FastAPI(title="SweepLine", lifespan=life, docs_url=f"{settings.base_path}/api/docs", openapi_url=f"{settings.base_path}/api/openapi.json")
api = APIRouter(prefix=f"{settings.base_path}/api")
Who = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=60)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=300)]


class Start(BaseModel):
    kind: Literal["sample", "blank"]


class Keep(BaseModel):
    who: Who
    rule: str
    ids: list[int] | None = None
    reason: Reason


class Correct(BaseModel):
    who: Who
    pid: str
    year: int
    variable: str
    value: float | None
    reason: Reason


class Release(BaseModel):
    who: Who
    note: Reason


class Access(BaseModel):
    who: Who
    study_id: str
    reason: Reason


@app.exception_handler(ingest.Refused)
async def refused(_: Request, err: ingest.Refused):
    return JSONResponse({"detail": str(err)}, 409)


@app.exception_handler(db.Gone)
async def gone(_: Request, err: db.Gone):
    return JSONResponse({"detail": "This workspace has been cleared. Start again from the sample."}, 404)


@app.exception_handler(psycopg.errors.NumericValueOutOfRange)
async def too_big(_: Request, err):
    return JSONResponse({"detail": "A number in that request is too large."}, 422)


@app.middleware("http")
async def headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    if not request.url.path.endswith("/docs"):
        response.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'"
    return response


def ident(x_workspace: Annotated[str, Header()]) -> str:
    if x_workspace == "seed":
        raise HTTPException(400, "Bad workspace.")
    return x_workspace


W = Annotated[str, Depends(ident)]


def download(body: bytes, name: str, kind="application/zip"):
    return Response(body, media_type=kind, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@api.get("/health")
def health():
    with db.pool.connection() as c:
        return {"ok": True, "postgres": c.info.server_version // 10000}


@api.post("/workspaces", status_code=201)
def start(body: Start):
    w = service.start(body.kind)
    return {"id": w, "view": service.view(w)}


@api.get("/view")
def view(w: W):
    return service.view(w)


@api.get("/deposits")
def deposits():
    return sorted(int(p.stem[-4:]) for p in (settings.data / "deposits").glob("*.csv"))


@api.get("/deposits/{year}.csv")
def deposit(year: int):
    path = settings.data / "deposits" / f"young_women_{year}.csv"
    if not path.exists():
        raise HTTPException(404, "There is no sample file for that year.")
    return download(path.read_bytes(), path.name, "text/csv")


def take(w: str, name: str, blob: bytes, who: str):
    with db.work(w) as c:
        report = ingest.load(c, name[-80:], blob, who)
    return {"result": report, "view": service.view(w)}


@api.post("/sweeps")
def load(w: W, file: UploadFile, who: Annotated[Who, Query()] = "Visitor"):
    blob = file.file.read(settings.max_upload_kb * 1024 + 1)
    if len(blob) > settings.max_upload_kb * 1024:
        raise HTTPException(413, f"Please keep files under {settings.max_upload_kb // 1024} MB.")
    return take(w, file.filename or "file", blob, who)


@api.delete("/sweeps/{year}")
def remove(w: W, year: int, who: Annotated[Who, Query()] = "Visitor"):
    with db.work(w) as c:
        ingest.remove(c, year, who)
    return {"view": service.view(w)}


@api.get("/findings/{rule}")
def findings(w: W, rule: str, status: Literal["open", "kept", "cleared"] = "open", offset: Annotated[int, Query(ge=0, le=10**6)] = 0):
    return service.findings(w, rule, status, offset)


@api.post("/findings/keep")
def keep(w: W, body: Keep):
    with db.work(w) as c:
        n = checks.keep(c, body.rule, body.ids, body.reason, body.who)
    return {"result": n, "view": service.view(w)}


@api.get("/people/{pid}")
def person(w: W, pid: str):
    return service.person(w, pid)


@api.post("/corrections")
def correct(w: W, body: Correct):
    with db.work(w) as c:
        checks.correct(c, body.pid, body.year, body.variable, body.value, body.reason, body.who)
    return {"result": True, "view": service.view(w)}


@api.get("/variables/{name}")
def variable(w: W, name: str):
    return service.variable(w, name)


@api.get("/dictionary")
def dictionary():
    return {v.name: {"label": v.label, "codes": v.codes, "low": v.low, "high": v.high, "decimals": v.decimals, "derived": bool(v.sql)} for v in VARS.values()}


@api.get("/disclosure")
def disclosure(w: W):
    return service.disclosure(w)


@api.post("/releases")
def release(w: W, body: Release):
    n = service.release(w, body.note, body.who)
    return {"result": n, "view": service.view(w)}


@api.get("/releases/{number}/{edition}.zip")
def package(w: W, number: int, edition: Literal["controlled", "open"]):
    db.names(w)
    path = service.folder(w) / f"{number}-{edition}.zip"
    if not path.exists():
        raise HTTPException(404, "That release does not exist.")
    return download(path.read_bytes(), f"young_women_release_{number}_{edition}.zip")


@api.get("/identities")
def identities(w: W, q: Annotated[str, Query(min_length=2, max_length=60)], who: Annotated[Who, Query()] = "Visitor"):
    return {"people": service.find_people(w, q.strip(), who), "log": service.access_log(w)}


@api.get("/access-log")
def access_log(w: W):
    return service.access_log(w)


@api.post("/access-requests")
def access(w: W, body: Access):
    return download(service.access_request(w, body.study_id, body.reason, body.who), f"data_copy_{body.study_id}.zip")


app.include_router(api)
if settings.base_path:

    @app.get(settings.base_path, include_in_schema=False)
    def slash():
        return RedirectResponse(settings.base_path + "/")


@app.get(f"{settings.base_path}/", include_in_schema=False)
def home():
    return FileResponse(settings.web / "index.html")


app.mount(settings.base_path or "/", StaticFiles(directory=settings.web), name="web")
