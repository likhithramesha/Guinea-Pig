#!/usr/bin/env python3
"""Ghost in the Clickstream — a UX-friction detective with product-wide memory.

The whole pitch (README §3): the agent does NOT start cold each run. Friction
patterns live in the MongoDB `patterns` collection, global to the product, so a
brand-new session in a brand-new process gets pre-diagnosed the moment it loads.

This module holds the core memory loop. The LLM interview (tasks 7+) is layered
on top later; nothing here calls a model.

Design: I/O lives at the edges (`get_db`, the CLI). Every piece of logic takes a
`db` handle so it can be exercised against a test double without a live server.
The *product* path always uses real pymongo against MONGO_URI — the persistence
that the demo depends on is a property of that real path, never a stub.
"""
from __future__ import annotations

import argparse
import json
import operator
import os
import sys
import uuid
from datetime import datetime, timezone
from functools import lru_cache
from typing import Annotated, Any, TypedDict

from pydantic import BaseModel, Field

from seed_data import SESSIONS

# --- Behavioral thresholds (hard-coded for the MVP; NOT configuration). --------
IDLE_MS_THRESHOLD = 60_000        # an idle >= this on a form field counts as a stall
RAPID_BACKCLICK_MIN_COUNT = 3     # a rapid back_click burst of this many counts

# --- The one friction pattern this MVP knows how to distill. -------------------
# Honest naming (README HIGH finding): the telemetry shows hesitation on the zip
# field and a rapid back-out. It does NOT show a displayed shipping cost, so we do
# NOT claim "shipping-cost surprise". The description states only what is observed.
SIGNATURE = "checkout_zip_hesitation_backout"
DESCRIPTION = "Users stall on the shipping-zip field, then rapidly back out of checkout."
KNOWN_SIGNATURE = {
    "funnel_stage": "checkout",
    "has_long_idle_on_field": True,
    "has_rapid_backclicks": True,
}

# --- Grounded interview (LLM) --------------------------------------------------
# deepseek-v4-flash is the recommended Fireworks endpoint: structured_output +
# temperature + fast (.context/api-notes.md §3). The PRD's "Llama-3.1-70B" is NOT
# a valid id in the installed profile table.
FIREWORKS_MODEL = "accounts/fireworks/models/deepseek-v4-flash"
DEMO_QUESTION = "Walk me through checkout — why did you leave?"
DEFAULT_UNKNOWNS = "The telemetry shows what I did, not why. I can't give you a motive the data doesn't contain."


# --- Pure logic (no I/O) -------------------------------------------------------
def extract_features(session: dict) -> dict:
    """Derive the behavioral signature of a session. Pure; no I/O.

    Returns exactly the three fields a pattern's telemetry_signature matches on.
    """
    events = session.get("events", [])
    has_long_idle_on_field = any(
        e.get("type") == "idle"
        and e.get("field")
        and e.get("idle_ms", 0) >= IDLE_MS_THRESHOLD
        for e in events
    )
    has_rapid_backclicks = any(
        e.get("type") == "back_click"
        and e.get("rapid")
        and e.get("count", 0) >= RAPID_BACKCLICK_MIN_COUNT
        for e in events
    )
    return {
        "funnel_stage": session.get("funnel_stage"),
        "has_long_idle_on_field": has_long_idle_on_field,
        "has_rapid_backclicks": has_rapid_backclicks,
    }


def exhibits_known_friction(session: dict) -> bool:
    """True iff the session matches the one friction pattern we distill."""
    return extract_features(session) == KNOWN_SIGNATURE


def compute_confidence(count: int) -> float:
    """Confidence as a function of corroboration count — the single formula.

    Starts at 0.55 for one corroborating session (README §3) and rises with each
    distinct corroboration, capped so it never claims certainty.
    """
    return round(min(0.95, 0.40 + 0.15 * count), 2)


# --- Memory (reads/writes the global `patterns` collection) --------------------
def load_session(db, session_id: str) -> dict:
    """Fetch one authored session from Mongo. Raises if it is missing."""
    doc = db.sessions.find_one({"session_id": session_id}, {"_id": 0})
    if doc is None:
        raise KeyError(f"session {session_id!r} not found — seed first")
    return doc


