import json
import os
import time
from pathlib import Path
import pandas as pd
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from dotenv import load_dotenv
from azure.identity import AzureCliCredential
from azure.ai.projects import AIProjectClient

load_dotenv()

PROJECT_ENDPOINT = os.environ["AZURE_AI_PROJECT_ENDPOINT"]
TAILORING_AGENT_NAME = "TAILORING"  # Ensure exact match with your Foundry portal agent name

credential = AzureCliCredential()


def _extract_json_block(text: str) -> dict:
    """Safely extracts the FIRST valid JSON object from model output, ignoring duplicates."""
    start = text.find("{")
    if start == -1:
        raise ValueError("No JSON object found in Tailoring agent response.")
    decoder = json.JSONDecoder()
    obj, _ = decoder.raw_decode(text, start)
    return obj


def invoke_tailoring_agent(project_profile: dict, max_retries: int = 3) -> dict:
    """Calls the Foundry Tailoring agent using general NPI 5.04 tailoring principles (no hardcoded templates)."""
    schema_example = {
        "project_id": project_profile.get("Project_ID", "PRJ-NEW-01"),
        "lifecycle_model": project_profile.get("Lifecycle_Model", "Custom"),
        "tailoring_summary": "Executive rationale citing IAI NPI 5.04 Chapter 4 & Appendix B",
        "applicable_gates": [
            {
                "Gate": "PDC | ERR | PDRR | DDRR | EMRR | FMRR | TRR | DCR | PRR | SPR  (Table 2 names; BTP projects may instead use Guide Ch.8 gates PA | ERR | PORR | FPRR | SPR | ST | CSR -- never SRR/CDRR)",
                "Status": "Required | Merged | Waived",
                "Merged_Into_Or_Notes": "e.g., Standalone gate OR Merged with PDRR",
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
                "Mandatory_Type": "Mandatory_IAI | Mandatory_Conditional | Tailored",
                "Release_Level": "P | U | F",
                "Artifact_Status": "Planned",
                "CM_Released": "No",
                "Peer_Review_Done": "No",
                "Open_Review_Comments": 0,
                "Guide_Reference": "NPI 5.04 Sec. 10.2 / Table 10",
            }
        ],
    }

    prompt = (
        "Execute IAI NPI Guide 800.01.02 (Version 5.04) Tailoring in **Planning Mode** for the project profile below.\n"
        "GENERAL PRINCIPLES (Apply dynamically based on the project's actual characteristics and your NPI 5.04 knowledge base):\n"
        "1. Output ONLY a single valid raw JSON object in English. Do NOT output markdown prose, duplicate JSON blocks, or Hebrew text.\n"
        "2. Evaluate ALL IAI NPI 5.04 Table 2 gates (PDC, ERR, PDRR, DDRR, EMRR, FMRR, TRR, DCR, PRR, SPR) individually and decide whether each gate should be 'Required', 'Merged', or 'Waived' based on the project's lifecycle, scope, hardware/manufacturing involvement, software workload, and risk level per NPI 5.04 Chapter 4. Use ONLY these gate names (never SRR/CDRR). 'Merged' must name its target gate in Merged_Into_Or_Notes; 'Waived' requires an explicit justification and is forbidden for mandatory stages (Initiation/Evaluation).\n"
        "3. Populate 'deliverables_plan' ONLY for gates whose status is 'Required' (or the target gate of a 'Merged' pair). Do NOT generate deliverables for 'Waived' gates.\n"
        "4. Apply NPI 5.04 deterministic rules accurately (e.g., Table 10 threshold: standalone software engineering artifacts like SDP, SDD, STD, STR are mandatory ONLY when SW_Work_Hours > 1800, unless explicitly justified by high software risk).\n"
        "5. In 'deliverables_plan', the 'Discipline' field MUST be a SINGLE string code from ['SE', 'PM', 'PMO', 'QA', 'ENG', 'CM'] — never combine codes with '|' or commas.\n"
        "6. Progress Release_Level logically across the project's active gates ('P' Preliminary -> 'U' Updated -> 'F' Final).\n"
        "7.For every gate marked 'Required', include the core Mandatory_IAI deliverables for ALL Mandatory_Disciplines listed for that gate (e.g., PMP for PM, SRS/SEMP for SE, Schedule/Budget Baseline for PMO, and Deliverables Quality Review Table / QAP for QA), so the generated plan will pass a full gate readiness audit.\n"
        "9. BTP REFERENCE BASELINE (anchor, not a hard rule): if Lifecycle is Build-to-Print, START from the Ch.8 baseline in your instructions (PA/ERR Required; PORR+FPRR as core production gates; development gates waived; no standalone TRR; CM/QA/PMO center of gravity), then ADAPT it using Scope_Description and Risk_Level (delta design / high risk reintroduces proportional design controls). Justify every deviation from the baseline by its profile characteristic. Never default a pure BTP project to the full-development template (no standalone FMRR/TRR).\n"
        "8. Follow this exact JSON structure:\n"
        f"{json.dumps(schema_example, indent=2)}\n\n"
        "Project Profile Input:\n"
        f"{json.dumps(project_profile, indent=2, ensure_ascii=False)}"
    )

    for attempt in range(1, max_retries + 1):
        try:
            with AIProjectClient(endpoint=PROJECT_ENDPOINT, credential=credential) as project_client:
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
                return _extract_json_block(response.output_text)
        except Exception as e:
            err_str = str(e)
            if "429" in err_str and attempt < max_retries:
                wait_sec = 15 * attempt
                print(f"   [Rate Limit 429] Waiting {wait_sec}s before retry ({attempt}/{max_retries})...")
                time.sleep(wait_sec)
                continue
            raise RuntimeError(f"Tailoring agent failed: {err_str}") from e


def export_tailoring_plan_to_excel(project_profile: dict, plan_json: dict, output_dir: str = "tailoring_plans") -> Path:
    """Exports the generated NPI Tailoring plan into a formatted Excel workbook compatible with excel_adapter.py."""
    out_path = Path(output_dir)
    out_path.mkdir(exist_ok=True)

    project_id = project_profile.get("Project_ID", "PRJ-NEW")
    file_path = out_path / f"{project_id}_NPI_Tailoring_Plan.xlsx"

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
    has_hw = input("Includes Custom Hardware / Manufacturing? (Yes/No) [default: Yes]: ").strip() or "Yes"
    risk_level = input("Overall Project Risk Level (Low / Medium / High) [default: Medium]: ").strip() or "Medium"

    profile = {
        "Project_ID": project_id,
        "Lifecycle_Model": lifecycle_model,
        "Scope_Description": scope_notes or "Standard engineering project per lifecycle model.",
        "Budget_USD": float(budget_raw),
        "SW_Work_Hours": float(sw_hours_raw),
        "Includes_Hardware_Manufacturing": has_hw,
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