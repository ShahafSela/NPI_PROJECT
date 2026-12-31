# NPI_PROJECT — AI Multi-Agent Automation of the IAI NPI 5.04 Gate-Audit Process

An AI-agent system that automates gate-readiness audits and lifecycle tailoring for
engineering projects under **IAI NPI 5.04 (Guide 800.01.02, ASSET-05.02-0229)**. A
project Excel workbook is parsed into a uniform input contract, deterministic **facts**
and **Table 10 triggers** are computed in code, six discipline agents running in
**Microsoft Azure AI Foundry** add professional judgement, and the final gate decision
(**DARK GREEN / ORANGE / RED / INSUFFICIENT INFORMATION**) is computed
**deterministically in code** under a **Code → LLM → Code** architecture — for human
approval.

The system has two modes of operation, mirroring the NPI process itself:

- **Planning Mode** — tailoring: given a project profile, produce a tailored lifecycle
  plan across the **5 active official NPI 5.04 lifecycle models** (stages, gates,
  mandatory/conditional deliverables, Table 3 Gater tier, Table 10 triggers, release
  levels `P/U/F/V`, and acceptance criteria) exported as an Excel tailoring plan.
- **Review Mode** — gate audit: given a project workbook and a target gate, audit
  deliverable maturity and issue the deterministic gate verdict (with sequential
  gate-by-gate human approval in the UI).

> **Repository scope:** this repo contains **code only**. Project datasets/workbooks are
> local-only (git-ignored, `*.xlsx`) and can be regenerated or replaced with any
> NPI-format Excel workbook via upload. Agent system prompts live in the Azure AI Foundry
> portal, not in this repo.

## Architecture (Code → LLM → Code)

```
Excel workbook ──► excel_adapter ──► NPI input contract
                     │  (uses npi_constants.py — single source of truth)
                     │  deterministic facts computed in code:
                     │  mandatory gaps, TBDs, weight budget, missing STP,
                     │  critical-path delays, critical/recurring FRACAS,
                     │  Table 10 triggers (SW/EL/MECH >=1,800h, ILS, CERTIF),
                     │  PMO/QA indicators (metadata primary, sheet fallback)
                     ▼
              ┌── SE ──┐
              ├── PM ──┤  discipline LLM agents (Azure AI Foundry)
    agents ───┼─ PMO ──┼──► slim, gate- & discipline-scoped prompts
              ├── QA ──┤    sequential by default (TPM-safe backoff)
              ├── ENG ─┤    judgement only (calibrated severity + evidence)
              └── CM ──┘            │
                                    ▼
                        npi_decision.decide_gate()  ──►  DARK GREEN / ORANGE / RED
                                    │                    (deterministic, in code)
                                    └──► GATER agent (rationale only — cannot
                                         override the code decision) ──► human approval

Project profile ──► TAILORING agent ──► Tailoring Plan (Excel, local only)
                    (all 5 lifecycles + Table 3 & Table 10 anchors)
```

**Why this split?** In live Foundry evaluation, LLM agents detected essentially all
injected defects but occasionally mis-calibrated severity (minor findings → RED) or
drifted in output format. Deterministic code alone missed judgement-heavy signals. So:
**code owns standards constants, facts, and the decision; LLMs own professional
judgement; the GATER LLM owns only the narrative**, and a format-repair retry in the
orchestrator re-asks any agent whose verdict cannot be parsed (without letting API
errors overwrite valid responses).

## NPI 5.04 Standards Coverage (`npi_constants.py`)

Verified directly against the official 80-page Guide 800.01.02 v5.04 PDF:

- **23 supported gates** across all lifecycles:
  - **Main Development (Table 2, p. 19 — 13 gates):** `PDC`, `ERR`, `PDRR`, `DDRR`,
    `EMRR`, `FMRR`, `TRR`, `DCR`, `PRR`, `SPR`, `ST` (`S.T`), `COD`, `CSR`
  - **Additional official lifecycle gates (Ch. 5–8):** `PA`, `FSRR`, `FSS`, `PORR`,
    `FPRR`, `SPRR`, `DR` (*Demonstration Readiness Review*), `PCR` (*Project Closure
    Review*)
  - **Internal / legacy compatibility gates:** `SRR`, `CDRR`
