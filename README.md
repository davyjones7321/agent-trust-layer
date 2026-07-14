# Agent Trust & Verification Layer

Enterprise infrastructure that sits between AI agents and real-world systems to **verify, audit, and govern agent actions**.

Every agent request passes through an interception layer, is evaluated against configurable policies, reviewed by an LLM-based reviewer, scored for trust, recorded on an immutable ledger, and fed back into the system for continuous calibration.

---

## Quick Start

### 1. Infrastructure (Postgres + Redis)

```bash
docker-compose -f infra/docker-compose.yml up -d
```

### 2. Python Environment

```bash
python -m venv .venv

# Linux / macOS
source .venv/bin/activate

# Windows (PowerShell)
.venv\Scripts\Activate.ps1

pip install -e '.[dev]'
```

---

## External Binary Dependencies

Several tools used by the project are **standalone binaries** (not Python packages). Install them separately:

### Open Policy Agent (OPA)

OPA is used both as the product's runtime policy engine and for repo-level convention enforcement via Conftest.

1. Download the latest release from <https://www.openpolicyagent.org/docs/latest/#running-opa>.
2. Place the `opa` binary on your `PATH`.
3. Verify: `opa version`

### Conftest

Conftest runs OPA/Rego policies against configuration and repo files in CI.

| Platform | Install command |
|----------|----------------|
| macOS    | `brew install conftest` |
| Windows  | `choco install conftest` |
| Linux    | Download from <https://github.com/open-policy-agent/conftest/releases> |

Verify: `conftest --version`

### CodeQL

> **NOTE** — CodeQL is a planned addition. It will be wired into CI once the codebase is large enough to justify the overhead. No install steps are required at this time.

---

## Running Tests & Checks

```bash
# Unit & integration tests
pytest tests/ -v --tb=short

# Linting
ruff check src/ tests/

# Type checking
mypy src/
```

---

## Project Structure

```
agent-trust-layer/
├── src/
│   └── core/               # Main application package (src layout)
│       ├── interception/    # Intercept & normalize agent requests
│       ├── policy/          # OPA-backed policy evaluation
│       ├── reviewer/        # LLM-based action reviewer
│       ├── scoring/         # Trust-score computation
│       ├── ledger/          # Immutable audit log
│       ├── feedback/        # Outcome tracking & calibration
│       └── api/             # FastAPI gateway
├── tests/
│   ├── unit/
│   ├── integration/
│   └── eval/                # Reviewer calibration eval suite
├── infra/
│   ├── docker-compose.yml
│   └── migrations/
├── docs/
│   └── architecture.md
├── .github/workflows/
│   ├── ci.yml
│   └── eval.yml
├── .semgrep/                # Custom Semgrep rules (Phase 1)
└── pyproject.toml
```

---

*This README is a living document — update it as the project evolves.*
