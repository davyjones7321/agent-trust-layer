# Code Architecture: Trust & Verification Layer

This is the code-level follow-up to the system architecture sketch — an actual repo structure, the tech choices behind it, and what you need in place to start building and testing it for real.

---

## 1. Recommended Stack (and why)

| Layer | Choice | Why |
|---|---|---|
| Core service language | **Python** | Best ecosystem for LLM integration (Anthropic SDK, eval tooling), fast to iterate on the reviewer/scoring logic where you'll be changing things constantly early on |
| Policy engine | **Open Policy Agent (OPA) + Rego**, or a constrained custom JSON rule format if Rego is too much upfront | Don't build a rules DSL from scratch if you can avoid it — OPA is a mature, widely-audited "policy as code" engine built for exactly this class of problem, and "we use an established policy engine" is itself a credibility point with compliance buyers |
| API layer | **FastAPI** | Typed request/response contracts matter a lot here since every action passing through is a legal/audit artifact, not just a function call |
| Audit ledger storage | **Postgres**, append-only table + hash chaining between records | You don't need a blockchain — you need tamper-evidence. A hash-chained append-only table (each row includes a hash of the previous row) gets you that without new infrastructure. `immudb` is worth evaluating later if you need stronger guarantees. |
| Async/escalation queue | **Redis + a simple worker (RQ or Celery)** for MVP; **Temporal** once you have real durability/retry requirements | Don't reach for Temporal on day one — it's the right long-term answer but adds real operational overhead you don't need to carry through the first few customers |
| LLM reviewer | **Anthropic API (Claude)**, structured/tool-use output for the verdict + reasoning | Structured output makes the reviewer's verdict machine-parseable and its reasoning auditable, rather than free-text you have to regex |
| CI | **GitHub Actions** | Standard, and lets you run the eval suite (see below) as a required check on every change to reviewer prompts or rule logic |

---

## 2. Repository Structure

```
agent-trust-layer/
├── README.md
├── pyproject.toml
├── .github/
│   └── workflows/
│       ├── ci.yml                    # unit + integration tests on every PR
│       └── eval.yml                  # reviewer calibration eval, run on prompt/rule changes
│
├── src/
│   └── core/
│       ├── interception/
│       │   ├── gateway.py            # the API surface agents call into — the front door
│       │   ├── sdk/                  # thin client SDK customers embed in their agent
│       │   └── adapters/             # one adapter per system of record
│       │       ├── base.py           # shared adapter interface/contract
│       │       ├── claims_system.py
│       │       └── erp.py
│       │
│       ├── policy/
│       │   ├── engine.py             # evaluates an action against a rule set
│       │   ├── dsl/                  # rule parser (or OPA/Rego integration)
│       │   ├── rules/                # per-customer rule definitions (yaml/rego files)
│       │   └── formal_checks.py      # structural invariants (balances, limits, etc.)
│       │
│       ├── reviewer/
│       │   ├── adversarial.py        # calls the LLM reviewer, parses structured verdict
│       │   ├── prompts/              # versioned reviewer prompts
│       │   └── eval/                 # calibration harness — see testing section
│       │
│       ├── scoring/
│       │   ├── confidence.py         # combines rule + reviewer signal into one score
│       │   └── router.py             # decides: auto-approve / escalate / block
│       │
│       ├── ledger/
│       │   ├── models.py             # audit record schema
│       │   ├── store.py              # append-only writes + hash chaining
│       │   └── query.py              # read API for auditors/compliance
│       │
│       ├── feedback/
│       │   └── loop.py               # captures outcomes, feeds back into calibration
│       │
│       └── api/
│           └── main.py               # FastAPI app wiring everything together
│
├── tests/
│   ├── unit/
│   │   ├── test_policy_engine.py
│   │   ├── test_scoring.py
│   │   └── test_ledger_integrity.py
│   ├── integration/
│   │   ├── test_pipeline_end_to_end.py
│   │   └── mock_systems/             # fake claims system / ERP for local testing
│   └── eval/
│       ├── reviewer_dataset.jsonl    # labeled known-good / known-bad cases
│       └── test_reviewer_calibration.py
│
├── infra/
│   ├── docker-compose.yml            # postgres + redis, local dev stack
│   └── migrations/
│
└── docs/
    └── architecture.md
```

