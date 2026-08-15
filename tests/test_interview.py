"""Task 7: grounded interview node.

The live "same question 5x parses every time" check needs a real FIREWORKS_API_KEY
and is a deferred live verification. Offline we prove: the schema matches README §6,
the chain BUILDS against the installed langchain-fireworks (real API wiring), and
ask_ghost's post-processing (off-schema guard + unknowns enforcement) is correct.
"""
import pytest

import ghost


def _reply(reply="I left at shipping.", grounding=None, unknowns="Can't tell why."):
    if grounding is None:
        grounding = [
            ghost.GroundingItem(
                event_index=3, observed="idle 124s on shipping_zip",
                inference="maybe hesitating over cost", confidence=0.5,
            )
        ]
    return ghost.GhostReply(reply=reply, grounding=grounding, unknowns=unknowns)


class _StubChain:
    def __init__(self, out):
        self._out = out

    def invoke(self, _inputs):
        return self._out


# --- Schema matches README §6 --------------------------------------------------
def test_reply_schema_shape():
    dumped = _reply().model_dump()
    assert set(dumped) == {"reply", "grounding", "unknowns"}
    assert set(dumped["grounding"][0]) == {"event_index", "observed", "inference", "confidence"}


# --- Chain builds against the INSTALLED langchain-fireworks (real API wiring) ---
def test_ghost_chain_builds_offline(monkeypatch):
    monkeypatch.setenv("FIREWORKS_API_KEY", "dummy")  # validated at construction, not call
    ghost.ghost_chain.cache_clear()
    chain = ghost.ghost_chain()
    assert hasattr(chain, "invoke")
    ghost.ghost_chain.cache_clear()


# --- ask_ghost post-processing -------------------------------------------------
def test_ask_ghost_returns_prd_shape(monkeypatch):
    monkeypatch.setattr(
        ghost, "ghost_chain",
        lambda: _StubChain({"parsed": _reply(), "parsing_error": None}),
    )
    result = ghost.ask_ghost({"session_id": "user_4028", "events": []}, "why?")
    assert set(result) == {"reply", "grounding", "unknowns"}
    assert result["grounding"][0]["event_index"] == 3


def test_ask_ghost_raises_on_off_schema(monkeypatch):
    monkeypatch.setattr(
        ghost, "ghost_chain",
        lambda: _StubChain({"parsed": None, "parsing_error": "boom"}),
    )
    with pytest.raises(ValueError, match="off-schema"):
        ghost.ask_ghost({"session_id": "user_4028", "events": []}, "why?")


def test_ask_ghost_fills_empty_unknowns(monkeypatch):
    monkeypatch.setattr(
        ghost, "ghost_chain",
        lambda: _StubChain({"parsed": _reply(unknowns="   "), "parsing_error": None}),
    )
    result = ghost.ask_ghost({"session_id": "user_4028", "events": []}, "why?")
    assert result["unknowns"] == ghost.DEFAULT_UNKNOWNS


def test_interview_uses_json_schema_not_json_mode():
    # Guard the api-notes finding: json_mode drops the schema on Fireworks.
    import inspect
    src = inspect.getsource(ghost.ghost_chain)
    assert 'method="json_schema"' in src
    assert 'method="json_mode"' not in src
