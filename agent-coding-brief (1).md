# Project Brief — Hand This Entire File to Your Coding Agent

Copy everything below as your first message to the coding agent (Claude Code or similar). It's written to be self-contained — the agent shouldn't need anything else to understand what it's building and why.

---

## Mission

You are building the first version of an **agent trust and verification layer** — infrastructure that sits between an AI agent and the real-world systems it acts on (claims systems, ERPs, payment rails), and decides whether each proposed action is safe to execute automatically, needs a human to look at it, or should be blocked outright.

The product exists because AI agents are now capable enough to do real back-office work, but enterprises can't yet *prove* an agent did that work correctly and consistently in a way compliance and auditors will accept. This system is that proof layer. Every design decision should be made in service of one question: **could a skeptical auditor or compliance officer trust what this system says happened?**

---

## Why This Matters to How You Should Build It

This is not a typical CRUD app. Two things follow from that, and they should shape every decision you make, not just the ones explicitly called out below:

1. **Correctness and auditability outrank cleverness.** A boring, obviously-correct rule engine beats a elegant one that's hard to verify. If you're ever choosing between "simple and provably right" and "flexible and impressive," choose the former.
2. **Silent failure is the worst possible outcome.** An action that should have been blocked but wasn't, with no trace of why, is the single failure mode that kills this product's reason to exist. When in doubt, log more, not less, and escalate to a human rather than guess.

---

## System Architecture (What You're Building)

```
Agent proposes action
      │
      ▼
Interception layer   — every action must pass through here; no direct path to real systems
      │
      ▼
Rule engine + formal checks   — deterministic, auditable, hard invariants (e.g. policy limits)
      │
      ▼
Adversarial reviewer (LLM)   — independent model whose only job is finding what's wrong
      │
      ▼
Confidence scorer + escalation router   — combines both signals into approve/escalate/block
      │
      ├─── auto-approved ──────────────┐
      └─── escalated to human ─────────┤
                                        ▼
                              System of record (action executes)
                                        │
                                        ▼
                              Audit ledger (append-only, tamper-evident)
                                        │
                                        ▼
                              Feedback loop (outcomes recalibrate the system)
```

Each stage has one job. Don't let responsibilities blur across stages — e.g., the rule engine should never make a judgment call, and the reviewer should never enforce a hard limit. That separation is what makes the audit trail meaningful later: you need to be able to say exactly *which* component made *which* decision.

---

## Technology Decisions (Follow These Unless You Have a Strong, Stated Reason Not To)

| Layer | Choice | Reason |
|---|---|---|
| Language | Python | Best ecosystem for LLM integration and fast iteration on reviewer/scoring logic |
| Policy engine | Open Policy Agent (OPA) / Rego, or a small constrained JSON rule format for the very first pass | Don't hand-roll a rules DSL before you understand what real rules look like |
| API layer | FastAPI | Typed contracts matter because every request is a legal/audit artifact |
| Audit storage | Postgres, append-only table, hash-chained rows | Tamper-evidence without new infrastructure — no blockchain needed |
| Queue | Redis + a simple worker (RQ/Celery) for now | Temporal is the right long-term answer but adds overhead not needed yet |
| Reviewer | Anthropic API (Claude), structured/tool-use output | Machine-parseable verdict + reasoning, not free text you have to regex |
| CI | GitHub Actions | Runs unit tests and the reviewer eval suite as required checks |

If you think a different choice is clearly better for a specific piece, say so and explain the tradeoff — don't silently substitute.

---

## Repository Structure — What Goes Where, and Why

```
agent-trust-layer/
├── README.md                         # orientation for any human or agent opening this repo cold
├── pyproject.toml                    # dependency + tooling config
│
├── .github/workflows/
│   ├── ci.yml                        # unit + integration tests, required on every PR
│   └── eval.yml                      # reviewer calibration eval — required whenever reviewer/rule logic changes
│
├── src/core/
│   │
│   ├── interception/                 # THE FRONT DOOR — nothing reaches a real system without passing through here
│   │   ├── gateway.py                # the single entry point every agent action must call
│   │   ├── sdk/                      # thin client library customers embed in their own agents
│   │   └── adapters/                 # one file per system of record — isolates integration mess
│   │       ├── base.py               # shared adapter contract, so new integrations follow one pattern
│   │       ├── claims_system.py
│   │       └── erp.py
│   │
│   ├── policy/                       # THE DETERMINISTIC CORE — hard invariants that must never be "probably right"
│   │   ├── engine.py                 # evaluates a proposed action against the active rule set
│   │   ├── dsl/                      # rule parser / OPA integration
│   │   ├── rules/                    # actual rule definitions, one set per customer/vertical
│   │   └── formal_checks.py          # structural checks (balances, limits) too important to leave to the LLM reviewer
│   │
│   ├── reviewer/                     # THE ADVERSARIAL CHECK — a second opinion, not a second vote of confidence
│   │   ├── adversarial.py            # calls the LLM, parses the structured verdict + reasoning
│   │   ├── prompts/                  # versioned — every prompt change is a behavior change and must be tracked
│   │   └── eval/                     # the labeled test set that proves the reviewer is actually catching things
│   │
│   ├── scoring/                      # THE DECISION POINT — where rule + reviewer signal becomes one action
│   │   ├── confidence.py             # combines signals into a single calibrated score
│   │   └── router.py                 # turns that score into approve / escalate / block
│   │
│   ├── ledger/                       # THE TRUST ARTIFACT — this is what you're actually selling
│   │   ├── models.py                 # schema for what gets recorded per decision
│   │   ├── store.py                  # append-only writes, hash-chained for tamper-evidence
│   │   └── query.py                  # read API built for a human auditor, not just an engineer
│   │
│   ├── feedback/                     # THE LEARNING LOOP — turns real outcomes into better calibration over time
│   │   └── loop.py
│   │
│   └── api/
│       └── main.py                   # wires every component above into one FastAPI service
│
├── tests/
│   ├── unit/                         # rule engine, scoring math, ledger hash-chain logic in isolation
│   ├── integration/
│   │   ├── test_pipeline_end_to_end.py
│   │   └── mock_systems/             # fake claims system / ERP — build this before touching a real one
│   └── eval/
│       ├── reviewer_dataset.jsonl    # labeled known-good / known-bad cases — grows every time reality surprises you
│       └── test_reviewer_calibration.py
│
├── infra/
│   ├── docker-compose.yml            # postgres + redis, one command to run the whole stack locally
│   └── migrations/
│
└── docs/
    └── architecture.md               # keep this in sync as you build — it's the source of truth, not this prompt
```