def detect_known_patterns(db, session: dict) -> dict | None:
    """Field rule-match the loaded session against known patterns. No LLM.

    This is the behavior-changing memory read: it runs before any interview and,
    on a hit, drives the pre-diagnosis. Matches on the three signature fields
    individually so the match is order-insensitive.
    """
    feats = extract_features(session)
    return db.patterns.find_one(
        {
            "telemetry_signature.funnel_stage": feats["funnel_stage"],
            "telemetry_signature.has_long_idle_on_field": feats["has_long_idle_on_field"],
            "telemetry_signature.has_rapid_backclicks": feats["has_rapid_backclicks"],
        },
        {"_id": 0},
    )


def write_memory(db, session: dict) -> dict | None:
    """Corroborate the friction pattern with this session. Idempotent.

    corroboration_count is DERIVED from the length of the corroborating_sessions
    set — never a blind $inc (README HIGH finding: $inc double-counts on replay).
    $addToSet dedupes the session id, so replaying the same session is a no-op on
    the count.

    Returns the updated pattern doc, or None if the session shows no known
    friction (a decoy distills nothing).
    """
    if not exhibits_known_friction(session):
        return None

    session_id = session["session_id"]
    db.patterns.update_one(
        {"signature": SIGNATURE},
        {
            "$addToSet": {"corroborating_sessions": session_id},
            "$setOnInsert": {
                "signature": SIGNATURE,
                "description": DESCRIPTION,
                "telemetry_signature": KNOWN_SIGNATURE,
            },
        },
        upsert=True,
    )
    doc = db.patterns.find_one({"signature": SIGNATURE})
    count = len(doc["corroborating_sessions"])
    db.patterns.update_one(
        {"signature": SIGNATURE},
        {
            "$set": {
                "corroboration_count": count,
                "confidence": compute_confidence(count),
                "updated_at": datetime.now(timezone.utc),
            }
        },
    )
    return db.patterns.find_one({"signature": SIGNATURE}, {"_id": 0})


# --- Seeding / demo reset ------------------------------------------------------
def seed_sessions(db) -> int:
    """Upsert the authored sessions. Idempotent: re-running leaves exactly 3."""
    for session in SESSIONS:
        db.sessions.replace_one(
            {"session_id": session["session_id"]}, session, upsert=True
        )
    return db.sessions.count_documents({})


def reset_demo(db) -> None:
    """Deterministic pre-demo reset: empty `patterns`, re-seed `sessions`.

    Writes no timestamps, so running it twice yields identical state.
    """
    db.patterns.delete_many({})
    seed_sessions(db)


# --- I/O edge ------------------------------------------------------------------
def get_db():
    """Connect to Mongo from MONGO_URI. The only place a real client is built."""
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:
        pass
    uri = os.environ.get("MONGO_URI")
    if not uri:
        sys.exit(
            "MONGO_URI is not set. Copy .env.example to .env and paste your Atlas "
            "connection string into MONGO_URI."
        )
    from pymongo import MongoClient

    client = MongoClient(uri, serverSelectionTimeoutMS=8000)
    return client[os.environ.get("MONGO_DB", "ghost")]


def describe_event(event: dict) -> str:
    """One compact human line for a heterogeneous telemetry event."""
    etype = event.get("type", "?")
    if etype == "idle":
        secs = event.get("idle_ms", 0) / 1000
        where = f" on {event['field']}" if event.get("field") else ""
        return f"idle{where} for {secs:.0f}s"
    if etype == "back_click":
        rapid = "rapid " if event.get("rapid") else ""
        return f"{rapid}back_click ×{event.get('count', 1)}"
    if etype in ("page_view", "exit"):
        return f"{etype} {event.get('page', '')}".rstrip()
    if etype == "click":
        return f"click {event.get('target', '')}".rstrip()
    if etype in ("form_focus", "keypress"):
        return f"{etype} {event.get('field', '')}".rstrip()
    if etype == "form_input":
        return f"form_input {event.get('field', '')}={event.get('value', '')}"
    if etype == "purchase":
        return f"purchase order_total={event.get('order_total')}"
    return etype


