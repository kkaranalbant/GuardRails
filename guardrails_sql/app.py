"""Local HTTP boundary. A policy decision is a normal response, including denials."""

from collections import deque
from datetime import UTC, datetime
from pathlib import Path
from threading import BoundedSemaphore, Lock
from time import perf_counter
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import generator, policy
from .data import SCHEMA, snapshot

app = FastAPI(title="GuardRails", version="1.0.0", description="Read-only commerce analytics")
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])
DATA = snapshot()
HISTORY = deque(maxlen=100)
LOCK = Lock()
MODEL_SLOT = BoundedSemaphore(1)


class Query(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    mode: Literal["question", "sql"] = "question"
    text: str = Field(min_length=1, max_length=4096)

    @field_validator("text")
    @classmethod
    def validate_size(cls, text, info):
        if info.data.get("mode") == "question" and len(text) > 1000:
            raise ValueError("Questions are limited to 1,000 characters.")
        return text


class Event(BaseModel):
    id: str
    timestamp: datetime
    source: Literal["example", "ollama", "sql"]
    status: Literal["allowed", "blocked", "error"]
    code: str
    elapsed_ms: float
    row_count: int


class Decision(Event):
    sql: str
    stage: str | None
    reason: str
    columns: list[str]
    rows: list[tuple[str | float | int | None, ...]]
    truncated: bool


@app.middleware("http")
async def local_console(request: Request, call_next):
    if request.method == "POST":
        if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
            return JSONResponse({"detail": "Expected JSON."}, status_code=415)
        if request.headers.get("sec-fetch-site") == "cross-site":
            return JSONResponse({"detail": "Cross-site requests are disabled."}, status_code=403)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    if request.url.path in ("/", "/index.html"):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
        )
    return response


def review(query: Query, *, record: bool = True) -> Decision:
    started = perf_counter()
    sql = ""
    result = policy.Result([], [], False)
    source = "sql"
    status, code, stage, reason = "allowed", "ok", None, "All policy checks passed."
    try:
        if query.mode == "sql":
            sql = query.text
        elif query.text in generator.TEMPLATES:
            source = "example"
            sql = generator.TEMPLATES[query.text]
        else:
            source = "ollama"
            if not MODEL_SLOT.acquire(blocking=False):
                raise HTTPException(429, "The local model is busy. Try again shortly.")
            try:
                sql = generator.generate(query.text)
            finally:
                MODEL_SLOT.release()
        result = policy.run(sql, DATA)
    except generator.ModelError as exc:
        status, code, reason = "error", "generation_error", str(exc)
    except policy.Denied as exc:
        status, code, stage, reason = "blocked", exc.code, exc.stage, str(exc)
    event = Event(
        id=uuid4().hex[:12], timestamp=datetime.now(UTC), source=source,
        status=status, code=code, elapsed_ms=round((perf_counter() - started) * 1000, 2),
        row_count=len(result.rows),
    )
    if record:
        with LOCK:
            HISTORY.appendleft(event)
    return Decision(**event.model_dump(), sql=sql, stage=stage, reason=reason,
                    columns=result.columns, rows=result.rows, truncated=result.truncated)


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/config")
def config():
    return {
        "schema": SCHEMA, "model": generator.MODEL,
        "checks": policy.CHECKS, "functions": sorted(policy.FUNCTIONS),
        "examples": {key: value[0] for key, value in generator.EXAMPLES.items()},
        "preview": review(Query(text=next(iter(generator.TEMPLATES))), record=False),
    }


@app.post("/api/query")
def query(payload: Query) -> Decision:
    return review(payload)


@app.get("/api/audit")
def audit() -> list[Event]:
    with LOCK:
        return list(HISTORY)


app.mount("/", StaticFiles(directory=Path(__file__).with_name("static"), html=True), name="ui")
