"""API tests for the web server. mongomock for the DB, stubbed ask_ghost for the
LLM — so the HTTP contract is verified without a live server or key."""
import mongomock
import pytest
from fastapi.testclient import TestClient

import ghost
import serve


@pytest.fixture
def client(monkeypatch):
    db = mongomock.MongoClient()["ghost_test"]
    ghost.seed_sessions(db)
    monkeypatch.setattr(serve, "_DB", db)  # inject the shared client
    monkeypatch.setattr(
        ghost, "ask_ghost",
        lambda *a, **k: {
            "reply": "I stalled at shipping.",
            "grounding": [{"event_index": 3, "observed": "idle", "inference": "hesitated", "confidence": 0.5}],
            "unknowns": "Can't say why.",
        },
    )
    return TestClient(serve.app)


def test_patterns_empty_then_populated(client):
    assert client.get("/api/patterns").json()["data"] == []
    client.post("/api/interview/user_4028", json={"question": "why?"})
    pats = client.get("/api/patterns").json()["data"]
    assert len(pats) == 1
    assert pats[0]["signature"] == "checkout_zip_hesitation_backout"
    assert pats[0]["corroboration_count"] == 1


def test_session_pre_diagnosis_appears_after_learning(client):
    assert client.get("/api/session/user_5091").json()["data"]["pre_diagnosis"] is None
    client.post("/api/interview/user_4028", json={"question": "why?"})
    pd = client.get("/api/session/user_5091").json()["data"]["pre_diagnosis"]
    assert pd["signature"] == "checkout_zip_hesitation_backout"
    assert pd["corroboration_count"] == 1


def test_interview_returns_grounded_and_ticks_count(client):
    client.post("/api/interview/user_4028", json={"question": "why?"})
    data = client.post("/api/interview/user_5091", json={"question": "shipping?"}).json()["data"]
    assert data["grounded"]["grounding"][0]["event_index"] == 3
    assert data["pattern"]["corroboration_count"] == 2
    assert data["pattern"]["confidence"] == 0.70


def test_unknown_session_404(client):
    assert client.get("/api/session/nope").status_code == 404
    assert client.post("/api/interview/nope", json={"question": "hi"}).status_code == 404


def test_empty_question_rejected(client):
    assert client.post("/api/interview/user_4028", json={"question": ""}).status_code == 422


def test_reset_clears_patterns(client):
    client.post("/api/interview/user_4028", json={"question": "why?"})
    client.post("/api/reset")
    assert client.get("/api/patterns").json()["data"] == []


def test_index_serves_html(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "checkout_zip_hesitation_backout" in r.text
    assert "shipping_surprise" not in r.text  # honesty guard
