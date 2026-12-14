# NPI_PROJECT — AI Multi-Agent Automation of the IAI NPI 5.04 Gate-Audit Process

An AI-agent system that automates gate-readiness audits for engineering projects under
**IAI NPI 5.04 (guide 800.01.02)**. A project Excel workbook is parsed into a uniform
input contract, reviewed in parallel by six discipline agents running in **Microsoft
Azure AI Foundry**, and synthesized by a lead **Gater** agent into an official
traffic-light recommendation — **DARK GREEN / ORANGE / RED** — for human approval.

The system has two modes of operation, mirroring the NPI process itself:

- **Planning Mode** — tailoring: given a project profile, produce the tailored lifecycle
  plan (stages, gates, mandatory/conditional deliverables, required release levels
  `P/U/F/V`, acceptance criteria) exported as an Excel tailoring plan.
- **Review Mode** — gate audit: given a project workbook and a target gate, audit
  deliverable maturity and issue the gate verdict.

## Architecture

```
Excel workbook ──► excel_adapter ──► NPI input contract (+ deterministic SE pre-checks)
                                              │
                        ┌── SE ──┐
                        ├── PM ──┤   (parallel, gate-aware routing, F/AR matrix)
              agents ───┼─ PMO ──┼──► GATER agent ──► DARK GREEN / ORANGE / RED
                        ├── QA ──┤        │
                        ├── ENG ─┤        └──► verdict for human decision
                        └── CM ──┘

Project profile ──► TAILORING agent ──► Tailoring Plan (Excel, local only)
```

### Agents

**Orchestration layer**

| Agent | Role |
|---|---|
| **TAILORING** | Process-tailoring orchestrator (NPI ch. 10). Runs in the Evaluation phase / Planning Mode to tailor stages, gates, discipline involvement (`F`/`AR`), mandatory & conditional deliverables, release levels (`P/U/F/V`) and acceptance criteria into a single source-of-truth plan (`npi_tailoring.py`). |
| **GATER** | Lead gate reviewer. Invokes all six discipline agents in Review Mode, synthesizes their uniform responses, enforces zero-trust gate rules, and issues the official gate recommendation for human decision. |

**Discipline layer** (each operates in both Planning and Review modes)

| Agent | Discipline | Review-mode focus |
|---|---|---|
| **SE** | System Engineering | SRS/ICD maturity, open TBDs, weight/power budgets vs. system constraints, traceability to test procedures (STP) |
| **PM** | Project Management | "Full Kit" readiness, formal approvals, Peer Review completion, zero open review comments on mandatory deliverables |
| **PMO** | Project Management Office | Milestones & critical path, budget/work-hour overruns, overdue QM7 action items from previous gates |
| **QA** | Quality Assurance (PPQA) | PPQA findings, open NCRs, Deliverables Quality Review Table timing, unapproved waivers |
| **ENG** | Engineering Team Lead (SW/EL/MECH) | Detailed-design maturity, technical-review closure, unit-test readiness; >1,800 SW-hour conditional deliverables |
| **CM** | Configuration Management | Formal releases in Mantara/TCS, release-level consistency, BOM/baseline integrity, ECO/ECP control |

### Gate → discipline routing

`npi_orchestrator.py` encodes the NPI gate×discipline involvement matrix
(`F` = full, `AR` = as-required — run only if the discipline has deliverables at that
gate, or, for ENG, when SW work hours > 1,800):

| Gate | PM | SE | PMO | QA | CM | ENG |
|---|---|---|---|---|---|---|
| SRR | F | F | F | F | AR | AR |
| PDRR | F | F | F | F | F | AR |
| CDRR | F | F | F | F | F | F |
| DDRR | F | F | F | F | F | F |
| TRR | F | F | F | F | F | F |
| PRR | F | AR | F | F | F | F |

Users can also manually select a subset of agents per audit (enforced in both the
Streamlit UI and the orchestrator).

## Repository layout

