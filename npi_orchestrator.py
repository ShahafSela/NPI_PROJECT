import json
import os
import sys
import time
import tkinter as tk
from tkinter import filedialog
from concurrent.futures import ThreadPoolExecutor, as_completed
from dotenv import load_dotenv
from azure.identity import AzureCliCredential
from azure.ai.projects import AIProjectClient
from excel_adapter import parse_excel_to_npi_contract
from npi_decision import decide_gate, parse_discipline_result

load_dotenv()

PROJECT_ENDPOINT = os.environ["AZURE_AI_PROJECT_ENDPOINT"]
DISCIPLINE_AGENTS = ["SE", "PM", "PMO", "QA", "ENG", "CM"]
GATER_AGENT_NAME = "GATER"

GATE_DISCIPLINE_MATRIX = {
    "ERR":  {"PM": "F", "SE": "F", "PMO": "F", "QA": "F", "CM": "AR", "ENG": "AR"},  # guide Table 2: ENG/CM are AR at ERR
    "SRR":  {"PM": "F", "SE": "F", "PMO": "F", "QA": "F", "CM": "AR", "ENG": "AR"},
    "PDRR": {"PM": "F", "SE": "F", "PMO": "F", "QA": "F", "CM": "F",  "ENG": "AR"},
    "CDRR": {"PM": "F", "SE": "F", "PMO": "F", "QA": "F", "CM": "F",  "ENG": "F"},
    "DDRR": {"PM": "F", "SE": "F", "PMO": "F", "QA": "F", "CM": "F",  "ENG": "F"},
    "TRR":  {"PM": "F", "SE": "F", "PMO": "F", "QA": "F", "CM": "F",  "ENG": "F"},
    "PRR":  {"PM": "F", "SE": "AR","PMO": "F", "QA": "F", "CM": "F",  "ENG": "F"},
}

credential = AzureCliCredential()


def get_relevant_agents(gate_name: str, contract: dict, selected_agents: list[str] | None = None) -> tuple[list[str], dict[str, str]]:
    """
    Determines which discipline agents to run and why others are skipped.
    If `selected_agents` is provided by the user, only those valid agents are executed.
    """
    gate_key = gate_name.upper().strip()
    gate_rules = GATE_DISCIPLINE_MATRIX.get(gate_key, {d: "F" for d in DISCIPLINE_AGENTS})

    # If the user explicitly filtered specific agents:
    if selected_agents:
        normalized = [a.upper().strip() for a in selected_agents if a.strip()]
        invalid = [a for a in normalized if a not in DISCIPLINE_AGENTS]
        if invalid:
            raise ValueError(f"Unknown agent(s): {invalid}. Valid options: {DISCIPLINE_AGENTS}")

        to_run = [d for d in DISCIPLINE_AGENTS if d in normalized]
        skipped_reasons = {
            d: "Excluded by user filter (not selected for this run)."
            for d in DISCIPLINE_AGENTS
            if d not in to_run
        }
        return to_run, skipped_reasons

    # Otherwise, apply automatic NPI 5.04 Gate-Aware Routing:
    deliverables = contract.get("deliverables", [])
    active_disciplines_in_excel = {
        str(d.get("Discipline", "")).upper().strip()
        for d in deliverables
        if str(d.get("Gate", gate_key)).upper().strip() == gate_key
    }
    sw_hours = float(contract.get("project_metadata", {}).get("SW_Work_Hours", 0) or 0)

    to_run = []
    skipped_reasons = {}
    for disc in DISCIPLINE_AGENTS:
        role_type = gate_rules.get(disc, "F")
        if role_type == "F":
            to_run.append(disc)
        elif role_type == "AR":
            if disc in active_disciplines_in_excel or (disc == "ENG" and sw_hours > 1800):
                to_run.append(disc)
            else:
                skipped_reasons[disc] = f"Not required (N/A) for gate {gate_key} under project tailoring."

    return to_run, skipped_reasons


def invoke_single_agent(agent_name: str, prompt: str, max_retries: int = 3) -> dict:
    """Invokes a Foundry agent by name with automatic retry on 429 rate-limit errors."""
    for attempt in range(1, max_retries + 1):
        try:
            with AIProjectClient(endpoint=PROJECT_ENDPOINT, credential=credential) as project_client:
                openai_client = project_client.get_openai_client()
                response = openai_client.responses.create(
                    input=prompt,
                    extra_body={
                        "agent_reference": {
                            "name": agent_name,
                            "type": "agent_reference",
                        }
                    },
                )
                return {
                    "agent": agent_name,
                    "raw_response": response.output_text,
                }
        except Exception as e:
            err_str = str(e)
            if "429" in err_str and attempt < max_retries:
                wait_sec = 15 * attempt
                print(f"   [Rate Limit 429] {agent_name} waiting {wait_sec}s before retry ({attempt}/{max_retries})...")
                time.sleep(wait_sec)
                continue
            return {
                "agent": agent_name,
                "verdict": "insufficient information",
                "error": err_str,
            }


