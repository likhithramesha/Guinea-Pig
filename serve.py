#!/usr/bin/env python3
"""Thin web view for Ghost in the Clickstream (README §2: "the thinnest possible
web view"). Serves the single-page UI and exposes the real backend over JSON so
the interface shows LIVE Atlas data — the persistent `patterns` memory included.

All logic is reused from ghost.py; this file only adapts it to HTTP. One shared
Mongo client for the process (never per-request). Run:

    uv run uvicorn serve:app --port 8000        # or: uv run python serve.py
"""
from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

import ghost

logger = logging.getLogger("ghost.serve")
app = FastAPI(title="Ghost in the Clickstream", docs_url="/api/docs")

WEB = Path(__file__).parent / "web" / "index.html"
_DB = None


def db():
    """One shared client for the server process (not per request)."""
    global _DB
    if _DB is None:
        _DB = ghost.get_db()
    return _DB


def ok(data):
    return {"status": "ok", "data": data, "error": None}


def _pattern_view(p: dict | None) -> dict | None:
    if not p:
        return None
    return {
        "signature": p["signature"],
        "description": p["description"],
        "corroboration_count": p["corroboration_count"],
        "confidence": p["confidence"],
        "corroborating_sessions": p["corroborating_sessions"],
        "telemetry_signature": p["telemetry_signature"],
    }


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return WEB.read_text(encoding="utf-8")


@app.get("/api/sessions")
def sessions():
    docs = db().sessions.find({}, {"_id": 0})
    return ok([
        {"session_id": d["session_id"], "outcome": d["outcome"], "funnel_stage": d["funnel_stage"]}
        for d in docs
    ])


@app.get("/api/session/{session_id}")
def session(session_id: str):
    try:
        s = ghost.load_session(db(), session_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"session {session_id!r} not found")
    pattern = ghost.detect_known_patterns(db(), s)
    return ok({
        "session": s,
        "features": ghost.extract_features(s),
        "pre_diagnosis": _pattern_view(pattern),  # null until memory has learned this shape
    })


@app.get("/api/patterns")
def patterns():
    """The persistent memory: every learned friction pattern (global, cross-restart)."""
    docs = db().patterns.find({}, {"_id": 0})
    return ok([_pattern_view(d) for d in docs])


class Ask(BaseModel):
    question: str = Field(min_length=1, max_length=500)


@app.post("/api/interview/{session_id}")
def interview(session_id: str, body: Ask):
    """One grounded interview turn, then corroborate the pattern (memory write)."""
    try:
        s = ghost.load_session(db(), session_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"session {session_id!r} not found")
    pre = ghost.detect_known_patterns(db(), s)
    pre_text = ghost.format_prediagnosis(pre) if pre else ""
    try:
        grounded = ghost.ask_ghost(s, body.question, pre_text)
    except Exception:  # missing key, off-schema, transport — log detail, don't leak it
        logger.exception("interview turn failed for %s", session_id)
        raise HTTPException(status_code=502, detail="interview turn failed — see server logs")
    pattern = ghost.write_memory(db(), s)  # corroborate on interview close
    return ok({"grounded": grounded, "pattern": _pattern_view(pattern)})


@app.post("/api/reset")
def reset():
    """Deterministic demo reset — empty patterns, re-seed sessions."""
    ghost.reset_demo(db())
    return ok({"reset": True})


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)
