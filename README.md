# Stalky

# PRD — Ghost in the Clickstream
### A UX-friction detective that remembers every user it's interviewed

**MongoDB Persistent Context Sprint · "No Cold Start" · 2-hour build**
Stack: LangGraph + MongoDB Atlas + Fireworks AI (LLM)

---

## 1. One-liner

You interview the "ghost" of a churned user — reconstructed strictly from their
real telemetry — to find out where your product frustrated them. But the agent
doesn't start cold each time: it **accumulates a library of friction patterns
across every interview**, so the *next* churned session it sees gets
**pre-diagnosed the moment it loads**, before you ask a single question.

That pre-diagnosis-across-a-restart is the entire pitch. Everything else serves it.

---

## 2. What this is NOT (read first — these are auto-DQ / point-loss traps)

- **NOT a dashboard app.** "Dashboard-first" is an automatic disqualifier. The
  UI is a terminal (or the thinnest possible web view). The *memory* is the star.
- **NOT basic RAG.** We are not doing Q&A over documents. The agent forms,
  corroborates, and reuses **hypotheses that change its diagnostic behavior**.
  Frame it that way out loud.
- **NOT first-person testimony as truth.** The ghost is a *grounded* persona: it
  cites the telemetry behind every claim and is allowed to say "I don't know why
  I paused there." Uncited motive = confabulation = a judge's easiest kill shot.

---

## 3. The "No Cold Start" magic moment (the whole demo)

