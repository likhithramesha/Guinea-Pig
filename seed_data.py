"""Authored ground-truth session fixtures.

These are hand-written, NOT LLM-generated (README risk register: circular data).
The agent infers *patterns* from them; the sessions themselves are fixed truth.

Three sessions, all polymorphic (heterogeneous event fields in one array — the
MongoDB flexibility beat from README §5.1):

  user_4028  friction   — the canonical checkout-zip-hesitation-backout session.
  user_5091  friction   — a DIFFERENT session that shares the same behavioral
                          signature. Never interviewed in the demo; it is what the
                          agent pre-diagnoses on load "before a single question".
  user_7734  decoy      — same funnel_stage (checkout) but NO friction: fast fill,
                          converted. Distinguished only by behavior, not by stage,
                          so it exercises the feature extraction rather than a
                          cheap funnel_stage filter.
"""

SESSIONS = [
    {
        "session_id": "user_4028",
        "outcome": "abandoned_cart",
        "funnel_stage": "checkout",
        "events": [
            {"t": 0, "type": "page_view", "page": "/cart"},
            {"t": 4200, "type": "click", "target": "checkout_btn"},
            {"t": 5100, "type": "form_focus", "field": "shipping_zip"},
            {"t": 129000, "type": "idle", "field": "shipping_zip", "idle_ms": 124000},
            {"t": 131000, "type": "back_click", "rapid": True, "count": 3},
            {"t": 134000, "type": "exit", "page": "/cart"},
        ],
    },
    {
        "session_id": "user_5091",
        "outcome": "abandoned_cart",
        "funnel_stage": "checkout",
        "events": [
            {"t": 0, "type": "page_view", "page": "/checkout"},
            {"t": 2600, "type": "form_focus", "field": "shipping_zip"},
            {"t": 3400, "type": "keypress", "field": "shipping_zip", "keys": 2},
            {"t": 91400, "type": "idle", "field": "shipping_zip", "idle_ms": 88000},
            {"t": 93000, "type": "back_click", "rapid": True, "count": 4},
            {"t": 95200, "type": "form_focus", "field": "promo_code"},
            {"t": 97000, "type": "exit", "page": "/checkout"},
        ],
    },
    {
        "session_id": "user_7734",
        "outcome": "purchase",
        "funnel_stage": "checkout",
        "events": [
            {"t": 0, "type": "page_view", "page": "/cart"},
            {"t": 1800, "type": "click", "target": "checkout_btn"},
            {"t": 2400, "type": "form_focus", "field": "shipping_zip"},
            {"t": 3100, "type": "form_input", "field": "shipping_zip", "value": "94107"},
            {"t": 5200, "type": "click", "target": "place_order"},
            {"t": 6100, "type": "page_view", "page": "/confirmation"},
            {"t": 6300, "type": "purchase", "order_total": 42.0},
        ],
    },
]

# Convenience handles used by the demo script and tests.
FRICTION_SESSION_IDS = ("user_4028", "user_5091")
DECOY_SESSION_ID = "user_7734"
