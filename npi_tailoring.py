import json
import os
import re
import time
from pathlib import Path
import pandas as pd
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from dotenv import load_dotenv
from npi_constants import (
    TABLE10_DELIVERABLES,
    build_lifecycle_baselines_summary,
    evaluate_table10_triggers,
)
from npi_decision import extract_json_object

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
        _credential = AzureCliCredential()
    return _credential


def _extract_json_block(text: str) -> dict:
    """Safely extracts the FIRST valid JSON object from model output, ignoring duplicates."""
    return extract_json_object(text)


def invoke_tailoring_agent(project_profile: dict, max_retries: int = 5) -> dict:
    """Calls the Foundry Tailoring agent using general NPI 5.04 tailoring principles across all 5 official lifecycles."""
    computed_triggers = evaluate_table10_triggers(project_profile)
    lifecycle_baselines = build_lifecycle_baselines_summary()

    schema_example = {
        "project_id": project_profile.get("Project_ID", "PRJ-NEW-01"),
        "lifecycle_model": project_profile.get("Lifecycle_Model", "Standard Development & Production"),
        "gater_tier": computed_triggers["gater_tier"],
        "tailoring_summary": "Executive rationale citing IAI NPI 5.04 Ch. 2, 4-8, §10/11, Table 3, Table 10 & Appendix B",
        "applicable_gates": [
            {
                "Gate": "Standard: PDC|ERR|PDRR|DDRR|EMRR|FMRR|TRR|DCR|PRR|SPR|ST|COD|CSR | Feasibility: ERR|FSRR|FSS | MRO: PA|ERR|PORR|FPRR|SPRR | BTP: PA|ERR|PORR|FPRR|SPR|ST|COD|CSR | Demonstrator: PA|ERR|PDRR|DDRR|DR|PCR",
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

    prompt = (
        "Execute IAI NPI Guide 800.01.02 (Version 5.04) Tailoring in **Planning Mode** for the project profile below.\n"
        f"{lifecycle_baselines}\n\n"
        "PRE-COMPUTED DETERMINISTIC TRIGGERS (cite verbatim; do not recompute):\n"
        f"{json.dumps(computed_triggers, indent=2, ensure_ascii=False)}\n"
        "TABLE 10 (p. 75) PROJECT-LEVEL DELIVERABLE LISTS:\n"
        f"{json.dumps(TABLE10_DELIVERABLES, indent=2, ensure_ascii=False)}\n\n"
        "GENERAL PRINCIPLES (apply dynamically based on the project's actual characteristics):\n"
        "1. Output ONLY a single valid raw JSON object in English. Do NOT output markdown prose, duplicate JSON blocks, or Hebrew text.\n"
        "2. Select the matching NPI 5.04 lifecycle baseline above and evaluate its gates individually ('Required', 'Merged', or 'Waived'). "
        "Use ONLY official NPI 5.04 gate codes for the chosen lifecycle (never emit SRR/CDRR). 'Merged' MUST name its target gate in Merged_Into_Or_Notes; "
        "'Waived' requires an explicit profile-based justification and is forbidden for mandatory stages (Initiation/Evaluation).\n"
        "3. Populate 'deliverables_plan' ONLY for gates marked 'Required' (or the target gate of a 'Merged' pair). Generate NO deliverables for 'Waived' gates.\n"
        "4. Apply NPI 5.04 Table 10 (p. 75) & §2.1.6.1 (p. 23) thresholds accurately: SW/Electronics/Mechanical >= 1,800 work-hours (or SW budget >$100K / $50K-$100K tiers), "
        "plus ILS_In_Contract and Aviation_Licensing_Required. Note: SDD/STD (SW) and HDP (Electronics) are non-mandatory at project level per Table 10.\n"
        "5. In 'deliverables_plan', 'Discipline' MUST be a SINGLE string code from ['SE', 'PM', 'PMO', 'QA', 'ENG', 'CM'] — never combine codes with '|' or commas.\n"
        "6. Progress Release_Level logically across active gates ('P' Preliminary -> 'U' Updated -> 'F' Final; 'V' for versioned software releases).\n"
        "7. For every 'Required' gate, include the core Mandatory_IAI deliverables for ALL Mandatory_Disciplines listed for that gate (e.g., PMP, SEMP/SRS, schedule & budget baseline, CMP, QAP + 7-day Deliverables Quality Review Table, and triggered Table 10 artifacts). Integrate v5.04 knowledge retention & IP protection (שימור ידע וקניין רוחני) checks at Proposal, Evaluation, and Detailed Design.\n"
        "8. BTP/MRO/Feasibility/Demonstrator baselines are reference anchors (NOT rigid templates): start from the lifecycle's Ch. 5-8 baseline, then adapt to Scope_Description and Risk_Level (e.g., delta-design ECO/ECP, new SW load, high risk, sole-source supplier). Never default a pure BTP project to Full-Development gates (no standalone FMRR/TRR). Justify every deviation in Rationale and tailoring_summary.\n"
        "9. Follow this exact JSON structure (include conditional_triggers and waivers_requested):\n"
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
                return plan
        except Exception as e:
            err_str = str(e)
            if ("429" in err_str or "rate limit" in err_str.lower()) and attempt < max_retries:
                wait_sec = RATE_LIMIT_BACKOFF_SECONDS[min(attempt - 1, len(RATE_LIMIT_BACKOFF_SECONDS) - 1)]
                print(f"   [Rate Limit 429] Waiting {wait_sec}s before retry ({attempt}/{max_retries})...")
                time.sleep(wait_sec)
                continue
            raise RuntimeError(f"Tailoring agent failed: {err_str}") from e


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
    df_meta = pd.DataFrame([meta_row])

    # Sheet 2: Applicable_Gates_Plan
    gates_rows = []
    for g in plan_json.get("applicable_gates", []):
        row = dict(g)
        if isinstance(row.get("Mandatory_Disciplines"), list):
            row["Mandatory_Disciplines"] = ", ".join(row["Mandatory_Disciplines"])
        if isinstance(row.get("AR_Disciplines"), list):
            row["AR_Disciplines"] = ", ".join(row["AR_Disciplines"])
        gates_rows.append(row)
    df_gates = pd.DataFrame(gates_rows)

    # Sheet 3: Tailoring_Checklist_PM_Gater (Deliverables plan across active gates)
    df_deliverables = pd.DataFrame(plan_json.get("deliverables_plan", []))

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