**Why it's shaped this way:** each top-level folder under `src/core/` maps 1:1 to a component in the system architecture (interception → policy → reviewer → scoring → ledger → feedback). That's deliberate — when a customer asks "how do you make sure X can't happen," you should be able to point at exactly one folder, not explain how logic is scattered across the codebase.

---

## 3. What You Need to Start

**Local dev environment**
- Postgres (audit ledger + rule storage)
- Redis (escalation queue for MVP)
- Anthropic API key (for the adversarial reviewer)
- `docker-compose.yml` bringing up Postgres + Redis so a new engineer can run the whole stack locally in one command

**A mock system of record — build this before touching a real customer's system.** A fake claims system or ERP with a handful of realistic states and edge cases lets you develop and test the interception layer and adapters without any risk, and it becomes the fixture your integration tests run against permanently.

**A first, narrow rule set.** Don't start with a general policy DSL — start with 2–3 hard invariants for one vertical (e.g., "claim amount can't exceed policy limit," "reconciliation must balance to zero") hardcoded well enough to prove the pipeline works end to end. Generalize into OPA/Rego or a real DSL once you understand what real rules actually look like.

**A labeled evaluation dataset for the reviewer**, even a small one (20–30 cases) of "here's an action that looks fine but isn't" and "here's one that looks risky but is actually fine." Without this, you have no way to know if a prompt change to the adversarial reviewer made it better or worse — you're just guessing.

**CI wired up from day one**, running unit tests and the reviewer eval suite as required checks. The reviewer's prompt will change constantly early on, and eval-as-CI is the only thing that stops those changes from silently regressing.

---

## 4. Testing Strategy

| Test type | What it covers | Why it matters here specifically |
|---|---|---|
| **Unit tests** | Rule engine logic, confidence scoring math, ledger hash chaining | Standard, but the rule engine especially needs table-driven tests covering edge cases (boundary values, missing fields, malformed actions) since these are the "must never be wrong" invariants |
| **Golden/snapshot tests** | Given a fixed input action, does the pipeline produce the exact expected verdict + audit record | Catches silent behavior drift when you refactor the rule engine or scoring logic |
| **Reviewer calibration eval** | Run the adversarial reviewer against the labeled dataset, measure precision/recall | This is the test suite that matters most and is easiest to skip. Treat every prompt or model change to the reviewer as a regression risk and gate it behind this eval — this is effectively the same discipline as evals for any LLM-in-the-loop product |
| **Ledger integrity tests** | Deliberately tamper with a record and confirm the hash chain detects it | The audit trail is the trust artifact — if you haven't tested that tampering is actually detectable, you don't have proof it works, you have a hope |
| **Integration tests (end to end)** | Full pipeline against the mock system of record: agent proposes action → intercepted → scored → executed or escalated → logged | Confirms the components actually compose, not just that each one works alone |
| **Adapter contract tests** | Each system-of-record adapter against a mocked version of that system's API | Adapters are where real-world integration bugs live; test each one in isolation against a stable mock, separate from the rest of the pipeline |
| **Latency/load tests** | Time from action proposed to verdict returned, under realistic volume | If sync verification adds too much latency, customers will route around you — this needs a real budget (e.g., "under 200ms for hard invariant checks") decided early and tested continuously |
| **Escalation routing tests** | Confirm confidence thresholds route to the correct outcome (approve/escalate/block) across the score range | This is where false-positive/false-negative tradeoffs live — test the boundaries deliberately, not just the obvious cases |

**The one habit worth establishing early:** every time a real-world mistake gets caught (or missed) by a customer, turn it into a new eval case. That eval dataset is the actual long-term moat described in the pitch — the "what agents actually get wrong" corpus — and it should grow automatically as a byproduct of running the product, not as a separate research effort.

---

*Next concrete step from here would be scaffolding the repo itself with `docker-compose.yml`, a stub `policy/engine.py`, and one working end-to-end test — happy to generate that starter code directly if useful.*