def build_discipline_prompt(discipline: str, contract: dict) -> str:
    """Packages the relevant slice of the input contract for each discipline agent, filtered by gate & discipline."""
    target_gate = contract["target_gate"].upper().strip()
    all_deliverables = contract.get("deliverables", [])

# 1. Filter by Gate if a 'Gate' column exists in the Excel sheet
    has_gate_col = any("Gate" in d and str(d.get("Gate", "")).strip() for d in all_deliverables)
    gate_deliverables = (
        [d for d in all_deliverables if str(d.get("Gate", "")).upper().strip() == target_gate]
        if has_gate_col
        else all_deliverables
    )

    # 2. Gate-phase context hint so agents do NOT demand late-lifecycle artifacts at early gates
    gate_phase_rules = (
        "GATE-PHASE LIFECYCLE RULE (NPI 5.04): Evaluate ONLY artifacts appropriate for the current gate phase. "
        "At ERR/PDRR (evaluation / preliminary phase), only planning & requirements artifacts (e.g., SDP, SRS) apply — "
        "NEVER fail ERR or PDRR for missing detailed design (SDD), test descriptions (STD), test reports (STR), VDD or ATP/ATR, "
        "which belong to later gates (DDRR/EMRR/FMRR/TRR/DCR). SDD and HDP are non-mandatory (guide Table 10) and must not fail any gate by themselves."
    )

    base_payload = {
        "mode": "Review",
        "target_gate": target_gate,
        "your_primary_discipline": discipline,
        "lifecycle_guidance": gate_phase_rules,
        "project_metadata": contract["project_metadata"],
        "gate_deliverables": gate_deliverables,
        # Code-computed facts (sums, TBD ids, metadata indicators). Agents must
        # cite these verbatim and must NOT recompute them or claim them missing.
        "deterministic_facts": contract.get("deterministic_checks", {}),
    }

    if contract.get("additional_unmapped_sheets"):
        base_payload["additional_sheets"] = contract["additional_unmapped_sheets"]

    if discipline == "SE":
        base_payload["se_engineering_data"] = contract.get("se_engineering_data", {})
    elif discipline == "PMO":
        base_payload["pmo_schedule_budget"] = contract.get("pmo_schedule_budget", [])
    elif discipline == "QA":
        base_payload["qa_audits_and_ncrs"] = contract.get("qa_audits_and_ncrs", [])
        base_payload["pmo_schedule_budget"] = contract.get("pmo_schedule_budget", [])
    elif discipline == "CM":
        base_payload["cm_configuration_data"] = contract.get("cm_configuration_data", [])

    severity_rubric = (
        "SEVERITY & EVIDENCE RUBRIC (binding): "
        "(1) Every finding MUST cite evidence from deterministic_facts, gate_deliverables, or project_metadata (exact IDs/values). "
        "Never recompute sums/counts that deterministic_facts already provides, and never claim a value is missing if it appears there or in project_metadata. "
        "(2) Severity: Critical = blocking only (Mandatory_IAI/Mandatory_Project deliverable missing/not approved/not CM-released, safety block, FRACAS critical, system budget limit exceeded). "
        "Major = Mandatory_Conditional gaps when triggered (e.g. SW>1800h), open major NCR, PPQA not done, critical-path delay. "
        "Minor = Non-Mandatory items, timing-only issues (e.g. quality table <7 days but submitted), minor TBDs with a closure path. "
        "(3) Verdict mapping: 'pass' if no Critical/Major findings (Minor findings allowed); 'fail' only if a Critical or Major finding exists in YOUR discipline; "
        "'insufficient information' only if a required input is truly absent. "
        "(4) Audit ONLY deliverables/evidence relevant to your discipline and to this gate's gate_deliverables list; do not demand artifacts of later gates. "
        "The final gate decision is computed deterministically in code from your structured findings -- calibrated severity matters more than volume of findings."
    )

    return (
        f"Execute NPI 5.04 Gate Audit in Review Mode for gate '{target_gate}'.\n"
        f"Write all findings and descriptions strictly in English.\n"
        f"{severity_rubric}\n"
        f"Analyze the following standardized project input contract and return ONLY your Uniform Response Contract JSON:\n\n"
        f"{json.dumps(base_payload, indent=2, ensure_ascii=False)}"
    )


def _extract_json_block(text: str) -> dict:
    """Safely extracts the FIRST valid JSON object from model output, ignoring duplicates."""
    start = text.find("{")
    if start == -1:
        raise ValueError("No JSON object found in response")
    decoder = json.JSONDecoder()
    obj, _ = decoder.raw_decode(text, start)
    return obj


