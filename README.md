# NPI_PROJECT — AI Multi-Agent Automation of the IAI NPI 5.04 Gate-Audit Process

An AI-agent system that automates gate-readiness audits for engineering projects under
**IAI NPI 5.04 (guide 800.01.02)**. A project Excel workbook is parsed into a uniform
input contract, deterministic **facts** are computed in code, six discipline agents
running in **Microsoft Azure AI Foundry** add professional judgement, and the final
gate decision (**DARK GREEN / ORANGE / RED**) is computed **deterministically in code**
under a Code → LLM → Code architecture — for human approval.

The system has two modes of operation, mirroring the NPI process itself:

- **Planning Mode** — tailoring: given a project profile, produce the tailored lifecycle
  plan (stages, gates, mandatory/conditional deliverables, required release levels
  `P/U/F/V`, acceptance criteria) exported as an Excel tailoring plan.
- **Review Mode** — gate audit: given a project workbook and a target gate, audit
  deliverable maturity and issue the gate verdict.

> **Repository scope:** this repo contains **code only**. Project datasets/workbooks are
> local-only (git-ignored, `*.xlsx`) and can be regenerated or replaced with any
> NPI-format Excel workbook via upload. Agent system prompts live in the Foundry
> portal, not in this repo.

## Architecture (Code → LLM → Code)

```
Excel workbook ──► excel_adapter ──► NPI input contract
                                        │  deterministic facts computed in code
                                        │  (mandatory gaps, TBDs, weight budget,
                                        │   missing STP, critical-path delays,
                                        │   critical/recurring FRACAS, metadata
                                        │   indicators: quality-table timing,
                                        │   budget variance, QM7, NCRs, waivers)
                                        ▼
              ┌── SE ──┐
              ├── PM ──┤  discipline LLM agents (parallel, gate-aware routing)
    agents ───┼─ PMO ──┼──► judgement only (findings + evidence, calibrated severity)
              ├── QA ──┤            │
              ├── ENG ─┤            ▼
              └── CM ──┘   npi_decision.decide_gate()  ──►  DARK GREEN / ORANGE / RED
                                        │                     (deterministic, in code)
                                        └──► GATER agent (rationale only — cannot
                                             override the code decision) ──► human approval

Project profile ──► TAILORING agent ──► Tailoring Plan (Excel, local only)
```

**Why this split?** In live Foundry evaluation, LLM agents detected essentially all
injected defects but mis-calibrated severity (minor findings → RED) and occasionally
drifted in output format. Deterministic code alone missed judgement-heavy signals
and had a narrower RED rule than the guide. So: **code owns facts and the decision,
LLMs own professional judgement, the GATER LLM owns only the narrative**, and a
format-repair retry in the orchestrator re-asks any agent whose verdict cannot be
parsed instead of letting a format failure downgrade the gate.

### Agents (Azure AI Foundry, exact names)

**Orchestration layer**

| Agent | Role |
|---|---|
| **TAILORING** | Planning-Mode orchestrator (NPI Ch. 11). Tailors stages, gates (Guide Table 2 names; BTP projects start from the Ch. 8 baseline as a *reference anchor* and adapt it to scope/risk), discipline involvement (`F`/`AR`), mandatory & conditional deliverables, release levels and acceptance criteria (`npi_tailoring.py`). |
| **GATER** | Rationale-only gate reviewer. Receives the code-computed decision, its basis and facts, and the parsed discipline outputs; returns `decision_echo` (verbatim), rationale, key risks and QM7 actions. It never decides or overrides. |

**Discipline layer** (six agents; Review Mode is wired end-to-end in the harness)

| Agent | Discipline | Review-mode focus |
|---|---|---|
| **SE** | System Engineering | SRS/ICD maturity, open TBDs, weight/power budgets vs. system constraints, STP traceability |
| **PM** | Project Management | "Full Kit" readiness, formal approvals, Peer Review completion, zero open review comments on mandatory deliverables |
| **PMO** | Project Management Office | Milestones & critical path, budget/work-hour overruns, overdue QM7 action items |
| **QA** | Quality Assurance (PPQA) | PPQA findings, open NCRs, Deliverables Quality Review Table timing (≥7 days), unapproved waivers, FRACAS |
| **ENG** | Engineering Team Lead (SW/EL/MECH) | Detailed-design maturity, technical-review closure, unit-test readiness; gate-phased SW deliverables when SW > 1,800 hrs |
| **CM** | Configuration Management | Formal releases in Mantara/TCS, release-level consistency, BOM/baseline integrity, ECO/ECP control |

### Gate → discipline routing

`npi_orchestrator.py` encodes the gate×discipline involvement matrix
(`F` = full, `AR` = as-required — run only if the discipline has deliverables at that
gate, or, for ENG, when SW work hours > 1,800). CDRR is an internal gate in this
matrix; users can also manually select a subset of agents per audit (enforced in both
the Streamlit UI and the orchestrator).

### Deterministic decision rule (`npi_decision.py`)

Facts are computed **only** in code, each with an evidence string pointing at the
exact contract field. Severity is assigned by code, never trusted from an LLM:

- **RED** — any *blocking* fact: Mandatory_IAI/Mandatory_Project gate deliverable
  missing/not approved/not CM-released; system weight-budget exceedance; critical or
  recurring (≥3) FRACAS failure; missing STP traceability at TRR.
- **ORANGE** — any major/minor fact, any discipline-agent `fail` (including
  LLM-only findings with no matching fact, flagged for human review), or an
  explicit `insufficient information` verdict.
