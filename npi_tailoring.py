import json
import os
import re
import time
from pathlib import Path
import pandas as pd
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from dotenv import load_dotenv
from npi_constants import (
    GATE_LABELS,
    LIFECYCLE_MODELS,
    TABLE10_DELIVERABLES,
    build_lifecycle_baselines_summary,
    evaluate_table10_triggers,
    recommend_lifecycle_model_hint,
)
from npi_decision import _num, extract_json_object

load_dotenv()

TAILORING_AGENT_NAME = "TAILORING"  # Ensure exact match with your Foundry portal agent name
RATE_LIMIT_BACKOFF_SECONDS = (20, 40, 65, 90)

_credential = None


def _get_endpoint() -> str:
    endpoint = os.environ.get("AZURE_AI_PROJECT_ENDPOINT", "").strip()
    if not endpoint:
        raise RuntimeError(
            "AZURE_AI_PROJECT_ENDPOINT is not configured. Copy .env.example to .env and set your Foundry project endpoint."
        )
    return endpoint


def _get_credential():
    global _credential
    if _credential is None:
        from azure.identity import AzureCliCredential
        from azure.identity import DefaultAzureCredential 
        _credential = DefaultAzureCredential()
    return _credential


def _extract_json_block(text: str) -> dict:
    """Safely extracts the FIRST valid JSON object from model output, ignoring duplicates."""
    return extract_json_object(text)


AUTO_LIFECYCLE = "Propose from the document"


def propose_lifecycle_model(profile: dict) -> tuple[str, str]:
    """Asks the TAILORING agent to pick one official lifecycle before the Table 3 / Table 10 anchors are computed."""
    from azure.ai.projects import AIProjectClient

    hint = recommend_lifecycle_model_hint(profile, str(profile.get("Scope_Description", "")))
    facts = {k: v for k, v in profile.items() if k != "Lifecycle_Model"}
    prompt = (
        "Choose the single NPI 5.04 lifecycle model that best fits the project below.\n"
        f"{build_lifecycle_baselines_summary()}\n\n"
        "DETERMINISTIC LIFECYCLE BASELINE HINT (from code rules — justify clearly if you deviate):\n"
        f"- Suggested model: {hint['suggested_model']}\n"
        f"- Reason: {hint['reason']}\n\n"
        "DISAMBIGUATION RULE (binding): Do NOT select `Feasibility` solely because budget is below $5M. "
        "If the project builds a one-off physical prototype/pod for tunnel or flight demonstration with budget >= $0.5M "
        "(and no serial production), select `Demonstrator` (PA, ERR, PDRR, DDRR, DR, PCR).\n\n"
        'Return ONLY JSON: {"lifecycle_model": "<name>", "rationale": "<two sentences>"}. '
        f"<name> must be exactly one of: {json.dumps(list(LIFECYCLE_MODELS))}.\n\n"
        f"Project:\n{json.dumps(facts, ensure_ascii=False)}"
    )
    for attempt in range(len(RATE_LIMIT_BACKOFF_SECONDS) + 1):
        try:
            with AIProjectClient(endpoint=_get_endpoint(), credential=_get_credential()) as client:
                response = client.get_openai_client().responses.create(
                    input=prompt,
                    extra_body={"agent_reference": {"name": TAILORING_AGENT_NAME, "type": "agent_reference"}},
                )
            break
        except Exception as e:
            if "429" not in str(e) or attempt == len(RATE_LIMIT_BACKOFF_SECONDS):
                raise
            time.sleep(RATE_LIMIT_BACKOFF_SECONDS[attempt])
    answer = extract_json_object(response.output_text)
    chosen = str(answer.get("lifecycle_model", "")).strip().lower()
    for name in LIFECYCLE_MODELS:
        if name.lower() == chosen:
            return name, str(answer.get("rationale", ""))
    raise RuntimeError(f"No official lifecycle could be matched to '{chosen}'. Select the lifecycle model manually.")