def run_gate_audit(
    excel_path: str,
    gate_name: str = "DDRR",
    selected_agents: list[str] | None = None,
    use_llm_rationale: bool = True,
) -> dict:
    """End-to-End: Excel -> Discipline Agents (LLM judgement) -> Deterministic Decision (code)
    -> optional GATER rationale (LLM narration only; cannot override the code decision)."""
    print(f"\n[1/3] Parsing Excel file '{excel_path}' for gate '{gate_name}'...")
    contract = parse_excel_to_npi_contract(excel_path, gate_name)
    project_id = contract["project_metadata"].get("Project_ID", "UNKNOWN")

    agents_to_run, skipped_reasons = get_relevant_agents(gate_name, contract, selected_agents)
    is_partial_scope = bool(selected_agents)

    print(f"[2/3] Running {agents_to_run} agents (throttled to stay within student TPM quota)...")
    if skipped_reasons:
        print(f"      Skipped agents: {list(skipped_reasons.keys())}")

    discipline_results = {
        disc: {
            "agent": disc,
            "verdict": "not_evaluated",
            "reason": reason,
        }
        for disc, reason in skipped_reasons.items()
    }

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = {
            executor.submit(
                invoke_single_agent,
                disc,
                build_discipline_prompt(disc, contract),
            ): disc
            for disc in agents_to_run
        }
        for future in as_completed(futures):
            disc = futures[future]
            res = future.result()
            discipline_results[disc] = res
            status_msg = f"ERROR: {res['error']}" if "error" in res else "completed"
            print(f"   -> {disc}: {status_msg}")

    # Format-repair retry: LLM output format drifts nondeterministically; if a
    # discipline response has no parseable verdict, re-ask once with an explicit
    # schema reminder instead of letting a format failure downgrade the gate.
    for disc in agents_to_run:
        probe = parse_discipline_result(disc, discipline_results.get(disc, {}))
        if probe["verdict"] != "unknown":
            continue
        print(f"   -> {disc}: verdict unparseable, requesting format repair...")
        repair_prompt = (
            build_discipline_prompt(disc, contract)
            + "\n\nFORMAT REPAIR (binding): Your previous response could not be parsed. "
              "Return ONLY one JSON object with EXACTLY these top-level keys: "
              "\"agent\", \"verdict\" (value exactly one of: pass | fail | insufficient information), "
              "\"findings\" (array of {\"id\",\"severity\":\"Critical|Major|Minor\",\"category\",\"description\",\"evidence\"}), "
              "\"confidence\" (low|medium|high), \"escalate\" ({\"required\": true|false, \"reason\": \"...\"}). "
              "No prose outside the JSON."
        )
        repaired = invoke_single_agent(disc, repair_prompt)
        if parse_discipline_result(disc, repaired)["verdict"] != "unknown":
            discipline_results[disc] = repaired
            print(f"   -> {disc}: format repaired")
        else:
            print(f"   -> {disc}: format repair failed (will be treated as insufficient information)")

    # --- Deterministic decision layer (Code -> LLM -> Code) ---
    # Facts and the final decision are computed in code (npi_decision.py).
    # The GATER LLM is consulted ONLY for rationale; it cannot change the decision.
    print("[3/3] Computing deterministic gate decision from facts + discipline verdicts...")
    parsed_disciplines = {
        disc: parse_discipline_result(disc, discipline_results.get(disc, {}))
        for disc in DISCIPLINE_AGENTS
    }
    decision = decide_gate(contract, parsed_disciplines)
    parsed_summary = {
        "project_id": project_id,
        "gate": gate_name,
        "audit_scope": "PARTIAL (User-Filtered)" if is_partial_scope else "FULL GATE AUDIT",
        "evaluated_agents": agents_to_run,
        "approved_agents": decision["approved_agents"],
        "rejected_agents": decision["rejected_agents"],
        "final_decision": decision["final_decision"],
        "decision_source": decision["decision_source"],
        "decision_basis": decision["decision_basis"],
        "deterministic_facts": decision["deterministic_facts"],
        "fact_counts": decision["fact_counts"],
        "llm_only_fail_agents": decision["llm_only_fail_agents"],
        "insufficient_agents": decision["insufficient_agents"],
    }
    print(f"      Deterministic decision: {decision['final_decision']} "
          f"(blocking={decision['fact_counts']['blocking']}, major={decision['fact_counts']['major']}, "
          f"minor={decision['fact_counts']['minor']})")

    if use_llm_rationale:
        print("      Asking GATER agent for rationale only (decision is fixed by code)...")
        rationale_schema = {
            "decision_echo": decision["final_decision"],
            "rationale": "Concise justification consistent with decision_basis",
            "key_risks": ["Risk 1"],
            "qm7_actions": [{"action": "...", "owner_discipline": "PM", "evidence": "..."}],
        }
        gater_prompt = (
            f"You are the GATER agent in RATIONALE-ONLY mode. A deterministic rulebook has ALREADY decided this gate.\n"
            f"Project '{project_id}', gate '{gate_name}', deterministic decision: {decision['final_decision']}.\n"
            f"RULES:\n"
            f"1. Output ONLY a single valid raw JSON object in English matching this structure (do NOT change the decision):\n"
            f"{json.dumps(rationale_schema, indent=2)}\n"
            f"2. decision_echo MUST equal '{decision['final_decision']}' exactly. Every claim must cite evidence from the deterministic facts or discipline findings below.\n"
            f"3. Agents marked 'not_evaluated' were intentionally excluded -- do not penalize them.\n\n"
            f"Decision basis (code):\n{json.dumps(decision['decision_basis'], indent=2, ensure_ascii=False)}\n\n"
            f"Deterministic facts (code):\n{json.dumps(decision['deterministic_facts'], indent=2, ensure_ascii=False)}\n\n"
            f"Parsed discipline outputs:\n{json.dumps({a: parsed_disciplines[a] for a in agents_to_run}, indent=2, ensure_ascii=False, default=str)}"
        )
        gater_result = invoke_single_agent(GATER_AGENT_NAME, gater_prompt)
        try:
            parsed_summary["gater_rationale"] = _extract_json_block(gater_result.get("raw_response", ""))
        except Exception as e:
            parsed_summary["gater_rationale_error"] = f"{type(e).__name__}: {e}; raw={str(gater_result)[:500]}"

    return {
        "project_id": project_id,
        "gate": gate_name,
        "evaluated_agents": agents_to_run,
        "skipped_agents": skipped_reasons,
        "summary": parsed_summary,
        "discipline_outputs": discipline_results,
        "parsed_discipline_outputs": parsed_disciplines,
        "deterministic_facts": decision["deterministic_facts"],
    }


