# Prompt Playbook — One Task at a Time, Start to Finish

This is the sequence of prompts to hand your coding agent, phase by phase, following the build order in `agent-coding-brief.md`. Give that brief to the agent first as project context — everything below assumes it already has that.

**How to use this:** paste one phase's prompt, let the agent respond with its plan, review the plan before saying "proceed," then let it work. After each phase, run the adversarial review prompt (near the end of this file) in a **fresh session** before moving to the next phase. Don't skip ahead even if the agent offers to.

---

## Phase 0 — Scaffolding

```
We're starting implementation of the agent trust and verification layer described in
the project brief. This message covers Phase 0 only: scaffolding.

Do not write any application logic yet. Your task:
1. Create the full repository folder structure exactly as defined in the brief's
   Repository Structure section.
2. Create docker-compose.yml bringing up Postgres and Redis.
3. Create pyproject.toml with base dependencies (fastapi, pytest, ruff, mypy).
4. Every Python module should exist as a stub: a docstring describing its
   responsibility (pulled from the brief) and nothing else — no real logic yet.
5. api/main.py should boot a FastAPI app with all routes stubbed (placeholder
   responses, not real behavior).

Before writing anything, give me the exact list of files you'll create and confirm
it matches the brief's structure. Wait for my confirmation before proceeding.

Definition of done: `docker-compose up` succeeds, the FastAPI app boots without
errors, and `ruff check` and `mypy` both pass on the stub code.

Stop after this phase. Do not begin Phase 1 without me confirming.
```

---

## Phase 1 — Interception + Rule Engine (One Narrow Slice)

```
Phase 1: interception + rule engine, one narrow slice.

Scope — you may only create/edit files under: interception/, policy/,
tests/unit/test_policy_engine.py, tests/integration/mock_systems/,
tests/integration/test_pipeline_end_to_end.py.

Before writing code, give me a short plan: what the mock system of record looks
like, what the one adapter does, and the 2-3 hardcoded rules you'll implement —
state them in plain English first (e.g. "a claim amount can't exceed the policy
limit"). Wait for my confirmation.

Test-first: write the failing unit tests for each rule before implementing
policy/engine.py. Then write the failing end-to-end test showing an action being
intercepted and either passed through or blocked. Only then write the logic to
make them pass.

Gates before you call this done: ruff check, mypy, and pytest all pass. Add at
least one Hypothesis-based property test for the rule engine's boundary values
(e.g. amount exactly at the limit, one cent over).

Definition of done: the end-to-end test passes showing intercept → rule check →
pass/block, plus a passing unit test per rule, plus the Hypothesis boundary test.

Stop after this phase. Don't touch ledger/, reviewer/, or scoring/ yet.
```

---

## Phase 2 — Audit Ledger

```
Phase 2: audit ledger.

Scope — you may only create/edit files under: ledger/,
tests/unit/test_ledger_integrity.py, and the minimal wiring in api/main.py needed
to persist a decision from Phase 1 into the ledger.

Before writing code, give me the exact schema for an audit record (fields, types)
and explain how the hash chain works — what gets hashed, what's carried forward
from the previous record. Wait for my confirmation.

This is append-only, permanently — no update or delete method should exist on
ledger/store.py, not even for tests. If a test needs to simulate a correction, it
appends a new record; it never mutates an old one.

Write the tampering test first: deliberately corrupt a stored record and assert
the hash chain catches it. That test should fail before chaining is implemented,
and pass once it is.

Gates: ruff check, mypy, pytest all pass, including the tampering test.

Definition of done: every decision from Phase 1 is now written to the ledger, and
the tampering test passes.

Stop after this phase. Don't touch reviewer/ or scoring/ yet.
```

---

## Phase 3 — Adversarial Reviewer + Eval Harness