**Run 1 — the agent is naive.**
Interview `user_4028` (abandoned checkout). The agent has zero patterns. It reads
the telemetry, grounds a hypothesis ("rapid back-clicks + 124s idle on the
shipping field → likely shipping-cost surprise, confidence 0.55"), and on
interview close **distills a friction pattern** and writes it to the `patterns`
collection: `checkout_shipping_surprise`, corroboration_count = 1.

**Kill the process.** "The context window is gone. A normal agent forgets
everything it just learned about my product."

**Run 2 — the agent remembers.**
Load `user_5091` — a session it has **never seen**, but whose telemetry matches
the signature. On load, *before any interview*, the agent prints:

> ⚠️ This session matches a friction pattern I've diagnosed before —
> `checkout_shipping_surprise` (seen in 1 prior session, confidence 0.55).
> Predicted cause: sticker shock at the shipping step. Want me to confirm?

You interview to confirm → corroboration_count → 2, confidence rises. Show the
`patterns` doc's count tick up live in Atlas Compass.

**The behavior changed across a restart:** Run 1 it had to investigate from
scratch; Run 2 it pattern-matched instantly. That is impossible with a context
window and trivial with MongoDB. That's your 55% (Creativity + Live Demo).

---

## 4. Scope — MVP vs cut list (be ruthless; you have 2 hours)

**MVP — must ship (in priority order):**
1. `sessions` collection seeded with 3 hand-authored polymorphic sessions
   (two share the `checkout_shipping_surprise` signature; one is a decoy).
2. `patterns` collection + upsert-with-corroboration logic.
3. Grounded interview: LLM reply that separates observed vs inferred, cites
   event indices, attaches confidence.
4. **Pattern pre-detection on session load** (the memory read that changes
   behavior) — this is the non-negotiable core.
5. Restart-proof execution: each run is a fresh process; state lives only in Atlas.
6. Terminal rendering that marks cited events (e.g. `►`).

**Stretch — only if ahead of schedule:**
- Atlas **Vector Search** for fuzzy session→pattern matching (MVP can rule-match
  on signature fields; vector is the upgrade and a genuine tech-score win — see §5).
- Minimal HTML timeline with highlighted events.
- A second live corroborating interview to bump the count on stage.

**Explicitly cut:** auth, real telemetry ingestion, multi-product support, any
polished dashboard, session-recording playback. None of it earns points; all of
it eats your clock.

---

## 5. Architecture

### 5.1 Collections

**`sessions`** — showcases MongoDB's polymorphic schema (the "irregular data in
one collection" story). Events are heterogeneous in one array:
```json
{
  "session_id": "user_4028",
  "outcome": "abandoned_cart",
  "funnel_stage": "checkout",
  "events": [
    { "t": 0,    "type": "page_view",   "page": "/cart" },
    { "t": 4200, "type": "click",       "target": "checkout_btn" },
    { "t": 5100, "type": "form_focus",  "field": "shipping_zip" },
    { "t": 129000,"type": "idle",       "field": "shipping_zip", "idle_ms": 124000 },
    { "t": 131000,"type": "back_click", "rapid": true, "count": 3 },
    { "t": 134000,"type": "exit",       "page": "/cart" }
  ]
}
```
Note how `idle`, `back_click`, and `form_focus` carry totally different fields in
the same array — that's the MongoDB flexibility beat, say it on stage.

**`patterns`** — the persistent memory. THIS is what makes it "No Cold Start":
```json
{
  "signature": "checkout_shipping_surprise",
  "description": "Users stall on the shipping field, then rapidly back out.",
  "telemetry_signature": {
    "funnel_stage": "checkout",
    "has_long_idle_on_field": true,
    "has_rapid_backclicks": true
  },
  "corroborating_sessions": ["user_4028"],
  "corroboration_count": 1,
  "confidence": 0.55,
  "embedding": [ /* stretch: for vector match */ ],
  "updated_at": "..."
}
```

### 5.2 Where memory lives (the #1 way this build silently fails)

- **`patterns` is GLOBAL to the product, keyed by signature — NOT thread-scoped.**
  It must be readable by a brand-new session in a brand-new process.
- The **LangGraph MongoDBSaver checkpointer** is *thread-scoped* and handles the
  within-interview turn state only. Do **not** try to carry patterns in
  checkpointer state — a new session is a new thread and wouldn't see them.
- Rule of thumb: checkpointer = "resume this conversation"; `patterns` collection
  = "remember what I learned about the product." The demo's wow comes from the
  second one.

### 5.3 LangGraph node graph

```
load_session
   → detect_known_patterns   (READ patterns; the behavior-changing memory hit)
   → [pre_diagnosis printed if match found]
   → interview_turn          (grounded LLM reply, loops per user question)
   → distill_pattern         (on interview close)
   → write_memory            (UPSERT pattern: append session, count++, recompute confidence)
```
- `detect_known_patterns`: match the loaded session's signature fields against
  `patterns`. MVP = field rule-match; stretch = vector search on an embedding of
  the session's behavioral summary.
- `write_memory`: `update_one({signature}, {$addToSet: corroborating_sessions,
  $inc: {corroboration_count: 1}, $set: {confidence, updated_at}}, upsert=True)`.
  Confidence rises with corroboration — visible memory *evolution*, not just
  storage.

### 5.4 Tech → judging-criteria map (say these explicitly to judges)

- **No Cold Start (theme):** `patterns` collection pre-diagnoses unseen sessions
  after a process restart.
- **MongoDB depth (25%):** polymorphic `sessions` schema + evolving `patterns`
  memory + (stretch) Vector Search for fuzzy pattern recall + LangGraph
  MongoDBSaver checkpointer.
- **Creativity (35%):** interviewing a grounded "ghost" that gets smarter about
  your product every session.
- **Impact (20%):** a PM tool that turns thousands of dead sessions into a
  self-corroborating, ever-sharpening friction map.

---

## 6. The grounding contract (anti-confabulation — non-negotiable)

The interview LLM call MUST return structured output, not free prose. Prompt it
to return JSON:
```json
{
  "reply": "First-person, in-character answer to the PM's question.",
  "grounding": [
    {
      "event_index": 3,
      "observed": "You were idle on the shipping field for 124 seconds.",
      "inference": "Possibly hesitating over cost — but could be a distraction.",
      "confidence": 0.5
    }
  ],
  "unknowns": "I can't actually tell you WHY I paused — the data only shows that I did."
}
```
- The frontend highlights every `event_index` in `grounding` on the timeline.
  This is why grounding earns its keep: it *is* the timeline feature.
- Force the model to populate `unknowns` when motive isn't in the data. A ghost
  that admits ignorance is more credible to a PM than one that always "knows."
- Use tool-calling / JSON mode. Do NOT regex prose back onto events — you will
  lose an hour and it will be flaky.

---

## 7. Partner tech

- **LangGraph:** the node graph above; MongoDBSaver checkpointer for interview
  threads. This is the framework mandate, satisfied for its actual purpose.
- **Fireworks AI (optional, recommended):** `from langchain_fireworks import
  ChatFireworks`, a fast model (e.g. a Llama-3.1-70B instruct endpoint) for both
  the grounded interview turns and the pattern-distillation call. Low latency
  keeps the live interview snappy.
- No ElevenLabs (not chasing the voice prize — keep surface area small).

---

## 8. Two-hour execution timeline

| Time | Task | De-risks |
|---|---|---|
| 0:00–0:20 | Atlas cluster up; `MONGO_URI` + Fireworks key set; author & insert the 3 seed sessions. | Connection + data. |
| 0:20–0:45 | `detect_known_patterns` + `write_memory` (upsert/corroboration). Prove a pattern writes and reads back across two separate `python` invocations. | **The core memory loop — do this before the LLM.** |
| 0:45–1:15 | Grounded interview node: JSON contract, event citations, confidence. Test the exact demo question 5× for stable output. | Confabulation + flaky output. |
| 1:15–1:35 | Pre-diagnosis-on-load wiring; terminal rendering with `►` on cited events. | The visible wow. |
| 1:35–1:50 | Point Compass at `patterns`; script Run 1 / Run 2 as verbatim commands. | Live-demo determinism. |
| 1:50–2:00 | Rehearse the 60 seconds twice. Nothing else. | Everything. |

**If you fall behind, cut in this order:** HTML timeline → vector search →
second live interview. Never cut: pre-detection-on-load, the restart, or the
grounding contract.

---

## 9. 60-second demo script

1. Compass open on `patterns` — **empty**. "Fresh detective. Knows nothing about
   my product."
2. `python ghost.py interview user_4028` → ghost answers, cited events light up
   with `►`, confidence shown. A `patterns` doc appears in Compass live.
3. **Kill the process.** "Context gone. Everything a normal agent forgets."
4. `python ghost.py load user_5091` (never-seen session) → **before any
   question**, it prints the ⚠️ pre-diagnosis matching the known pattern.
   "It recognized a session it has never seen — because it remembered the last
   one, from a dead process."
5. Confirm via one question → `corroboration_count` ticks 1 → 2 in Compass.
   "Same code. It's not starting cold — it's getting sharper every session."

---

## 10. Risk register

| Risk | Likelihood | Mitigation |
|---|---|---|
| Judges read it as "dashboard app" → DQ | Med | Terminal-first; open by naming the memory as the feature. |
| Ghost confabulates motive → credibility hit | Med | Grounding contract + forced `unknowns` field. |
| Circular data (you author sessions AND interpret them) | Med | Sessions are **fixed authored fixtures = ground truth**; the agent infers *patterns* from them, which is genuine inference, not recovering a planted story. Don't let the LLM generate the sessions. |
| MongoDBSaver constructor version drift | Low | Test in first 20 min; fallback `MongoDBSaver.from_conn_string(...)`. |
| Pre-detection doesn't fire on the demo session | High-impact | Hard-match `user_5091`'s signature fields to the seeded pattern; verify before rehearsal. |
| Read as basic RAG | Low-med | Emphasize corroboration + confidence evolution + behavior change, not retrieval. |

---

## 11. The one sentence that wins the room

> "Most agents wake up with amnesia every run. Mine wakes up already knowing
> the three ways my checkout has failed users before — and it flags the fourth
> one the moment it loads, from a process that had never seen it."