def render_timeline(session: dict, grounding: list[dict] | None = None) -> str:
    """Render the event timeline. Cited events (from `grounding`) are marked ►.

    Terminal only — no HTML. `grounding` is the interview reply's grounding list
    (task 7); each entry cites an `event_index` and carries a confidence.
    """
    cited = {g["event_index"]: g for g in (grounding or [])}
    lines = [f"Timeline — {session['session_id']} ({session['outcome']})"]
    for i, event in enumerate(session.get("events", [])):
        marker = "►" if i in cited else " "
        line = f"{marker} [{i}] t+{event.get('t', 0) / 1000:>6.1f}s  {describe_event(event)}"
        if i in cited:
            g = cited[i]
            line += f"   ⟵ conf {g.get('confidence', '?')}: {g.get('observed', '')}"
        lines.append(line)
    return "\n".join(lines)


def format_prediagnosis(pattern: dict) -> str:
    """The ⚠️ pre-diagnosis banner shown on load, before any interview."""
    count = pattern.get("corroboration_count", len(pattern.get("corroborating_sessions", [])))
    confidence = pattern.get("confidence", "?")
    plural = "session" if count == 1 else "sessions"
    return (
        f"⚠️  This session matches a friction pattern I've diagnosed before —\n"
        f"    {pattern['signature']} (seen in {count} prior {plural}, confidence {confidence}).\n"
        f"    Predicted cause: {pattern['description']}\n"
        f"    Want me to confirm?"
    )


# --- Grounded interview node (the LLM turn; task 7) ----------------------------
# The grounding contract (README §6): the reply must separate observation from
# inference, cite an event index for every claim, and admit ignorance in
# `unknowns`. We enforce this with a strict Pydantic schema, not regex over prose.
class GroundingItem(BaseModel):
    event_index: int = Field(description="0-based index into the session's events array")
    observed: str = Field(description="Literal fact from that event — no interpretation")
    inference: str = Field(description="What it might mean; hedge if unsure")
    confidence: float = Field(description="0.0-1.0 confidence in the inference")


class GhostReply(BaseModel):
    """First-person reply from the ghost of a churned user, grounded in telemetry."""

    reply: str = Field(description="In-character answer to the PM's question")
    grounding: list[GroundingItem] = Field(description="Evidence for every claim in the reply")
    unknowns: str = Field(
        description="What the telemetry cannot tell you. Never empty when motive is involved."
    )


GHOST_SYSTEM = (
    "You are the ghost of churned user {session_id}. You may ONLY assert what the "
    "telemetry shows. Cite the event index behind every claim in `grounding`. If a "
    "motive is not in the data, say so in `unknowns` — never invent a reason.\n"
    "Telemetry events (0-indexed): {events}\n"
    "A prior diagnosed pattern, if any: {pre_diagnosis}"
)


@lru_cache(maxsize=1)
def ghost_chain():
    """Lazy factory. ChatFireworks validates the API key AT CONSTRUCTION, so this
    must never run at import time (.context/api-notes.md §3). Imported lazily so the
    seed/load paths never pull the LLM stack.
    """
    from langchain_core.prompts import ChatPromptTemplate
    from langchain_fireworks import ChatFireworks

    prompt = ChatPromptTemplate.from_messages(
        [("system", GHOST_SYSTEM), ("human", "{question}")]
    )
    llm = ChatFireworks(model=FIREWORKS_MODEL, temperature=0, max_retries=2)
    # json_schema (NOT json_mode — json_mode drops the schema on Fireworks) +
    # include_raw so an off-schema reply surfaces as parsed=None instead of raising.
    structured = llm.with_structured_output(GhostReply, method="json_schema", include_raw=True)
    return prompt | structured