**The organizing principle:** every top-level folder under `src/core/` maps to exactly one stage in the architecture diagram above. If you ever find yourself putting rule-evaluation logic inside `reviewer/`, or scoring logic inside `policy/`, stop — that's a sign the separation of concerns is breaking down, and it will make the audit trail harder to explain to a real auditor later.

---

## Non-Negotiables

These aren't style preferences — violating them undermines the entire premise of the product.

- **No action reaches a system-of-record adapter except through `gateway.py`.** If you find a code path that lets an agent call an adapter directly, treat it as a bug, not a shortcut.
- **The audit ledger is append-only. No updates, no deletes, ever — including in tests, migrations, or "just this once" fixes.** If a record is wrong, append a correction record; never mutate history.
- **Every reviewer verdict must include structured reasoning, not just a score.** A confidence number with no explanation is not auditable and defeats the purpose.
- **Rule engine and reviewer decisions are logged even when the outcome is auto-approve.** The absence of an escalation is not the absence of a decision — it still needs a trace.
- **No hardcoded business logic outside `policy/rules/`.** If a limit or invariant is important enough to enforce, it's important enough to live in the versioned rule set, not buried in application code.

---

## Build Order

Work through these phases in order. Don't start Phase 3 before Phase 1 and 2 have passing tests — the boring deterministic core has to be trustworthy before the interesting adversarial layer is credible.

**Phase 0 — Scaffolding**
Set up the repo structure above, `docker-compose.yml` bringing up Postgres + Redis, and a stub for every module (interface + docstring, no logic yet). *Done when:* `docker-compose up` works and the FastAPI app boots with all routes stubbed.

**Phase 1 — Interception + rule engine (one narrow slice)**
Build the mock system of record, the gateway, one adapter, and 2–3 hardcoded invariant rules (e.g., "claim can't exceed policy limit"). *Done when:* an end-to-end test shows an action being intercepted, checked against a rule, and either passed through to the mock system or blocked — with a passing unit test for each rule.

**Phase 2 — Audit ledger**
Every decision from Phase 1 gets written as an append-only, hash-chained record. *Done when:* a test that deliberately tampers with a record proves the hash chain detects it.

**Phase 3 — Adversarial reviewer + eval harness**
Wire in the LLM reviewer, build the labeled eval dataset (even 20–30 cases), and gate the reviewer's prompt in CI against that dataset. *Done when:* you have a precision/recall number for the reviewer against the eval set, not just a vibe that "it seems to work."

**Phase 4 — Confidence scoring + escalation routing**
Combine rule + reviewer signal into one score, route to approve/escalate/block. *Done when:* boundary tests around each threshold behave as expected, and a full end-to-end test covers all three outcomes.

**Phase 5 — Feedback loop**
Capture real/simulated outcomes and feed them back into rule and calibration tuning. *Done when:* a corrected outcome measurably shifts the confidence scorer's behavior on a repeat test case.

---

## Testing Requirements (Apply Throughout, Not Just at the End)

- Unit tests for the rule engine must be table-driven and cover boundary values, not just the happy path.
- Every reviewer prompt change must run against `reviewer_dataset.jsonl` before merging — treat a regression here the same as a failing unit test.
- Ledger integrity tests must include at least one test that actively tries to tamper with a record and asserts it's caught.
- Integration tests run against the mock system of record, never a real one, until a real integration is explicitly requested.
- Add a new eval case every time a rule or reviewer behavior surprises you — this dataset is meant to grow continuously, not get written once.

---

## When You're Uncertain

If a business rule, compliance requirement, or design decision is ambiguous, **stop and ask rather than assume.** This is a domain where a wrong assumption isn't just a bug — it's a compliance exposure. In particular:

- Don't invent specific policy thresholds, regulatory requirements, or compliance rules — use clearly-marked placeholder values and flag that they need real input.
- If a design choice affects what the audit ledger can prove, surface the tradeoff explicitly instead of picking silently.
- If you're tempted to skip a test to move faster, say so and ask, rather than skipping it quietly.

---

## Your First Task

Start with Phase 0 only. Scaffold the repository structure above, get `docker-compose up` working with Postgres and Redis, stub every module with a clear docstring describing its responsibility (pulled from this brief), and confirm the FastAPI app boots. Then stop and report back before writing any real logic — confirm the structure looks right before building on top of it.