def print_concise_report(report: dict):
    """Prints the scope, final decision, approved agents, and non-approving agents with reasons."""
    summary = report.get("summary", {})
    print("\n================ GATE AUDIT SUMMARY ================")
    print(f"Project: {report.get('project_id')} | Gate: {report.get('gate')}")

    if "final_decision" not in summary:
        print(summary.get("raw_fallback", "No decision returned."))
        print("====================================================\n")
        return

    evaluated = summary.get("evaluated_agents", report.get("evaluated_agents", []))
    approved = summary.get("approved_agents", [])
    rejected = summary.get("rejected_agents", [])

    print(f"Audit Scope: {summary.get('audit_scope', 'N/A')}")
    print(f"Evaluated Agents: {', '.join(evaluated) if evaluated else 'None'}")
    print(f"Final Decision: {summary['final_decision']}")
    if summary.get("decision_source"):
        print(f"Decision Source: {summary['decision_source']}")
    for basis_line in (summary.get("decision_basis") or [])[:6]:
        print(f"  Basis: {basis_line}")
    print(f"Approved Agents: {', '.join(approved) if approved else 'None'}")

    if not rejected:
        print("Non-Approving Agents: None")
    else:
        print("\nNon-Approving Agents & Rejection Reasons:")
        for item in rejected:
            agent = item.get("agent", "UNKNOWN")
            verdict = item.get("verdict", "fail")
            reasons = "; ".join(item.get("reasons", [])) or "No specific reason provided"
            print(f"  - {agent} ({verdict}): {reasons}")
    print("====================================================\n")


if __name__ == "__main__":
    # Supports CLI args: python npi_orchestrator.py [excel_path] [gate] [comma_separated_agents]
    # Or interactive file dialog + prompt if run without arguments
    if len(sys.argv) > 1:
        excel_file = sys.argv[1]
        gate = sys.argv[2] if len(sys.argv) > 2 else "DDRR"
        agents_arg = sys.argv[3].split(",") if len(sys.argv) > 3 else None
    else:
        root = tk.Tk()
        root.withdraw()
        excel_file = filedialog.askopenfilename(
            title="Select NPI Project Excel File",
            filetypes=[("Excel files", "*.xlsx *.xls")],
        )
        if not excel_file:
            print("No file selected. Exiting.")
            sys.exit(0)

        gate = input("Enter target gate (press Enter for default 'DDRR'): ").strip() or "DDRR"
        raw_agents = input(
            f"Enter agents to run comma-separated {DISCIPLINE_AGENTS} (or press Enter for ALL relevant): "
        ).strip()
        agents_arg = [a.strip() for a in raw_agents.split(",") if a.strip()] if raw_agents else None

    report = run_gate_audit(excel_file, gate_name=gate, selected_agents=agents_arg)
    print_concise_report(report)