- **5 active official lifecycle models (Table 1, p. 16)** (*Rapid Development was
  officially canceled in v5.00*):
  - **Standard Development & Production** (`PDC` → `CSR`, Plant Manager)
  - **Feasibility** (`ERR` → `FSRR` → `FSS`, Division Manager)
  - **MRO** (`PA` → `ERR` → `PORR` → `FPRR` → `SPRR`, Plant Manager)
  - **Build-to-Print (BTP)** (`PA` → `ERR` → `PORR` → `FPRR` → `SPR` → `ST` → `COD` → `CSR`, Plant Manager)
  - **Demonstrator** (`PA` → `ERR` → `PDRR` → `DDRR` → `DR` → `PCR`, Company Management — R&D/Investments; `>= $0.5M` entry)
- **Table 3 Gater Selection Tiers (p. 30):** Dev/Demonstrator NRE `> $40M` or BTP/MRO
  pre-production `>= $5M` → `Corporate_Approved_List`; otherwise `Plant_Or_Division`.
- **Table 4 (pp. 39–40) & Tables 5–8 IPT `F`/`AR` matrix** for all 23 gates.
- **Table 10 (p. 75) & §2.1.6.1 (p. 23) conditional triggers:** `SW`, `Electronics`,
  and `Mechanical` **`>= 1,800` work hours**; SW budget tiers (`<$50K`, `$50K–$100K`,
  `>$100K`); `ILS_In_Contract`; `Aviation_Licensing_Required`;
  `Includes_Hardware_Manufacturing`. Project-level mandatory vs. non-mandatory lists
  (`SDD`, `STD`, `HDP`, `LSA/MEA`).
- **§9.2 (p. 69) official 5 traffic-light statuses** (`YELLOW`, `LIGHT GREEN`,
  `DARK GREEN`, `ORANGE`, `RED`) and **7-day pre-gate quality-table lead time**
  (§3.3/§3.4, p. 27).
- **v5.04 revision (p. 2):** knowledge retention & IP protection integrated into
  tailoring guidance at Proposal, Evaluation, and Detailed Design gates.

### Agents (Azure AI Foundry, exact names)

**Orchestration layer**

| Agent | Role |
|---|---|
| **TAILORING** | Planning-Mode orchestrator (Ch. 2, 4–8, §10/11). Receives the 5 official lifecycle baselines, pre-computed Table 3 Gater tier, and deterministic Table 10 triggers; outputs applicable gates (`Required`/`Merged`/`Waived`), discipline involvement (`F`/`AR`), deliverables, `conditional_triggers`, and `waivers_requested` (`npi_tailoring.py`). |
| **GATER** | Rationale-only gate reviewer. Receives the code-computed decision, its basis and facts, and the parsed discipline outputs; returns `decision_echo` (verbatim), rationale, key risks, and QM7 actions. It never decides or overrides. |

**Discipline layer** (six agents; Review Mode is wired end-to-end in the harness)

| Agent | Discipline | Review-mode focus |
|---|---|---|
| **SE** | System Engineering | SRS/ICD maturity, open TBDs, weight/power budgets vs. system constraints, STP traceability |
| **PM** | Project Management | "Full Kit" readiness, formal approvals, Peer Review completion, zero open review comments on mandatory deliverables |
| **PMO** | Project Management Office | Milestones & critical path, budget/work-hour variance, overdue QM7 action items |
| **QA** | Quality Assurance (PPQA) | PPQA findings, open NCRs, Deliverables Quality Review Table timing (≥7 days), unapproved waivers, FRACAS |
| **ENG** | Engineering Team Lead (SW/EL/MECH) | Detailed-design maturity, technical-review closure, unit-test readiness; Table 10 artifacts when SW/EL/MECH ≥1,800 hrs |
| **CM** | Configuration Management | Formal releases in Mantara/TCS, release-level consistency, BOM/baseline integrity, ECO/ECP control |

### Gate → discipline routing

`npi_orchestrator.py` routes agents using `GATE_DISCIPLINE_MATRIX` from
`npi_constants.py` (`F` = full/mandatory, `AR` = as-required):

- `AR` disciplines run automatically if they have deliverables at the target gate in
  the workbook.
- `ENG` also activates automatically whenever `SW`, `Electronics`, or `Mechanical`
  work hours are **`>= 1,800`**.
- Users can also override routing manually by selecting a subset of agents per audit
  (enforced in both the Streamlit UI and the orchestrator).

### Deterministic decision rule (`npi_decision.py`)

