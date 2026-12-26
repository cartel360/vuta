import asyncio
import json
import secrets
import time
from hashlib import sha256
from typing import Literal
from uuid import UUID, uuid4

from fastapi import (
    FastAPI,
    HTTPException,
    Query,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from redis.exceptions import RedisError
from sqlalchemy import select, text

from app.core.config import Session, cache, env, root
from app.models.job import Job
from app.providers.media import Problem, configured_sources, detect
from app.repositories import chunks
from app.repositories.jobs import active, control, listing
from app.schemas.input import Inspect, Start
from app.schemas.output import Download, Inspection, Preview
from app.services.storage import lock, space
from app.workers.jobs import inspect_media, run

app = FastAPI(
    title="Vuta",
    version="1.0.0",
    description="Private anonymous downloads. Send X-Vuta: 1 on mutations. Keep the session cookie.",
)
api = "/api/v1"
ttl = 30 * 86400
origin = env("ORIGIN", "http://localhost:5173")


def owner(req):
    token = req.cookies.get("vuta", "")
    if len(token) == 64 and cache.exists("session:" + token):
        return token


def throttle(key, n):
    counter = "rate:" + key
    with cache.pipeline() as pipe:
        count, _ = pipe.incr(counter).expire(counter, 60, nx=True).execute()
    return count > n


@app.middleware("http")
async def session(req: Request, call_next):
    if req.url.path in (
        api + "/platforms",
        api + "/health",
        api + "/ready",
        "/docs",
        "/openapi.json",
    ):
        return await call_next(req)
    if req.method != "GET" and (
        req.headers.get("x-vuta") != "1" or req.headers.get("origin", origin) != origin
    ):
        return JSONResponse({"detail": "Invalid request origin."}, 403)
    try:
        if await run_in_threadpool(throttle, req.client.host, 300):
            return JSONResponse({"detail": "Too many requests. Wait one minute."}, 429)
        token = await run_in_threadpool(owner, req)
        new = not token
        if new:
            token = secrets.token_hex(32)
            await run_in_threadpool(cache.setex, "session:" + token, ttl, 1)
        if await run_in_threadpool(throttle, token, 120):
            return JSONResponse({"detail": "Too many requests. Wait one minute."}, 429)
        req.state.owner = sha256(token.encode()).hexdigest()
        res = await call_next(req)
        if new:
            res.set_cookie(
                "vuta",
                token,
                max_age=ttl,
                httponly=True,
                secure=origin.startswith("https:"),
                samesite="strict",
            )
        res.headers["Cache-Control"] = "private, no-store"
        res.headers["X-Content-Type-Options"] = "nosniff"
        return res
    except RedisError:
        return JSONResponse({"detail": "Queue unavailable."}, 503)


@app.exception_handler(RequestValidationError)
async def bad_parameters(req, exc):
    return JSONResponse(
        {
            "detail": "Check the submitted fields, link and authorization.",
            "code": "INVALID_INPUT",
        },
        422,
    )


@app.exception_handler(Problem)
async def invalid(req, e):
    return JSONResponse({"detail": str(e), "code": "MEDIA_ERROR"}, 400)


@app.get(api + "/health")
def health():
    return {"ok": True}


@app.get(api + "/ready")
def ready():
    with Session() as db:
        db.execute(text("select count(*) from downloads"))
    if not cache.ping() or not space():
        raise HTTPException(503, "Storage or queue unavailable.")
    return health()


@app.get(api + "/platforms")
def platforms():
    return configured_sources()


@app.post(api + "/media/inspect", status_code=202, response_model=Inspection)
def inspect(req: Request, data: Inspect):
    detect(data.url)
    if throttle("inspect:" + req.state.owner, 10):
        raise HTTPException(429, "Too many inspections.")
    ticket = str(uuid4())
    cache.setex(
        "inspect:" + ticket,
        600,
        json.dumps({"owner": req.state.owner, "url": data.url}),
    )
    inspect_media.delay(ticket)
    return {"ticket": ticket}


def inspected(req, ticket):
    d = json.loads(cache.get("inspect:" + str(ticket)) or "{}")
    if d.get("owner") != req.state.owner:
        raise HTTPException(404, "Preview expired. Inspect again.")
    if "error" in d:
        raise Problem(d["error"])
    return d


@app.get(api + "/media/inspect/{ticket}", response_model=Preview)
def preview(req: Request, ticket: UUID):
    return {"options": inspected(req, ticket).get("options")}


base = api + "/downloads"


@app.post(base, status_code=201, response_model=Download)
def create(req: Request, data: Start):
    d = inspected(req, data.ticket)
    if data.choice >= len(d.get("options", [])):
        raise Problem("Inspect and choose a format first.")
    if not space():
        raise HTTPException(507, "Insufficient storage.")
    m = d["options"][data.choice]
    j = Job(
        owner=req.state.owner,
        source=d["url"],
        media=m,
        slots=data.slots,
        retries=data.retries,
        size=m["size"],
    )
    with lock(j.owner + "-create") as ok:
        if (
            not ok
            or sum(
                x["status"] in (*active, "PAUSED", "QUEUED", "READY")
                for x in listing(j.owner)
            )
            >= 30
        ):
            raise HTTPException(429, "Queue full. Remove old items.")
        with Session.begin() as db:
            db.add(j)
    run.delay(j.id)
    return j.public()


@app.get(base, response_model=list[Download])
def all_jobs(
    req: Request,
    status: str | None = None,
    offset: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    order: Literal["asc", "desc"] = "desc",
):
    rows = [r for r in listing(req.state.owner) if not status or r["status"] == status]
    if order == "asc":
        rows.reverse()
    return rows[offset : offset + limit]


def owned(req, key):
    with Session() as db:
        j = db.scalar(
            select(Job).where(Job.id == str(key), Job.owner == req.state.owner)
        )
        if not j:
            raise HTTPException(404, "Download not found.")
        return j


@app.get(base + "/{key}", response_model=Download)
def detail(req: Request, key: UUID):
    return owned(req, key).public()


def apply(req, key, action):
    j = owned(req, key)
    if action == "retry" and j.status in ("FAILED", "EXPIRED", "CANCELLED"):
        with lock(j.id) as ok:
            if not ok:
                raise HTTPException(409, "Wait for cancellation to finish.")
            changed = control(j, action)
            if changed:
                chunks.clear(j.id)
                for suffix in (".part", ".media", ".video", ".audio"):
                    (root / (j.id + suffix)).unlink(missing_ok=True)
    else:
        changed = control(j, action)
    if changed and action in ("resume", "retry"):
        run.delay(j.id)
    return owned(req, key).public()


@app.post(base + "/bulk/{action}", response_model=list[Download])
def bulk(req: Request, action: Literal["pause", "resume"]):
    return [
        apply(req, j["id"], action)
        for j in listing(req.state.owner)
        if action != "resume" or j["status"] == "PAUSED"
    ]


@app.post(base + "/{key}/{action}", response_model=Download)
def update_job(
    req: Request, key: UUID, action: Literal["pause", "resume", "cancel", "retry"]
):
    return apply(req, key, action)


@app.delete(base + "/{key}", status_code=204)
def remove(req: Request, key: UUID):
    j = owned(req, key)
    with lock(j.id) as ok:
        if not ok:
            raise HTTPException(409, "Stop the active transfer first.")
        chunks.clear(j.id)
        with Session.begin() as db:
            db.delete(j)
        for suffix in (".part", ".media", ".video", ".audio"):
            (root / (j.id + suffix)).unlink(missing_ok=True)
    return Response(status_code=204)


class Delivery(FileResponse):
    async def __call__(self, scope, receive, send):
        with lock(self.key, True) as ok:
            if not ok or not self.path.exists():
                return await JSONResponse({"detail": "File expired or busy."}, 410)(
                    scope, receive, send
                )
            await super().__call__(scope, receive, send)


@app.get(
    base + "/{key}/file",
    response_class=FileResponse,
    responses={
        206: {"description": "Requested byte range"},
        416: {"description": "Unsatisfiable range"},
    },
)
def file(req: Request, key: UUID):
    j = owned(req, key)
    if j.status != "READY":
        raise HTTPException(410, "File unavailable. Retry after expiry.")
    if "," in req.headers.get("range", ""):
        raise HTTPException(416, "Request a single range.")
    response = Delivery(
        root / (j.id + ".media"),
        filename=f"vuta-{key}.{j.media['ext']}",
        media_type="application/octet-stream",
    )
    response.key = j.id
    return response


@app.websocket(api + "/ws/downloads")
async def socket(ws: WebSocket):
    token = await run_in_threadpool(owner, ws)
    if not token or ws.headers.get("origin") != origin:
        return await ws.close(code=1008)
    await ws.accept()
    previous = None
    last = 0
    try:
        while await run_in_threadpool(cache.exists, "session:" + token):
            rows = await run_in_threadpool(listing, sha256(token.encode()).hexdigest())
            if previous != rows or time.monotonic() - last > 15:
                await ws.send_json(rows)
                previous = rows
                last = time.monotonic()
            await asyncio.sleep(1)
    except WebSocketDisconnect, OSError:
        pass
