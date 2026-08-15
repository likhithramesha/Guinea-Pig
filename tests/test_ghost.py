"""Unit tests for the core memory loop (tasks 2-6).

The DB-backed tests inject a mongomock client into the SAME functions the CLI
calls, so they prove the update-operator logic (idempotency, count derivation,
field rule-match) without a live server. They deliberately do NOT claim to prove
cross-process persistence — that is a property of real Atlas and is verified live
once MONGO_URI is set (task 5's two-process check).
"""
import mongomock
import pytest

import ghost
from seed_data import SESSIONS, DECOY_SESSION_ID


@pytest.fixture
def db():
    return mongomock.MongoClient()["ghost_test"]


@pytest.fixture
def seeded_db(db):
    ghost.seed_sessions(db)
    return db


# --- Task 4: pure feature extraction (no I/O) ---------------------------------
def test_user_4028_matches_signature():
    session = next(s for s in SESSIONS if s["session_id"] == "user_4028")
    assert ghost.extract_features(session) == ghost.KNOWN_SIGNATURE
    assert ghost.exhibits_known_friction(session) is True


def test_user_5091_matches_signature():
    session = next(s for s in SESSIONS if s["session_id"] == "user_5091")
    assert ghost.extract_features(session) == ghost.KNOWN_SIGNATURE
    assert ghost.exhibits_known_friction(session) is True


def test_decoy_does_not_match():
    session = next(s for s in SESSIONS if s["session_id"] == DECOY_SESSION_ID)
    feats = ghost.extract_features(session)
    assert feats["has_long_idle_on_field"] is False
    assert feats["has_rapid_backclicks"] is False
    assert ghost.exhibits_known_friction(session) is False


def test_idle_below_threshold_does_not_count():
    session = {"funnel_stage": "checkout", "events": [
        {"type": "idle", "field": "shipping_zip", "idle_ms": ghost.IDLE_MS_THRESHOLD - 1},
    ]}
    assert ghost.extract_features(session)["has_long_idle_on_field"] is False


def test_idle_without_field_does_not_count():
    session = {"funnel_stage": "checkout", "events": [
        {"type": "idle", "idle_ms": 999_000},
    ]}
    assert ghost.extract_features(session)["has_long_idle_on_field"] is False


def test_backclick_below_min_count_does_not_count():
    session = {"funnel_stage": "checkout", "events": [
        {"type": "back_click", "rapid": True, "count": ghost.RAPID_BACKCLICK_MIN_COUNT - 1},
    ]}
    assert ghost.extract_features(session)["has_rapid_backclicks"] is False


# --- Confidence formula --------------------------------------------------------
def test_confidence_starts_at_055_and_rises():
    assert ghost.compute_confidence(1) == 0.55
    assert ghost.compute_confidence(2) == 0.70
    assert ghost.compute_confidence(1) < ghost.compute_confidence(3)


def test_confidence_is_capped():
    assert ghost.compute_confidence(100) == 0.95


# --- Task 2: seeding is idempotent --------------------------------------------
def test_seed_inserts_three(db):
    assert ghost.seed_sessions(db) == 3
    assert db.sessions.count_documents({}) == 3


def test_seed_is_idempotent(db):
    ghost.seed_sessions(db)
    ghost.seed_sessions(db)
    ghost.seed_sessions(db)
    assert db.sessions.count_documents({}) == 3


# --- Task 3: reset-demo is deterministic --------------------------------------
def test_reset_demo_empties_patterns_and_reseeds(seeded_db):
    ghost.write_memory(seeded_db, ghost.load_session(seeded_db, "user_4028"))
    assert seeded_db.patterns.count_documents({}) == 1
    ghost.reset_demo(seeded_db)
    assert seeded_db.patterns.count_documents({}) == 0
    assert seeded_db.sessions.count_documents({}) == 3