- **DARK GREEN** — no facts and all evaluated disciplines pass.
- `INSUFFICIENT INFORMATION` — every evaluated agent returned unparseable/insufficient output and no facts exist.

The standalone deterministic server (`npi_agents_server.py`, for Copilot Studio)
applies the same RED/AMBER/GREEN logic (`AMBER` ≈ `ORANGE`, `GREEN` ≈ `DARK GREEN`).

## Repository layout (code only)

| File | Description |
|---|---|
| `app.py` | **Main entry point** — Streamlit UI: project selector (auto-discovers local folders containing `05_gate_cases/`), sequential gate-by-gate **Roadmap** process (stops after every gate for user approval; GREEN advances, ORANGE requires corrected input or an explicit human override, RED requires corrected input), single-gate audit on any input with agent selection, and the Tailoring generator tab |
| `npi_decision.py` | Deterministic facts + decision layer: tolerant parsing of discipline outputs, code-assigned severities, gate decision with basis/discrepancy reporting |
| `npi_orchestrator.py` | Gate-aware agent routing, parallel discipline-agent invocation (429-retry, format-repair retry), deterministic decision, GATER rationale call; CLI audit (`python npi_orchestrator.py`) |
| `excel_adapter.py` | Fault-tolerant Excel → NPI-contract parser (keyword sheet/column discovery); deterministic checks: open TBD/TBR ids, weight limit parsed from the `SYSTEM CONSTRAINT` requirement text + total vs. limit, and project-metadata indicators (quality-table timing, budget/schedule variance, QM7, NCRs, waivers, PPQA) |
| `npi_tailoring.py` | TAILORING agent invocation (Guide Table 2 gate names; Ch. 8 BTP gates allowed for BTP) + styled Excel export; CLI wizard (`python npi_tailoring.py`) writing to `tailoring_plans/` |
| `npi_agents_server.py` | Deterministic (non-LLM) FastAPI validation-tools server for Copilot Studio: `POST /tools/pm_audit`, `/tools/se_audit`, `/tools/pmo_audit`, `/tools/qa_audit`, `/tools/gater_full_audit` |
| `run_audit.py` | Minimal Tkinter file-picker CLI wrapping `run_gate_audit` + concise report |

Local-only (git-ignored, not in this repo): `.env`, generated workbooks
(`*.xlsx`, `test_data/`, `tailoring_plans/`), fictional project datasets used for
validation, evaluation run artifacts (`foundry_results.json`), and Foundry
instruction drafts.

## Prerequisites

- Python 3.11+
- **Azure CLI** installed and logged in (`az login`) — authentication uses
  `AzureCliCredential` (no keys in code); `az` must be on `PATH`
- An **Azure AI Foundry** project with agents named **exactly**:
  `SE`, `PM`, `PMO`, `QA`, `ENG`, `CM`, `GATER`, `TAILORING`
  (agent system prompts are configured in the Foundry portal, not in this repo)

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
# Streamlit UI (recommended): project roadmap + single-gate audit + tailoring
python -m streamlit run app.py

# CLI gate audit (file picker, then choose gate)
python run_audit.py

# Orchestrator CLI: python npi_orchestrator.py [excel] [gate] [agents,comma,separated]

# Tailoring wizard (interactive) -> tailoring_plans/<Project>_NPI_Tailoring_Plan.xlsx
python npi_tailoring.py

# Deterministic tools server (for Copilot Studio)
uvicorn npi_agents_server:app --reload
```

## How an audit flows

1. **Parse** — `excel_adapter.parse_excel_to_npi_contract()` maps any NPI workbook
   (regardless of sheet/column naming) into the uniform contract and computes
   deterministic facts (TBDs, weight budget vs. the system constraint parsed from
   requirement text, metadata indicators).
2. **Route** — the gate×discipline matrix decides which agents run; `AR` agents are
   skipped with a recorded reason when not required by the tailoring.
3. **Review** — selected discipline agents run in parallel against Foundry, each
   returning a structured verdict with findings and evidence citations. Agents are
   instructed to cite the deterministic facts verbatim, never recompute them, and
   to calibrate severity by mandatory type; unparseable verdicts get one
   format-repair retry.
4. **Decide** — `npi_decision.decide_gate()` computes the gate status in code from
   the facts; the GATER agent then produces rationale/QM7 actions only. A human
   makes the final call (in the UI roadmap flow: GREEN advances automatically on
   approval; ORANGE requires corrected input or an explicit human override; RED
   requires corrected input).

## Limitations & roadmap

- Agent system prompts live in the Foundry portal; this repo contains the harness
  (parsing, routing, orchestration, deterministic decision) only.
- The deterministic server sums at most the first 10 positive-weight requirement
  rows (legacy cap) — datasets must keep positive `Allocated_Weight_Kg` only on
  budget rows. The main orchestrator path has no such cap.
- Planning Mode discipline-agent calls (per the two-mode architecture) are not
  wired separately; the single TAILORING agent produces the plan.
- Fictional validation datasets used during development are local-only and not
  committed; any NPI-format workbook can be used via upload or the project-folder
  discovery in the UI.
- Planned: migrate orchestration to the **Microsoft Agent Framework**, add Azure
  AI Document Intelligence extraction for scanned PDFs, deterministic checks for
  Excel/BOM arithmetic beyond weight, and Azure AI Search (RAG) over company
  standards.