def ask_ghost(session: dict, question: str, pre_diagnosis: str = "") -> dict:
    """Run one grounded interview turn. Returns the exact README §6 JSON shape."""
    out = ghost_chain().invoke(
        {
            "session_id": session["session_id"],
            "events": json.dumps(list(enumerate(session["events"]))),
            "pre_diagnosis": pre_diagnosis or "(none)",
            "question": question,
        }
    )
    parsed = out["parsed"]
    if parsed is None:
        raise ValueError(f"ghost went off-schema: {out.get('parsing_error')}")
    result = parsed.model_dump()
    if not result["unknowns"].strip():
        result["unknowns"] = DEFAULT_UNKNOWNS  # enforce the anti-confabulation contract
    return result


# --- LangGraph wiring (task 9) -------------------------------------------------
# Node graph (README §5.3): load_session → detect_known_patterns → interview_turn
# → distill_pattern → write_memory. The MongoDBSaver checkpointer holds THREAD
# state (the interview turn) only; `patterns` stays global and is read/written
# through plain pymongo, never carried in checkpointer state (README §5.2).
class GhostState(TypedDict, total=False):
    session_id: str
    session: dict[str, Any]
    signature: dict[str, Any]
    matched: bool
    pre_diagnosis: str
    should_write: bool
    question: str
    grounded: dict[str, Any]
    memory_written: bool
    corroboration_count: int
    transcript: Annotated[list[dict[str, Any]], operator.add]  # reducer: accumulates


def open_checkpointer(db_name: str):
    """Build a MongoDBSaver over its own owned client. Call from a command, never
    at import: the constructor does eager index I/O (.context/api-notes.md §2)."""
    from pymongo import MongoClient
    from langgraph.checkpoint.mongodb import MongoDBSaver

    client = MongoClient(os.environ["MONGO_URI"], serverSelectionTimeoutMS=8000)
    return client, MongoDBSaver(client, db_name=db_name)


def build_graph(db, checkpointer):
    """Compile the interview graph. `db` backs the global sessions/patterns; the
    checkpointer backs per-interview thread state. Nodes close over `db` so no
    unserializable handle ever enters graph state."""
    from langgraph.graph import StateGraph, START, END
    from langgraph.types import interrupt

    def load(state: GhostState) -> dict:
        session = load_session(db, state["session_id"])
        return {
            "session": session,
            "signature": extract_features(session),
            "transcript": [{"node": "load_session", "sid": session["session_id"]}],
        }

    def detect(state: GhostState) -> dict:
        pattern = detect_known_patterns(db, state["session"])
        if pattern is None:
            return {"matched": False, "pre_diagnosis": "",
                    "transcript": [{"node": "detect_known_patterns", "hit": None}]}
        return {
            "matched": True,
            "pre_diagnosis": format_prediagnosis(pattern),
            "corroboration_count": pattern.get("corroboration_count"),
            "transcript": [{"node": "detect_known_patterns", "hit": pattern["signature"]}],
        }

    def interview(state: GhostState) -> dict:
        question = interrupt(
            {"pre_diagnosis": state.get("pre_diagnosis", ""),
             "ask": "What do you want to ask the ghost?"}
        )
        grounded = ask_ghost(state["session"], question, state.get("pre_diagnosis", ""))
        return {"question": question, "grounded": grounded,
                "transcript": [{"node": "interview_turn", "q": question}]}

    def distill(state: GhostState) -> dict:
        should = exhibits_known_friction(state["session"])
        return {"should_write": should,
                "transcript": [{"node": "distill_pattern", "write": should}]}

    def write(state: GhostState) -> dict:
        if not state.get("should_write"):
            return {"memory_written": False,
                    "transcript": [{"node": "write_memory", "wrote": False}]}
        pattern = write_memory(db, state["session"])
        return {"memory_written": True,
                "corroboration_count": pattern["corroboration_count"],
                "transcript": [{"node": "write_memory", "wrote": True}]}

    builder = StateGraph(GhostState)
    builder.add_node("load_session", load)
    builder.add_node("detect_known_patterns", detect)
    builder.add_node("interview_turn", interview)
    builder.add_node("distill_pattern", distill)
    builder.add_node("write_memory", write)
    builder.add_edge(START, "load_session")
    builder.add_edge("load_session", "detect_known_patterns")
    builder.add_edge("detect_known_patterns", "interview_turn")
    builder.add_edge("interview_turn", "distill_pattern")
    builder.add_edge("distill_pattern", "write_memory")
    builder.add_edge("write_memory", END)
    return builder.compile(checkpointer=checkpointer)


