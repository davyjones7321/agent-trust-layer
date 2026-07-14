# Architecture Overview

> **Living document** — keep in sync as building progresses.

---

## Pipeline Diagram

```
┌─────────────┐
│  AI Agent    │
│  (any LLM)  │
└──────┬──────┘
       │  action request (JSON)
       ▼
┌──────────────────┐
│  Interception    │   ← Normalise & enrich the raw request
│  Layer           │
└──────┬───────────┘
       │
       ▼
┌──────────────────┐
│  Policy Engine   │   ← OPA / Rego rule evaluation
│  (OPA)           │
└──────┬───────────┘
       │  allow / deny / escalate
       ▼
┌──────────────────┐
│  LLM Reviewer    │   ← Second-opinion review of the action
│                  │
└──────┬───────────┘
       │  approve / reject / flag
       ▼
┌──────────────────┐
│  Trust Scorer    │   ← Compute composite trust score
│                  │
└──────┬───────────┘
       │
       ├──────────────────────┐
       ▼                      ▼
┌──────────────┐     ┌────────────────┐
│  Immutable   │     │  Execute /     │
│  Ledger      │     │  Deny Action   │
└──────┬───────┘     └────────────────┘
       │
       ▼
┌──────────────────┐
│  Feedback Loop   │   ← Track outcomes, recalibrate
│                  │
└──────────────────┘
```

---

## Component Descriptions

### Interception Layer (`src/core/interception/`)

Captures every inbound agent action request, normalises it into a canonical schema, enriches it with metadata (timestamps, agent identity, session context), and forwards it down the pipeline.

### Policy Engine (`src/core/policy/`)

Evaluates the normalised request against a set of OPA/Rego policies. Returns one of three verdicts: **allow**, **deny**, or **escalate**. Policies are version-controlled and hot-reloadable.

### LLM Reviewer (`src/core/reviewer/`)

An LLM-based "second opinion" that reviews actions the policy engine has allowed or flagged for escalation. Produces a structured judgement (approve / reject / flag-for-human) with a rationale. Reviewer calibration is tracked and gated by the eval workflow.

### Trust Scorer (`src/core/scoring/`)

Combines signals from the policy engine, the reviewer, historical agent behaviour, and contextual risk factors into a single composite trust score. The scoring model is configurable and auditable.

### Immutable Ledger (`src/core/ledger/`)

Records every decision — request, policy verdict, reviewer judgement, trust score, and eventual outcome — into an append-only audit log backed by Postgres. Entries are content-addressed for tamper evidence.

### Feedback Loop (`src/core/feedback/`)

After an action executes (or is denied), the feedback module tracks the real-world outcome and feeds it back into the scorer and reviewer calibration pipeline. This closes the loop for continuous improvement.

### API Gateway (`src/core/api/`)

FastAPI-based HTTP interface. Exposes endpoints for submitting agent actions, querying the ledger, inspecting trust scores, and managing policies.

---

## Technology Stack

| Layer              | Technology         | Purpose                                |
|--------------------|--------------------|----------------------------------------|
| Language           | Python 3.11+       | Primary implementation language        |
| Web framework      | FastAPI            | HTTP API gateway                       |
| Policy engine      | Open Policy Agent  | Declarative policy evaluation (Rego)   |
| Database           | PostgreSQL 16      | Persistent storage & audit ledger      |
| Cache / pub-sub    | Redis 7            | Ephemeral state, caching, messaging    |
| Linting            | Ruff               | Fast Python linter & formatter         |
| Type checking      | Mypy (strict)      | Static type analysis                   |
| Testing            | Pytest + Hypothesis | Unit, integration, property-based tests|
| Security scanning  | Semgrep            | Custom static analysis rules           |
| CI/CD              | GitHub Actions     | Automated lint, typecheck, test        |

---

## Planned Additions

| Tool    | Purpose                              | Status                                                                 |
|---------|--------------------------------------|------------------------------------------------------------------------|
| CodeQL  | Deep static analysis & vulnerability scanning | Deferred — will be added once the codebase is large enough to justify the CI overhead. |

---

---

## Phase Status

- **Phase 0 (Scaffolding)**: Completed.
- **Phase 1 (Interception + Rule Engine)**: Completed. Built gateway interception, typed `ClaimPayload` validation using `Decimal`, and the exhaustive 5-rule engine checks.

*Last updated: July 2026*
