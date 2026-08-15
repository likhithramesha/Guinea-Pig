# 60-Second Demo — Ghost in the Clickstream

The pitch: **the agent doesn't start cold.** Friction patterns live in MongoDB, so a
brand-new session in a brand-new process is pre-diagnosed the moment it loads —
across a process restart. That is impossible with a context window and trivial with
MongoDB.

Every command below is a **separate `python` process**. Nothing is held in memory
between them; all state lives in Atlas. That is the whole point.

---

## Setup (once, before you present)

```bash
cd adelaide
uv sync                      # deps
cp .env.example .env         # then fill MONGO_URI (+ FIREWORKS_API_KEY for the ghost narrative)
uv run python ghost.py reset-demo
```

Open **Compass** on your cluster → database `ghost` → collection `patterns`.
Leave it visible. It is **empty**.

---

## The two paths

- **Memory path (LLM-free, deterministic — this is the 55%):** `reset-demo` → `corroborate` → `load` → `corroborate`.
  Never touches Fireworks, so it cannot flake on stage.
- **Ghost narrative (needs `FIREWORKS_API_KEY`):** swap each `corroborate` for
  `interview` to get the grounded, first-person ghost with cited events (`►`).

Rehearse the memory path. Layer in `interview` only if the key is set and stable.

---

## Run 1 — the detective is naive

```bash
# Compass: patterns is EMPTY. "Fresh detective. Knows nothing about my product."

uv run python ghost.py corroborate user_4028
#   → Corroborated checkout_zip_hesitation_backout → count 1, confidence 0.55 ...
# Compass: a patterns doc appears, corroboration_count = 1.  ← say it out loud
```

> With a Fireworks key, use `uv run python ghost.py interview user_4028` instead —
> the ghost answers in the first person, cited events light up with `►`, and the
> same pattern doc is written on interview close.

## Kill the process

Nothing to kill literally — each command already exited. Say it plainly:

> "The context window is gone. A normal agent forgets everything it just learned
> about my product. Watch."

## Run 2 — the detective remembers

```bash
uv run python ghost.py load user_5091
#   → ⚠️  This session matches a friction pattern I've diagnosed before —
#         checkout_zip_hesitation_backout (seen in 1 prior session, confidence 0.55).
#         Predicted cause: Users stall on the shipping-zip field, then rapidly back out.
```

> "`user_5091` is a session it has **never seen** — a brand-new process that read
> the pattern a **dead** process wrote. It recognized the friction **before I asked
> a single question.**"

```bash
uv run python ghost.py corroborate user_5091
#   → Corroborated checkout_zip_hesitation_backout → count 2, confidence 0.70 ...
# Compass: corroboration_count ticks 1 → 2, confidence 0.55 → 0.70.  ← the live tick
```

> "Same code. It isn't starting cold — it's getting **sharper every session.**"

---

## The line that wins the room

> "Most agents wake up with amnesia every run. Mine wakes up already knowing how my
> checkout has failed users before — and it flags the next one the moment it loads,
> from a process that had never seen it."

## If a judge asks "how is this not just a cache?"

Two memories, two scopes (README §5.2):

- **`patterns`** — global to the product, keyed by signature. Survives restarts and
  pre-diagnoses **unseen** sessions. This is the "No Cold Start" beat.
- **LangGraph `MongoDBSaver` checkpointer** — per-interview thread state, so a
  paused interview resumes in a fresh process. Different scope, different job.

The agent **forms and corroborates hypotheses that change its behavior** (naive
investigation → instant pattern-match). It is not retrieval, and the count +
confidence **evolve** — visible live in Compass.

## Honesty note (pre-empts the confabulation kill-shot)

The pattern is named `checkout_zip_hesitation_backout`, not "shipping-cost surprise":
the telemetry shows hesitation on the zip field and a rapid back-out — it never
shows a displayed shipping cost. With the ghost interview, every claim cites an
event index and `unknowns` admits what the data can't explain.

## Reset between rehearsals

```bash
uv run python ghost.py reset-demo    # patterns emptied, sessions restored — deterministic
```