```
Phase 3: adversarial reviewer + eval harness.

Scope — you may only create/edit files under: reviewer/, tests/eval/,
.github/workflows/eval.yml.

Before writing code, give me the plan for the reviewer's prompt (what it's told
to look for, what structured output it returns — verdict plus reasoning, not just
a score) and the initial 20-30 labeled cases for reviewer_dataset.jsonl (a mix of
clearly-fine, clearly-bad, and a few genuinely ambiguous actions). Wait for my
confirmation on the dataset before implementing the reviewer itself.

Write test_reviewer_calibration.py first — it runs the reviewer against every
case and reports precision/recall. It's expected to fail or score low before the
reviewer exists.

Do not tune the dataset to make the reviewer look good. If precision/recall comes
back low, report it honestly rather than adjusting labels to inflate the number.

Gates: ruff check, mypy, pytest, plus the eval script producing an actual
precision/recall number — not a placeholder.

Definition of done: you can tell me the reviewer's actual precision and recall
against the labeled set.

Stop after this phase. Don't touch scoring/ yet.
```

---

## Phase 4 — Confidence Scoring + Escalation Routing

```
Phase 4: confidence scoring + escalation routing.

Scope — you may only create/edit files under: scoring/,
tests/unit/test_scoring.py, and updates to
tests/integration/test_pipeline_end_to_end.py.

Before writing code, give me the plan for how confidence.py combines the rule
engine's pass/fail signal with the reviewer's verdict into one score, and state
the actual threshold numbers for auto-approve / escalate / block — don't leave
them vague. Wait for my confirmation.

Write boundary tests first: one test just above and one just below each
threshold, for all three outcomes. Then implement router.py to make them pass.

Update the end-to-end test so it exercises all three outcomes against the mock
system, not just one path.

Gates: ruff check, mypy, pytest, including all boundary tests and the expanded
end-to-end test.

Definition of done: all three outcomes are demonstrated end to end with passing
boundary tests.

Stop after this phase. Don't touch feedback/ yet.
```

---

## Phase 5 — Feedback Loop

```
Phase 5: feedback loop.

Scope — you may only create/edit files under: feedback/, and any test file
needed to demonstrate recalibration.

Before writing code, give me the plan for what an "outcome" looks like as a data
structure, and how it flows back into either the rule set or the confidence
scorer. Wait for my confirmation.

Write the test first: simulate a flagged case, record a human correction ("this
was actually fine" / "this was actually bad"), and assert that a repeat of a
similar case produces a measurably different confidence score afterward.

Gates: ruff check, mypy, pytest, including the recalibration test.

Definition of done: a corrected outcome measurably shifts the scorer's behavior
on a repeat test case, demonstrated in a test — not just asserted in prose.

This is the last defined phase. After this, stop and give me a full summary: what's
implemented, what's still a placeholder, and what you'd flag as needing real
customer input before this goes anywhere near production data.
```

---

## Adversarial Review — Run This After Every Phase, in a Fresh Session

```
Fresh session — paste the diff from the phase just completed and the exact
prompt that was given for it. Then ask:

Here is a diff from an agent completing [phase name]. Here is the plan and
constraints it was given. Review the diff against the plan only — don't just
judge whether the code looks fine in isolation. Specifically flag:
1. Any file touched outside the stated scope.
2. Any logic that wasn't part of the stated plan.
3. Any test that was skipped, weakened, or deleted rather than made to pass.
4. Any violation of the project's non-negotiables (see the brief).
Be adversarial — your job is to find the problem, not confirm there isn't one.
```

Don't skip this because a phase "seems fine." The whole point of an independent adversarial pass is that it catches what the same context that wrote the code is inclined to agree with.

---

## Reusable Template — For Any Task Beyond These Six Phases

```
Task: [one sentence describing the specific, narrow thing to build]

Scope — you may only create/edit files under: [explicit file/folder list].

Before writing code, give me a short plan: [what you need to see before
approving — e.g. the data model, the rule logic in plain English, the
threshold values]. Wait for my confirmation.

Test-first: write the failing test(s) before the implementation. Only then
write the logic to make them pass.

Gates before you call this done: ruff check, mypy, and pytest all pass.
[Add hypothesis/semgrep/eval-specific gates if relevant to this task.]

Definition of done: [one concrete, checkable condition — not "it works," but
something a test can actually confirm].

Stop after this task. Don't proceed to [next thing] without me confirming.
```

Every prompt in this file is a version of that same template. If a task doesn't fit cleanly into it, that's usually a sign the task itself is still too big and needs to be split further before handing it to the agent.