EXTRACTED_FACT_NUMERIC_FIELDS = (
    "Budget_USD",
    "SW_Work_Hours",
    "Electronics_Work_Hours",
    "Mechanical_Work_Hours",
)
EXTRACTED_FACT_BOOL_FIELDS = (
    "ILS_In_Contract",
    "Aviation_Licensing_Required",
)


def _normalize_yes_no(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return "Yes" if value else "No"
    s = str(value).strip().lower()
    if s in ("yes", "true", "1", "y", "required"):
        return "Yes"
    if s in ("no", "false", "0", "n", "not required", "none", "n/a"):
        return "No"
    return None


def _build_gate_name_glossary(lifecycle_model: str) -> str:
    """Build exact official gate-code -> full-name glossary for the prompt."""
    info = LIFECYCLE_MODELS.get(lifecycle_model)
    gates = info["gates"] if info else list(GATE_LABELS.keys())
    lines = []
    for code in gates:
        full_name = GATE_LABELS.get(code, code)
        note = ""
        if code == "DR":
            note = " (testing/flight demonstration readiness — NOT Design Review)"
        elif code == "PCR":
            note = " (NOT generic 'project completion review')"
        lines.append(f"  - {code} = {full_name}{note}")
    return "\n".join(lines)


def _normalize_gate_names(plan: dict) -> None:
    """Ensure every applicable_gates entry carries the canonical NPI 5.04 Gate_Name."""
    for g in plan.get("applicable_gates") or []:
        if not isinstance(g, dict):
            continue
        code = str(g.get("Gate", "")).strip().upper()
        if code in GATE_LABELS:
            g["Gate"] = code
            g["Gate_Name"] = GATE_LABELS[code]


def extract_project_facts_from_text(scope_text: str, max_retries: int = 5) -> dict:
    """Lightweight extract-first LLM call returning structured project parameters + exact quote evidence."""
    text = (scope_text or "").strip()
    empty = {f: None for f in EXTRACTED_FACT_NUMERIC_FIELDS + EXTRACTED_FACT_BOOL_FIELDS}
    if not text:
        return empty

    schema = {
        "Budget_USD": 1800000,
        "Budget_USD_evidence": "exact quote from text, or empty string if null",
        "SW_Work_Hours": 1500,
        "SW_Work_Hours_evidence": "exact quote from text, or empty string if null",
        "Electronics_Work_Hours": 2600,
        "Electronics_Work_Hours_evidence": "exact quote from text, or empty string if null",
        "Mechanical_Work_Hours": 1100,
        "Mechanical_Work_Hours_evidence": "exact quote from text, or empty string if null",
        "ILS_In_Contract": "No",
        "ILS_In_Contract_evidence": "exact quote from text, or empty string if null",
        "Aviation_Licensing_Required": "No",
        "Aviation_Licensing_Required_evidence": "exact quote from text, or empty string if null",
    }
    prompt = (
        "Extract ONLY explicitly stated project parameters from the text below.\n"
        "RULES:\n"
        "1. Return ONLY a single valid raw JSON object matching the schema below.\n"
        "2. If a field is NOT explicitly stated in the text, set its value to null and its _evidence to \"\".\n"
        "3. Convert budget strings like '1.8 million USD' to numeric 1800000. Convert hours like '2,600' to numeric 2600.\n"
        "4. For ILS_In_Contract and Aviation_Licensing_Required, output \"Yes\", \"No\", or null.\n"
        "   Note: flight-test safety approval alone without product certification means Aviation_Licensing_Required=\"No\".\n"
        f"Schema:\n{json.dumps(schema, indent=2)}\n\n"
        f"Text:\n{text[:12000]}"
    )

    from azure.ai.projects import AIProjectClient

    endpoint = _get_endpoint()
    cred = _get_credential()

    for attempt in range(1, max_retries + 1):
        try:
            with AIProjectClient(endpoint=endpoint, credential=cred) as client:
                response = client.get_openai_client().responses.create(
                    input=prompt,
                    extra_body={"agent_reference": {"name": TAILORING_AGENT_NAME, "type": "agent_reference"}},
                )
            data = _extract_json_block(response.output_text)
            return data if isinstance(data, dict) else empty
        except Exception as e:
            err_str = str(e)
            if ("429" in err_str or "rate limit" in err_str.lower()) and attempt < max_retries:
                wait_sec = RATE_LIMIT_BACKOFF_SECONDS[min(attempt - 1, len(RATE_LIMIT_BACKOFF_SECONDS) - 1)]
                print(f"   [Rate Limit 429] Waiting {wait_sec}s before retry ({attempt}/{max_retries})...")
                time.sleep(wait_sec)
                continue
            raise RuntimeError(f"Fact extraction failed: {err_str}") from e


def reconcile_scope_vs_form(form_inputs: dict, extracted_facts: dict) -> list[dict]:
    """Deterministically compare form inputs against extracted document facts."""
    if not isinstance(form_inputs, dict) or not isinstance(extracted_facts, dict):
        return []
    mismatches: list[dict] = []

    for field in EXTRACTED_FACT_NUMERIC_FIELDS:
        ext_raw = extracted_facts.get(field)
        ext_num = _num(ext_raw)
        if ext_num is None:
            continue
        form_raw = form_inputs.get(field)
        form_num = _num(form_raw)
        if form_num is None or abs(form_num - ext_num) > 1e-6:
            mismatches.append({
                "field": field,
                "form_value": form_raw,
                "document_value": ext_num,
                "evidence": str(extracted_facts.get(f"{field}_evidence", "") or "").strip(),
            })

    for field in EXTRACTED_FACT_BOOL_FIELDS:
        ext_norm = _normalize_yes_no(extracted_facts.get(field))
        if ext_norm is None:
            continue
        form_norm = _normalize_yes_no(form_inputs.get(field))
        if form_norm != ext_norm:
            mismatches.append({
                "field": field,
                "form_value": form_inputs.get(field),
                "document_value": ext_norm,
                "evidence": str(extracted_facts.get(f"{field}_evidence", "") or "").strip(),
            })

    return mismatches


def _validate_tailoring_plan(plan: dict, project_profile: dict, lifecycle_hint: dict) -> list[str]:
    """Deterministic post-LLM checks for lifecycle mismatch, empty Required gates, and phase-mismatched artifacts."""
    warnings: list[str] = []
    chosen_model = str(plan.get("lifecycle_model") or project_profile.get("Lifecycle_Model") or "").strip()
    suggested_model = str(lifecycle_hint.get("suggested_model") or "").strip()

    if suggested_model == "Demonstrator" and chosen_model.lower() == "feasibility":
        msg = (
            f"Lifecycle mismatch: plan selected 'Feasibility', but deterministic rules suggest "
            f"'Demonstrator' ({lifecycle_hint.get('reason', '')}). Confirm with PM/Gater before proceeding."
        )
        warnings.append(msg)
        plan.setdefault("consistency_warnings", []).append({
            "field": "Lifecycle_Model",
            "form_value": chosen_model,
            "document_value": suggested_model,
            "evidence": lifecycle_hint.get("reason", ""),
        })

    required_gates = [
        str(g.get("Gate", "")).strip().upper()
        for g in (plan.get("applicable_gates") or [])
        if isinstance(g, dict) and str(g.get("Status", "")).strip().lower() == "required" and str(g.get("Gate", "")).strip()
    ]
    delivs = [d for d in (plan.get("deliverables_plan") or []) if isinstance(d, dict)]
    by_gate: dict[str, list[dict]] = {}
    for d in delivs:
        g = str(d.get("Gate", "")).strip().upper()
        by_gate.setdefault(g, []).append(d)

    empty_gates = [g for g in required_gates if not by_gate.get(g)]
    if empty_gates:
        warnings.append(
            f"Required gate(s) with 0 deliverables assigned: {', '.join(empty_gates)}. "
            "Distribute deliverables across every Required gate before approving."
        )

    late_markers = ("atr", "acceptance test report", "final report", "final compatibility", "lessons learned", "str ")
    for g in ("PA", "ERR"):
        for d in by_gate.get(g, []):
            name_low = f" {str(d.get('Artifact_Name', '')).lower()} "
            if any(m in name_low for m in late_markers):
                warnings.append(
                    f"Phase mismatch: '{d.get('Artifact_Name', '?')}' is assigned to early gate '{g}' "
                    "(test reports / final reports belong at DR/TRR/FPRR/PCR/closure gates, not PA/ERR)."
                )

    return warnings


def invoke_tailoring_agent(project_profile: dict, max_retries: int = 5) -> dict:
    """Calls the Foundry Tailoring agent using general NPI 5.04 tailoring principles across all 5 official lifecycles."""
    rationale = ""
    lifecycle_hint = recommend_lifecycle_model_hint(project_profile, str(project_profile.get("Scope_Description", "")))
    if project_profile.get("Lifecycle_Model") == AUTO_LIFECYCLE:
        # Updated in place so the Excel export records the chosen model too.
        project_profile["Lifecycle_Model"], rationale = propose_lifecycle_model(project_profile)
    selected_model = project_profile.get("Lifecycle_Model", "Standard Development & Production")
    computed_triggers = evaluate_table10_triggers(project_profile)
    lifecycle_baselines = build_lifecycle_baselines_summary()
    gate_glossary = _build_gate_name_glossary(selected_model)

    schema_example = {
        "project_id": project_profile.get("Project_ID", "PRJ-NEW-01"),
        "lifecycle_model": selected_model,
        "gater_tier": computed_triggers["gater_tier"],
        "tailoring_summary": "Executive rationale citing IAI NPI 5.04 Ch. 2, 4-8, §10/11, Table 3, Table 10 & Appendix B",
        "extracted_scope_facts": {
            "Budget_USD": None,
            "Budget_USD_evidence": "",
            "SW_Work_Hours": None,
            "SW_Work_Hours_evidence": "",
            "Electronics_Work_Hours": None,
            "Electronics_Work_Hours_evidence": "",
            "Mechanical_Work_Hours": None,
            "Mechanical_Work_Hours_evidence": "",
            "ILS_In_Contract": None,
            "ILS_In_Contract_evidence": "",
            "Aviation_Licensing_Required": None,
            "Aviation_Licensing_Required_evidence": "",
        },
        "applicable_gates": [
            {
                "Gate": "Standard: PDC|ERR|PDRR|DDRR|EMRR|FMRR|TRR|DCR|PRR|SPR|ST|COD|CSR | Feasibility: ERR|FSRR|FSS | MRO: PA|ERR|PORR|FPRR|SPRR | BTP: PA|ERR|PORR|FPRR|SPR|ST|COD|CSR | Demonstrator: PA|ERR|PDRR|DDRR|DR|PCR",
                "Gate_Name": "Canonical full name from the official glossary below",
                "Status": "Required | Merged | Waived",
                "Merged_Into_Or_Notes": "e.g., Standalone gate OR Merged with PORR",
                "Mandatory_Disciplines": ["PM", "SE", "PMO", "QA"],
                "AR_Disciplines": ["CM", "ENG"],
                "Rationale": "Project-specific justification per NPI 5.04",
            }
        ],
        "deliverables_plan": [
            {
                "Project_ID": project_profile.get("Project_ID", "PRJ-NEW-01"),
                "Gate": "DDRR",
                "Artifact_ID": "DOC-DDRR-01",
                "Artifact_Name": "System Requirements Specification (SRS)",
                "Discipline": "SE",
                "Mandatory_Type": "Mandatory_IAI | Mandatory_Project | Mandatory_Conditional | Non-Mandatory",
                "Trigger_Rule": "Always | SW work hours >= 1,800 (Table 10) | ...",
                "Release_Level": "P | U | F | V",
                "Artifact_Status": "Planned",
                "CM_Released": "No",
                "Peer_Review_Done": "No",
                "Open_Review_Comments": 0,
                "Guide_Reference": "NPI 5.04 Table 10 / Ch. 4-8",
            }
        ],
        "conditional_triggers": {
            "sw_over_1800_hrs": computed_triggers["sw_ge_1800_hrs"],
            "electronics_over_1800_hrs": computed_triggers["electronics_ge_1800_hrs"],
            "mechanical_over_1800_hrs": computed_triggers["mechanical_ge_1800_hrs"],
            "hardware_manufacturing": computed_triggers["hardware_manufacturing"],
            "aviation_certification": computed_triggers["aviation_certification"],
            "ils_required": computed_triggers["ils_required"],
            "standard_npi_mandatory": computed_triggers["standard_npi_mandatory"],
        },
        "waivers_requested": [
            {
                "item": "<Gate or Deliverable>",
                "justification": "<Profile-based reason>",
                "approval_authority": "Gater | Plant_Manager | Division_Manager",
            }
        ],
    }

    demo_rule = ""
    if "demonstrator" in selected_model.lower():
        demo_rule = (
            "   - Demonstrator anchor artifacts (Guide pp. 59 & 65): include Compatibility/Incompatibility Report "
            "(preliminary at ERR, final at PCR) comparing the demonstrator vs. the final product.\n"
        )

    prompt = (
        "Execute IAI NPI Guide 800.01.02 (Version 5.04) Tailoring in **Planning Mode** for the project profile below.\n"
        f"{lifecycle_baselines}\n\n"
        f"OFFICIAL GATE NAMES FOR '{selected_model}' (use EXACTLY these names — never reinterpret abbreviations):\n"
        f"{gate_glossary}\n\n"
        "PRE-COMPUTED DETERMINISTIC TRIGGERS (cite verbatim; do not recompute):\n"
        f"{json.dumps(computed_triggers, indent=2, ensure_ascii=False)}\n"
        "DETERMINISTIC LIFECYCLE BASELINE RECOMMENDATION:\n"
        f"- Suggested model: {lifecycle_hint['suggested_model']}\n"
        f"- Reason: {lifecycle_hint['reason']}\n"
        "TABLE 10 (p. 75) PROJECT-LEVEL DELIVERABLE LISTS:\n"
        f"{json.dumps(TABLE10_DELIVERABLES, indent=2, ensure_ascii=False)}\n\n"
        "GENERAL PRINCIPLES (apply dynamically based on the project's actual characteristics):\n"
        "1. Output ONLY a single valid raw JSON object in English. Do NOT output markdown prose, duplicate JSON blocks, or Hebrew text.\n"
        "2. Do NOT select `Feasibility` solely because budget is below $5M. If the project builds a one-off physical prototype/pod for tunnel or flight demonstration with budget >= $0.5M (and no serial production), select `Demonstrator` (`PA`, `ERR`, `PDRR`, `DDRR`, `DR`, `PCR`). "
        "Use ONLY official NPI 5.04 gate codes and canonical Gate_Name values from the glossary above (never emit SRR/CDRR). 'Merged' MUST name its target gate in Merged_Into_Or_Notes; "
        "'Waived' requires an explicit profile-based justification and is forbidden for mandatory stages (Initiation/Evaluation).\n"
        "3. Populate 'deliverables_plan' ONLY for gates marked 'Required' (or the target gate of a 'Merged' pair). Generate NO deliverables for 'Waived' gates.\n"
        "4. Apply NPI 5.04 Table 10 (p. 75) & §2.1.6.1 (p. 23) thresholds accurately: SW/Electronics/Mechanical >= 1,800 work-hours (or SW budget >$100K / $50K-$100K tiers), "
        "plus ILS_In_Contract and Aviation_Licensing_Required. Note: SDD/STD (SW) and HDP (Electronics) are non-mandatory at project level per Table 10.\n"
        "5. In 'deliverables_plan', 'Discipline' MUST be a SINGLE string code from ['SE', 'PM', 'PMO', 'QA', 'ENG', 'CM'] — never combine codes with '|' or commas.\n"
        "6. Progress Release_Level logically across active gates ('P' Preliminary -> 'U' Updated -> 'F' Final; 'V' for versioned software releases).\n"
        "7. MINIMUM COVERAGE, DISTRIBUTION & PHASE PLACEMENT (binding):\n"
        "   - NEVER dump all deliverables into ERR alone. EVERY gate marked 'Required' in applicable_gates MUST have at least 1-2 relevant deliverables assigned to it, covering mandatory (F) disciplines active at that gate.\n"
        "   - Phase-appropriate placement:\n"
        "     * Early gates (PA / ERR): PMP, preliminary Compatibility/Incompatibility Report (Demonstrator), initial Requirements/TDP Baseline.\n"
        "     * Design gates (PDRR / DDRR): System/Box/Card Specs, Electrical ICD, ATP (plan/procedure drafted before testing), 7-Day Mandatory Deliverables Quality Review Table (QA).\n"
        "     * Test/Execution gates (DR = Demonstration Readiness Review / PORR / FPRR / TRR): flight-test safety approval, ATR (Acceptance Test Report — NEVER in ERR), test readiness checklists.\n"
        "     * Closure gates (PCR = Project Closure Review / COD / CSR): final results report, lessons learned, final Compatibility/Incompatibility Report.\n"
        f"{demo_rule}"
        "   - For every ACTIVE Table 10 trigger (e.g., electronics_ge_1800_hrs=true), explicitly include its project-level mandatory deliverables from TABLE 10 above (e.g., Unit/Box/Card Specs, Electrical ICD, ATP, ATR, and HDP as Non-Mandatory) at their appropriate lifecycle gate. Integrate v5.04 knowledge retention & IP protection checks at Proposal, Evaluation, and Detailed Design.\n"
        "8. BTP/MRO/Feasibility/Demonstrator baselines are reference anchors (NOT rigid templates): start from the lifecycle's Ch. 5-8 baseline, then adapt to Scope_Description and Risk_Level (e.g., delta-design ECO/ECP, new SW load, high risk, sole-source supplier). Never default a pure BTP project to Full-Development gates (no standalone FMRR/TRR). Justify every deviation in Rationale and tailoring_summary.\n"
        "9. Also fill 'extracted_scope_facts' with any Budget_USD, SW/Electronics/Mechanical work hours, ILS_In_Contract, and Aviation_Licensing_Required explicitly stated in Scope_Description (with exact quote evidence; use null if not stated).\n"
        "10. Follow this exact JSON structure:\n"
        f"{json.dumps(schema_example, indent=2)}\n\n"
        "Project Profile Input:\n"
        f"{json.dumps(project_profile, indent=2, ensure_ascii=False)}"
    )

    from azure.ai.projects import AIProjectClient

    endpoint = _get_endpoint()
    cred = _get_credential()

    for attempt in range(1, max_retries + 1):
        try:
            with AIProjectClient(endpoint=endpoint, credential=cred) as project_client:
                openai_client = project_client.get_openai_client()
                response = openai_client.responses.create(
                    input=prompt,
                    extra_body={
                        "agent_reference": {
                            "name": TAILORING_AGENT_NAME,
                            "type": "agent_reference",
                        }
                    },
                )
                plan = _extract_json_block(response.output_text)
                _normalize_gate_names(plan)
                plan.setdefault("gater_tier", computed_triggers["gater_tier"])
                plan.setdefault("conditional_triggers", {
                    "sw_over_1800_hrs": computed_triggers["sw_ge_1800_hrs"],
                    "electronics_over_1800_hrs": computed_triggers["electronics_ge_1800_hrs"],
                    "mechanical_over_1800_hrs": computed_triggers["mechanical_ge_1800_hrs"],
                    "hardware_manufacturing": computed_triggers["hardware_manufacturing"],
                    "aviation_certification": computed_triggers["aviation_certification"],
                    "ils_required": computed_triggers["ils_required"],
                    "standard_npi_mandatory": computed_triggers["standard_npi_mandatory"],
                })
                plan.setdefault("waivers_requested", [])
                extracted = plan.get("extracted_scope_facts")
                if isinstance(extracted, dict):
                    plan["consistency_warnings"] = reconcile_scope_vs_form(project_profile, extracted)
                else:
                    plan["consistency_warnings"] = []
                if rationale:
                    plan["lifecycle_model"] = project_profile["Lifecycle_Model"]
                    plan["lifecycle_rationale"] = rationale
                plan["lifecycle_hint"] = lifecycle_hint
                plan["quality_warnings"] = _validate_tailoring_plan(plan, project_profile, lifecycle_hint)
                return plan
        except Exception as e:
            err_str = str(e)
            if ("429" in err_str or "rate limit" in err_str.lower()) and attempt < max_retries:
                wait_sec = RATE_LIMIT_BACKOFF_SECONDS[min(attempt - 1, len(RATE_LIMIT_BACKOFF_SECONDS) - 1)]
                print(f"   [Rate Limit 429] Waiting {wait_sec}s before retry ({attempt}/{max_retries})...")
                time.sleep(wait_sec)
                continue
            raise RuntimeError(f"Tailoring agent failed: {err_str}") from e


def _format_cell_value(val):
    """Format list/tuple cells cleanly for human-readable Excel output."""
    if isinstance(val, (list, tuple)):
        return "\n".join(f"- {str(item).strip()}" for item in val if str(item).strip())
    return val


def export_tailoring_plan_to_excel(project_profile: dict, plan_json: dict, output_dir: str = "tailoring_plans") -> Path:
    """Exports the generated NPI Tailoring plan into a formatted Excel workbook compatible with excel_adapter.py."""
    out_path = Path(output_dir)
    out_path.mkdir(exist_ok=True)

    raw_project_id = str(project_profile.get("Project_ID", "PRJ-NEW")).strip() or "PRJ-NEW"
    safe_project_id = re.sub(r"[^A-Za-z0-9._-]+", "_", raw_project_id).strip("._-") or "PRJ-NEW"
    file_path = out_path / f"{safe_project_id}_NPI_Tailoring_Plan.xlsx"

    # Sheet 1: Project_Metadata
    meta_row = dict(project_profile)
    meta_row["Tailoring_Summary"] = plan_json.get("tailoring_summary", "")
    if plan_json.get("quality_warnings"):
        meta_row["Quality_Warnings"] = _format_cell_value(plan_json["quality_warnings"])
    df_meta = pd.DataFrame([meta_row])

    # Sheet 2: Applicable_Gates_Plan (with canonical Gate_Name from npi_constants)
    gates_rows = []
    for g in plan_json.get("applicable_gates", []):
        row = dict(g)
        code = str(row.get("Gate", "")).strip().upper()
        if code in GATE_LABELS:
            row["Gate"] = code
            row["Gate_Name"] = GATE_LABELS[code]
        if isinstance(row.get("Mandatory_Disciplines"), list):
            row["Mandatory_Disciplines"] = ", ".join(str(x) for x in row["Mandatory_Disciplines"])
        if isinstance(row.get("AR_Disciplines"), list):
            row["AR_Disciplines"] = ", ".join(str(x) for x in row["AR_Disciplines"])
        gates_rows.append(row)
    df_gates = pd.DataFrame(gates_rows)

    # Sheet 3: Tailoring_Checklist_PM_Gater (format list columns cleanly)
    deliv_rows = [
        {k: _format_cell_value(v) for k, v in d.items()} if isinstance(d, dict) else d
        for d in plan_json.get("deliverables_plan", [])
    ]
    df_deliverables = pd.DataFrame(deliv_rows)

    with pd.ExcelWriter(file_path, engine="openpyxl") as writer:
        df_meta.to_excel(writer, sheet_name="Project_Metadata", index=False)
        df_gates.to_excel(writer, sheet_name="Applicable_Gates_Plan", index=False)
        df_deliverables.to_excel(writer, sheet_name="Tailoring_Checklist_PM_Gater", index=False)

        wb = writer.book
        header_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
        header_font = Font(color="FFFFFF", bold=True, size=10)
        zebra_fill = PatternFill(start_color="F2F5F9", end_color="F2F5F9", fill_type="solid")
        thin_border = Border(
            left=Side(style="thin", color="D9D9D9"),
            right=Side(style="thin", color="D9D9D9"),
            top=Side(style="thin", color="D9D9D9"),
            bottom=Side(style="thin", color="D9D9D9"),
        )

        for ws in wb.worksheets:
            ws.freeze_panes = "A2"
            ws.auto_filter.ref = ws.dimensions
            for cell in ws[1]:
                cell.fill = header_fill
                cell.font = header_font
                cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                cell.border = thin_border
            ws.row_dimensions[1].height = 24

            for row_idx in range(2, ws.max_row + 1):
                for col_idx in range(1, ws.max_column + 1):
                    c = ws.cell(row=row_idx, column=col_idx)
                    c.border = thin_border
                    c.alignment = Alignment(vertical="center", wrap_text=True)
                    if row_idx % 2 == 0:
                        c.fill = zebra_fill

            for col in ws.columns:
                col_letter = col[0].column_letter
                max_len = max((len(str(cell.value or "")) for cell in col), default=12)
                ws.column_dimensions[col_letter].width = min(max(max_len + 4, 14), 50)

    return file_path


def run_tailoring_wizard():
    print("\n================ IAI NPI 5.04 TAILORING GENERATOR ================")
    project_id = input("Project ID [default: PRJ-2026-NEW-01]: ").strip() or "PRJ-2026-NEW-01"
    lifecycle_model = input(
        "Lifecycle / Project Type (e.g., Full Development, SW Upgrade, COTS Integration, Build-to-Print) [default: Full Development]: "
    ).strip() or "Full Development"
    scope_notes = input(
        "Brief Project Scope & Context (free text, or press Enter to skip): "
    ).strip()

    budget_raw = input("Estimated Budget USD [default: 1200000]: ").strip() or "1200000"
    sw_hours_raw = input("Estimated Software Work Hours [default: 2400]: ").strip() or "2400"
    el_hours_raw = input("Estimated Electronics Work Hours [default: 0]: ").strip() or "0"
    mech_hours_raw = input("Estimated Mechanical Work Hours [default: 0]: ").strip() or "0"
    has_hw = input("Includes Custom Hardware / Manufacturing? (Yes/No) [default: Yes]: ").strip() or "Yes"
    ils_req = input("ILS Included in Contract? (Yes/No) [default: No]: ").strip() or "No"
    certif_req = input("Aviation Licensing / Certification Required? (Yes/No) [default: No]: ").strip() or "No"
    risk_level = input("Overall Project Risk Level (Low / Medium / High) [default: Medium]: ").strip() or "Medium"

    profile = {
        "Project_ID": project_id,
        "Lifecycle_Model": lifecycle_model,
        "Scope_Description": scope_notes or "Standard engineering project per lifecycle model.",
        "Budget_USD": float(budget_raw),
        "SW_Work_Hours": float(sw_hours_raw),
        "Electronics_Work_Hours": float(el_hours_raw),
        "Mechanical_Work_Hours": float(mech_hours_raw),
        "Includes_Hardware_Manufacturing": has_hw,
        "ILS_In_Contract": ils_req,
        "Aviation_Licensing_Required": certif_req,
        "Risk_Level": risk_level,
    }

    print(f"\n[1/2] Consulting Foundry '{TAILORING_AGENT_NAME}' agent per NPI 5.04...")
    plan_json = invoke_tailoring_agent(profile)

    print("[2/2] Exporting Tailoring Plan to Excel...")
    excel_file = export_tailoring_plan_to_excel(profile, plan_json)

    print("\n================ TAILORING PLAN GENERATED =================")
    print(f"Project: {project_id}")
    print(f"Summary: {plan_json.get('tailoring_summary', 'N/A')}")
    for g in plan_json.get("applicable_gates", []):
        print(f"   - {g.get('Gate')}: {g.get('Status')} ({g.get('Rationale', '')[:80]}...)")
    print(f"Total Deliverables Planned: {len(plan_json.get('deliverables_plan', []))}")
    print(f"Saved Excel File: {excel_file.resolve()}")
    print("===========================================================\n")


if __name__ == "__main__":
    run_tailoring_wizard()