def test_reset_demo_is_deterministic(seeded_db):
    ghost.reset_demo(seeded_db)
    first = list(seeded_db.sessions.find({}, {"_id": 0}).sort("session_id", 1))
    ghost.reset_demo(seeded_db)
    second = list(seeded_db.sessions.find({}, {"_id": 0}).sort("session_id", 1))
    assert first == second


# --- Task 5: idempotent corroboration -----------------------------------------
def test_write_memory_creates_pattern_with_count_one(seeded_db):
    pattern = ghost.write_memory(seeded_db, ghost.load_session(seeded_db, "user_4028"))
    assert pattern["signature"] == "checkout_zip_hesitation_backout"
    assert pattern["corroboration_count"] == 1
    assert pattern["corroborating_sessions"] == ["user_4028"]
    assert pattern["confidence"] == 0.55


def test_replaying_same_session_does_not_double_count(seeded_db):
    session = ghost.load_session(seeded_db, "user_4028")
    for _ in range(3):
        ghost.write_memory(seeded_db, session)
    doc = seeded_db.patterns.find_one({"signature": "checkout_zip_hesitation_backout"})
    assert doc["corroboration_count"] == 1
    assert doc["corroborating_sessions"] == ["user_4028"]


def test_distinct_sessions_raise_count_and_confidence(seeded_db):
    ghost.write_memory(seeded_db, ghost.load_session(seeded_db, "user_4028"))
    pattern = ghost.write_memory(seeded_db, ghost.load_session(seeded_db, "user_5091"))
    assert pattern["corroboration_count"] == 2
    assert sorted(pattern["corroborating_sessions"]) == ["user_4028", "user_5091"]
    assert pattern["confidence"] == 0.70


def test_decoy_distills_no_pattern(seeded_db):
    result = ghost.write_memory(seeded_db, ghost.load_session(seeded_db, DECOY_SESSION_ID))
    assert result is None
    assert seeded_db.patterns.count_documents({}) == 0


# --- Task 6: pre-diagnosis on load (the memory hit that changes behavior) ------
def test_unseen_session_is_prediagnosed_after_write(seeded_db):
    # Corroborate from user_4028, then load the never-written user_5091.
    ghost.write_memory(seeded_db, ghost.load_session(seeded_db, "user_4028"))
    unseen = ghost.load_session(seeded_db, "user_5091")
    assert "user_5091" not in seeded_db.patterns.find_one({})["corroborating_sessions"]
    match = ghost.detect_known_patterns(seeded_db, unseen)
    assert match is not None
    assert match["signature"] == "checkout_zip_hesitation_backout"


def test_decoy_is_not_prediagnosed(seeded_db):
    ghost.write_memory(seeded_db, ghost.load_session(seeded_db, "user_4028"))
    decoy = ghost.load_session(seeded_db, DECOY_SESSION_ID)
    assert ghost.detect_known_patterns(seeded_db, decoy) is None


def test_no_pattern_before_any_write(seeded_db):
    session = ghost.load_session(seeded_db, "user_5091")
    assert ghost.detect_known_patterns(seeded_db, session) is None


def test_prediagnosis_banner_is_honest(seeded_db):
    ghost.write_memory(seeded_db, ghost.load_session(seeded_db, "user_4028"))
    pattern = ghost.detect_known_patterns(
        seeded_db, ghost.load_session(seeded_db, "user_5091")
    )
    banner = ghost.format_prediagnosis(pattern)
    assert "checkout_zip_hesitation_backout" in banner
    # Honest naming: never claims a shipping COST the telemetry does not show.
    assert "shipping-cost" not in banner.lower()
    assert "sticker shock" not in banner.lower()


def test_load_path_does_not_import_an_llm(seeded_db):
    # The pre-diagnosis path must not touch the model. Guard structurally: running
    # a full load+detect leaves no langchain/fireworks module loaded by our code.
    import sys
    ghost.write_memory(seeded_db, ghost.load_session(seeded_db, "user_4028"))
    ghost.detect_known_patterns(seeded_db, ghost.load_session(seeded_db, "user_5091"))
    assert not any("fireworks" in m for m in sys.modules)
