"""Task 8: terminal rendering. Pure — no Mongo, no LLM."""
import ghost
from seed_data import SESSIONS

USER_4028 = next(s for s in SESSIONS if s["session_id"] == "user_4028")


def test_cited_events_are_marked():
    grounding = [{"event_index": 3, "observed": "idle 124s", "confidence": 0.5}]
    out = ghost.render_timeline(USER_4028, grounding)
    cited_line = next(l for l in out.splitlines() if "[3]" in l)
    assert cited_line.lstrip().startswith("►")


def test_uncited_events_are_not_marked():
    grounding = [{"event_index": 3, "observed": "idle", "confidence": 0.5}]
    out = ghost.render_timeline(USER_4028, grounding)
    for line in out.splitlines():
        if "[3]" not in line and line.strip().startswith("["):
            assert "►" not in line


def test_confidence_is_shown_on_cited_line():
    grounding = [{"event_index": 3, "observed": "idle on shipping_zip", "confidence": 0.42}]
    out = ghost.render_timeline(USER_4028, grounding)
    cited_line = next(l for l in out.splitlines() if "[3]" in l)
    assert "0.42" in cited_line
    assert "idle on shipping_zip" in cited_line


def test_no_grounding_marks_nothing():
    out = ghost.render_timeline(USER_4028)
    assert "►" not in out
    # every event still rendered
    assert out.count("t+") == len(USER_4028["events"])


def test_describe_event_handles_heterogeneous_types():
    assert "shipping_zip" in ghost.describe_event(
        {"type": "idle", "field": "shipping_zip", "idle_ms": 124000}
    )
    assert "124s" in ghost.describe_event(
        {"type": "idle", "field": "shipping_zip", "idle_ms": 124000}
    )
    assert "×3" in ghost.describe_event({"type": "back_click", "rapid": True, "count": 3})
    assert "/cart" in ghost.describe_event({"type": "page_view", "page": "/cart"})
    assert "42" in ghost.describe_event({"type": "purchase", "order_total": 42.0})