| File | Description |
|---|---|
| `app.py` | **Main entry point** — Streamlit UI with two tabs: Gate Readiness Audit (Review Mode) and NPI Tailoring Generator (Planning Mode), including a copy-ready verdict format |
| `npi_orchestrator.py` | Gate-aware agent routing, parallel discipline-agent invocation with 429-retry, GATER synthesis, CLI audit (`python npi_orchestrator.py`) |
| `npi_tailoring.py` | TAILORING agent invocation + styled Excel export; CLI wizard (`python npi_tailoring.py`) writing to `tailoring_plans/` |
| `excel_adapter.py` | Fault-tolerant Excel → NPI-contract parser: keyword-based sheet/column discovery (tolerates naming variations), plus deterministic SE pre-checks (open TBD/TBR count, weight-budget vs. system constraint) |
| `run_audit.py` | Minimal Tkinter file-picker CLI wrapping `run_gate_audit` |
| `npi_agents_server.py` | Deterministic (non-LLM) FastAPI validation-tools server for Copilot Studio integration: `POST /tools/pm_audit`, `/tools/se_audit`, `/tools/pmo_audit`, `/tools/qa_audit`, `/tools/gater_full_audit` |
| `generate_and_test.py` | Generates synthetic DDRR test cases (Dark Green / Amber / Red) into `test_data/` and runs them through the audit |
| `generate_multi_gate_test.py` | Generates a multi-gate suite (SRR→PRR with mixed verdicts) into `test_data/Multi_Gate_Test_Suite.xlsx` |

> `test_data/` and `tailoring_plans/` are **intentionally not in git** (see
> `.gitignore`) — they contain generated/sample project data. Regenerate them locally
> with the generator scripts above.

## Prerequisites

- Python 3.11+
- An **Azure AI Foundry** project with agents named **exactly**:
  `SE`, `PM`, `PMO`, `QA`, `ENG`, `CM`, `GATER`, `TAILORING`
  (agent prompts/descriptions are configured in the Foundry portal, not in this repo)
- Azure CLI login (`az login`) — authentication uses `AzureCliCredential` (no keys in code)

## Setup

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt

Copy-Item .env.example .env   # then set your real endpoint
az login
```

`.env`:

```dotenv
AZURE_AI_PROJECT_ENDPOINT=https://<your-resource>.services.ai.azure.com/api/projects/<your-project>
```

## Run

```powershell
# Streamlit UI (recommended)
streamlit run app.py

# CLI gate audit (file picker, then choose gate)
python run_audit.py

# Tailoring wizard (interactive) -> tailoring_plans/<Project>_NPI_Tailoring_Plan.xlsx
python npi_tailoring.py

# Deterministic tools server (for Copilot Studio)
uvicorn npi_agents_server:app --reload
# or: python npi_agents_server.py

# Regenerate local sample/test data
python generate_and_test.py
python generate_multi_gate_test.py
```

## How an audit flows

1. **Parse** — `excel_adapter.parse_excel_to_npi_contract()` maps any NPI workbook
   (regardless of sheet/column naming) into the uniform contract and runs
   deterministic SE pre-checks (open TBDs, weight budget).
2. **Route** — the gate×discipline matrix decides which agents run; `AR` agents are
   skipped with a recorded reason when not required by the tailoring.
3. **Review** — selected discipline agents run in parallel against Foundry, each
   returning a structured verdict with findings and evidence quotes from the workbook.
4. **Decide** — the `GATER` agent synthesizes the per-discipline verdicts into a
   single `DARK GREEN | ORANGE | RED` recommendation. A human makes the final call.

## Limitations & roadmap

- Agent system prompts live in the Foundry portal; this repo contains the harness
  (routing, parsing, orchestration) only.
- `npi_agents_server.py` loads workbooks from `NPI_DATA_DIR` (default
  `./IAI_NPI_Test_Suite`) with fixed sheet names (`Tailoring_Checklist_PM_Gater`,
  `System_Requirements_SE`, …), which differs from the flexible naming tolerated by
  `excel_adapter.py` and from the filenames generated by the test generators.
- Planned per the architecture summary: migrate orchestration to the **Microsoft
  Agent Framework** (successor of AutoGen/Semantic Kernel), add Azure AI Document
  Intelligence extraction for scanned PDFs, deterministic Code Interpreter checks
  for Excel/BOM arithmetic, and Azure AI Search (RAG) over company standards —
  none of which are implemented yet.