Facts are computed **only** in code, each with an evidence string pointing at the
exact contract field (and `[trigger=...:met|not_met]` for conditional deliverables).
Severity is assigned by code, never trusted from an LLM:

- **RED** — any *blocking* fact: `Mandatory_IAI`/`Mandatory_Project` gate deliverable
  missing/not approved/not CM-released; system weight-budget exceedance; critical or
  recurring (≥3) FRACAS failure; missing STP traceability at TRR/PRR.
- **ORANGE** — any major/minor fact (including triggered `Mandatory_Conditional` gaps,
  open TBDs, critical-path delays, budget variance, late quality table, open NCRs,
  unapproved waivers, overdue QM7, PPQA not done), any discipline-agent `fail`
  (including LLM-only findings with no matching fact, flagged for human review), or an
  explicit `insufficient information` verdict.
- **DARK GREEN** — no facts and all evaluated disciplines pass.
- **INSUFFICIENT INFORMATION** — every evaluated agent returned unparseable/insufficient
  output and no facts exist.

## Orchestration & Quota Resilience

To handle Azure AI Foundry student/low TPM quotas reliably:

- **Sequential execution by default** (`max_workers=1`, configurable via parameter with
  optional `inter_agent_delay_s`).
- **TPM-window retry backoff** on `429`/rate-limit errors (`max_retries=5`, backoff
  `20s → 40s → 65s → 90s`), plus retry on transient 5xx/timeout errors.
- **Slim, gate- & discipline-scoped prompts**:
  - Compact JSON serialization (strips empty/`None` fields and redundant constant keys
    `Project_ID`/`Gate`).
  - Filters `pmo_schedule_budget`, `qa_audits_and_ncrs`, `cm_configuration_data`, and
    extra sheets by `target_gate`.
  - Routes unmapped extra sheets only to relevant disciplines (`ENG`, `SE`, `QA`).
  - Compacts large `SE` requirement sheets (>25 rows) to flagged/TBD/constraint/weight-
    budget/non-approved rows while keeping exact totals and TBD IDs in
    `deterministic_checks`.
  - Removed duplicate `pmo_schedule_budget` data from `QA`'s prompt.
- **Format-repair retry** re-asks any agent whose verdict cannot be parsed and ignores
  API errors during repair so valid raw outputs are never overwritten.
- **Lazy Azure initialization**: `npi_orchestrator.py` and `npi_tailoring.py` only
  require `AZURE_AI_PROJECT_ENDPOINT` and `DefaultAzureCredential` when calling Foundry, so
  offline deterministic audits and the UI roadmap work without `.env` configured.

## Repository layout (code only)

| File | Description |
|---|---|
| `npi_constants.py` | Single source of truth for NPI 5.04: 23 gates, 5 active lifecycles, Table 3 Gater tiers, Tables 4–8 `F`/`AR` matrix, Table 10 triggers & deliverable lists, §2.1.6.1 SW budget tiers, 5 official traffic-light statuses, and 7-day lead-time rule |
| `excel_adapter.py` | Fault-tolerant Excel → NPI-contract parser (token-safe sheet discovery, context-managed workbook reading for clean Windows handles); computes TBDs, weight budget vs. `SYSTEM CONSTRAINT`, Table 10 triggers, and PMO/QA indicators (from `Project_Metadata` with gate-scoped fallback to PMO/QA sheets) |
| `npi_decision.py` | Deterministic facts + decision layer: tolerant parsing of discipline outputs, comma-safe numeric parsing, Table 10 conditional trigger checks, gate-scoped PMO filtering, code-assigned severities, and basis/discrepancy reporting |
| `npi_orchestrator.py` | Gate-aware agent routing, slim prompt construction, sequential/configurable Foundry invocation (`429` backoff + format-repair retry), deterministic decision, GATER rationale call; CLI audit (`python npi_orchestrator.py`) |
| `npi_tailoring.py` | `TAILORING` agent invocation across all 5 official lifecycles with deterministic Table 3/Table 10 anchors, sanitized output filenames, and styled Excel export; CLI wizard (`python npi_tailoring.py`) writing to `tailoring_plans/` |
| `app.py` | **Main entry point** — Streamlit UI (3 tabs): sequential gate-by-gate **Project Roadmap** (stops after every gate for approval; GREEN advances, ORANGE requires corrected input or human override, RED requires corrected input), **Single-Gate Audit** (any input + agent filter + safe Copy-to-Clipboard button), and **NPI Tailoring Generator** (all 5 lifecycles, Table 10 inputs, Table 3 Gater tier). Cached Excel parsing and leak-free temp-file handling |
| `run_audit.py` | Minimal Tkinter file-picker CLI wrapping `run_gate_audit` + `print_concise_report` |
| `generate_and_test.py` | Generates 3 synthetic `DDRR` Excel cases (Green/Orange/Red) under `test_data/` and runs end-to-end audits via `npi_orchestrator.py` |
| `generate_multi_gate_test.py` | Generates `Multi_Gate_Test_Suite.xlsx` spanning `SRR`, `CDRR`, and `TRR` to verify gate-level filtering |
| `npi_agents_server.py` | Legacy standalone FastAPI tools server (not used in the current Azure AI Foundry workflow) |
| `python_files_guide.txt` | Bilingual (Hebrew + English) quick-reference guide explaining every Python file and its role |

