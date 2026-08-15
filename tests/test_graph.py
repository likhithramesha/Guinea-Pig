"""Task 9: LangGraph wiring.

Graph logic is verified offline with InMemorySaver (mongomock cannot back
MongoDBSaver — pymongo 4.16 `sort` kwarg, per .context/api-notes.md §5) and a
stubbed ask_ghost. The full run against real Atlas + Fireworks is a deferred live
verification (needs FIREWORKS_API_KEY). The pause half is separately verified live.
"""
import mongomock
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

import ghost


@pytest.fixture
def db():
    d = mongomock.MongoClient()["ghost_test"]
    ghost.seed_sessions(d)
    return d


def _cfg(thread):
    return {"configurable": {"thread_id": thread}}


def _stub_reply(*_a, **_k):
    return {
        "reply": "I bailed at the shipping step.",
        "grounding": [
            {"event_index": 3, "observed": "idle on shipping_zip", "inference": "hesitating", "confidence": 0.5}
        ],
        "unknowns": "I can't tell you why I paused.",
    }


# --- Pause half (no LLM): pre-diagnosis surfaces, then the graph waits ----------
def test_graph_pauses_at_interview_with_prediagnosis(db):
    ghost.write_memory(db, ghost.load_session(db, "user_4028"))  # seed a pattern
    graph = ghost.build_graph(db, InMemorySaver())
    cfg = _cfg("t-pause")
    paused = graph.invoke({"session_id": "user_5091"}, cfg)
    assert "__interrupt__" in paused
    assert "checkout_zip_hesitation_backout" in paused["pre_diagnosis"]
    assert graph.get_state(cfg).next == ("interview_turn",)
    # write_memory has NOT run — user_5091 not yet corroborated
    doc = db.patterns.find_one({"signature": "checkout_zip_hesitation_backout"})
    assert doc["corroborating_sessions"] == ["user_4028"]


def test_graph_pauses_without_calling_llm(db, monkeypatch):
    monkeypatch.setattr(ghost, "ask_ghost", lambda *a, **k: pytest.fail("LLM called before resume"))
    graph = ghost.build_graph(db, InMemorySaver())
    graph.invoke({"session_id": "user_4028"}, _cfg("t-nollm"))  # pauses; no exception


# --- Full run (stubbed LLM): resume → distill → write --------------------------
def test_full_run_corroborates_pattern(db, monkeypatch):
    monkeypatch.setattr(ghost, "ask_ghost", _stub_reply)
    graph = ghost.build_graph(db, InMemorySaver())
    cfg = _cfg("t-full")
    graph.invoke({"session_id": "user_4028"}, cfg)
    out = graph.invoke(Command(resume="why did you leave?"), cfg)
    assert out["memory_written"] is True
    assert out["corroboration_count"] == 1
    assert out["grounded"]["reply"] == "I bailed at the shipping step."


def test_two_interviews_tick_count(db, monkeypatch):
    monkeypatch.setattr(ghost, "ask_ghost", _stub_reply)
    graph = ghost.build_graph(db, InMemorySaver())
    for i, sid in enumerate(("user_4028", "user_5091")):
        cfg = _cfg(f"t-{i}")
        graph.invoke({"session_id": sid}, cfg)
        out = graph.invoke(Command(resume="why?"), cfg)
    assert out["corroboration_count"] == 2


def test_decoy_run_writes_nothing(db, monkeypatch):
    monkeypatch.setattr(ghost, "ask_ghost", _stub_reply)
    graph = ghost.build_graph(db, InMemorySaver())
    cfg = _cfg("t-decoy")
    graph.invoke({"session_id": "user_7734"}, cfg)
    out = graph.invoke(Command(resume="why?"), cfg)
    assert out["memory_written"] is False
    assert db.patterns.count_documents({}) == 0


def test_transcript_accumulates_every_node(db, monkeypatch):
    monkeypatch.setattr(ghost, "ask_ghost", _stub_reply)
    graph = ghost.build_graph(db, InMemorySaver())
    cfg = _cfg("t-trace")
    graph.invoke({"session_id": "user_4028"}, cfg)
    out = graph.invoke(Command(resume="why?"), cfg)
    nodes = [t["node"] for t in out["transcript"]]
    assert nodes == [
        "load_session", "detect_known_patterns", "interview_turn",
        "distill_pattern", "write_memory",
    ]