# --- CLI -----------------------------------------------------------------------
def cmd_seed(_args) -> None:
    db = get_db()
    total = seed_sessions(db)
    print(f"Seeded sessions. `sessions` now holds {total} docs.")


def cmd_reset_demo(_args) -> None:
    db = get_db()
    reset_demo(db)
    print("Demo reset: `patterns` empty, `sessions` re-seeded (3 docs).")


def cmd_load(args) -> None:
    """Load a session and pre-diagnose it. NO LLM call on this path."""
    db = get_db()
    session = load_session(db, args.session_id)
    print(f"Loaded {session['session_id']} ({session['outcome']}, {session['funnel_stage']}).")
    pattern = detect_known_patterns(db, session)
    if pattern is None:
        print("No known friction pattern matches this session yet.")
    else:
        print(format_prediagnosis(pattern))


def cmd_corroborate(args) -> None:
    """Write/confirm the friction pattern WITHOUT the LLM — deterministic count tick.

    The demo's memory pitch (the 55%) must not depend on Fireworks being reachable.
    `interview` adds the grounded ghost narrative on top when a key is present.
    """
    db = get_db()
    session = load_session(db, args.session_id)
    pattern = write_memory(db, session)
    if pattern is None:
        print(f"{args.session_id} shows no known friction — nothing to corroborate.")
    else:
        print(
            f"Corroborated {pattern['signature']} → count {pattern['corroboration_count']}, "
            f"confidence {pattern['confidence']} (sessions: {pattern['corroborating_sessions']})."
        )


def cmd_interview(args) -> None:
    """Interview a session through the LangGraph pipeline.

    The graph pauses at interview_turn (checkpointed), then resumes with the PM's
    question — running the grounded LLM turn and corroborating the pattern.
    """
    from langgraph.types import Command

    db = get_db()
    client, saver = open_checkpointer(os.environ.get("MONGO_DB", "ghost"))
    try:
        graph = build_graph(db, saver)
        cfg = {"configurable": {"thread_id": f"{args.session_id}:{uuid.uuid4().hex[:8]}"}}
        paused = graph.invoke({"session_id": args.session_id}, cfg, durability="sync")
        print(f"Loaded {args.session_id}.")
        if paused.get("pre_diagnosis"):
            print(paused["pre_diagnosis"])
        question = args.ask or DEMO_QUESTION
        print(f"\nPM asks: {question}\n")
        try:
            out = graph.invoke(Command(resume=question), cfg, durability="sync")
        except Exception as exc:  # missing key, off-schema, or transport error
            sys.exit(
                f"Interview turn failed: {exc}\n"
                "This turn needs FIREWORKS_API_KEY (see .env.example)."
            )
        grounded = out["grounded"]
        print(grounded["reply"], "\n")
        print(render_timeline(out["session"], grounded["grounding"]))
        print(f"\nUnknowns: {grounded['unknowns']}")
        if out.get("memory_written"):
            print(f"\n✓ Corroborated {SIGNATURE} → count now {out['corroboration_count']}.")
    finally:
        client.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ghost.py", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("seed", help="upsert the 3 authored sessions").set_defaults(func=cmd_seed)
    sub.add_parser("reset-demo", help="empty patterns, re-seed sessions").set_defaults(
        func=cmd_reset_demo
    )
    p_load = sub.add_parser("load", help="load a session and pre-diagnose it (no LLM)")
    p_load.add_argument("session_id")
    p_load.set_defaults(func=cmd_load)
    p_corr = sub.add_parser("corroborate", help="confirm the pattern for a session (no LLM)")
    p_corr.add_argument("session_id")
    p_corr.set_defaults(func=cmd_corroborate)
    p_interview = sub.add_parser("interview", help="interview a session (grounded LLM turn)")
    p_interview.add_argument("session_id")
    p_interview.add_argument("--ask", help="the PM's question", default=None)
    p_interview.set_defaults(func=cmd_interview)
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