Local-only (git-ignored, not in this repo): `.env`, generated workbooks (`*.xlsx`,
`test_data/`, `tailoring_plans/`), fictional validation datasets (`TETHERWATCH_*`,
`fictional_iai_npi_project/`, `PRJ-2028-AIR-07_NAVIT/`), evaluation artifacts, and
Foundry instruction drafts (`docs/foundry/`).

## Prerequisites

- Python 3.11+ (tested on Python 3.14)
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

Copy-Item .env.example .env   # then set your real Foundry project endpoint
az login
```

`.env`:

```dotenv
AZURE_AI_PROJECT_ENDPOINT=https://<your-resource>.services.ai.azure.com/api/projects/<your-project>
```

> Offline deterministic mode (Roadmap deterministic run and contract preview in
> `app.py`) works even without `.env` configured.

## Run

```powershell
# Streamlit UI (recommended): Project Roadmap + Single-Gate Audit + Tailoring
python -m streamlit run app.py

# CLI gate audit (file picker, then choose gate)
python run_audit.py

# Orchestrator CLI: python npi_orchestrator.py [excel] [gate] [agents,comma,separated]

# Tailoring wizard (interactive) -> tailoring_plans/<Project>_NPI_Tailoring_Plan.xlsx
python npi_tailoring.py

# Synthetic DDRR test generator + audit run
python generate_and_test.py
```

## Validation Status

- **Offline deterministic verification:**
  - `TETHERWATCH` A/B/C: **30/30** exact gate-decision matches.
  - `fictional_iai_npi_project` & `PRJ-2028-AIR-07_NAVIT`: all cases match expected
    statuses.
  - `test_data/` synthetic cases: PMO/QA fallback indicators verified (`QUALITY_TABLE_LATE`,
    `BUDGET_VARIANCE`, `QM7_OVERDUE`, `OPEN_MAJOR_NCR`, `schedule_variance_days`).
  - Table 10 `>= 1,800` hrs boundary (`SW`/`EL`/`MECH`), `ILS`, `Aviation_Licensing_Required`,
    SW budget tiers, Table 3 Gater tiers, and Table 4 routing verified.
  - Manual live agent checks performed via the Streamlit UI.
- **Live Foundry sample (earlier baseline, prior to prompt slimming & backoff upgrade):**
  - 4/4 sampled `TETHERWATCH` workbooks matched ground truth (`A_ERR` DARK GREEN,
    `B_PDRR` ORANGE, `B_DDRR` RED, `B_TRR` RED); 100% of responding agents matched
    expected verdict category; 3/3 format-drift cases recovered automatically by
    format-repair retry. Prompt slimming and `(20, 40, 65, 90)`s sequential backoff were
    added afterward to address the `429` student TPM quota errors observed in that run.

## Limitations & Next Steps

- Agent system prompts live in the Foundry portal; this repo contains the harness
  (standards constants, parsing, routing, orchestration, deterministic decision) only.
- Planning Mode runs the single `TAILORING` agent (discipline agents are not invoked
  separately during tailoring).
- Planned next steps:
  - Offline `pytest` regression suite (and pinned `requirements.txt` versions).
  - Direct UI bridge in `app.py` (`Send Generated Tailoring Plan → Review Mode`).
  - Executive Excel audit report export alongside the JSON download.
  - Azure AI Document Intelligence extraction for scanned PDFs and Azure AI Search
    (RAG) over company standards.
