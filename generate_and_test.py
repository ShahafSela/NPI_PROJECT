from pathlib import Path
import pandas as pd
from npi_orchestrator import print_concise_report, run_gate_audit


def create_synthetic_excel_cases(output_dir: str = "test_data"):
    out = Path(output_dir)
    out.mkdir(exist_ok=True)

    # --- CASE 1: DARK GREEN (All mandatory & >1800hr SW deliverables compliant) ---
    with pd.ExcelWriter(out / "1_DDRR_Green_Case.xlsx") as writer:
        pd.DataFrame([{
            "Project_ID": "PRJ-NPI-GREEN-01",
            "Lifecycle_Model": "Standard Development & Production",
            "SW_Work_Hours": 2200,
            "Budget_USD": 1500000,
        }]).to_excel(writer, sheet_name="Project_Metadata", index=False)

        pd.DataFrame([
            {"Discipline": "SE", "Artifact_ID": "SRS-01", "Artifact_Name": "System Requirements Spec", "Classification": "Mandatory_IAI", "Required_Level": "F", "Status": "Approved", "CM_Released": "Yes", "Peer_Review_Done": "Yes", "Open_Review_Comments": 0},
            {"Discipline": "PM", "Artifact_ID": "PMP-01", "Artifact_Name": "Project Management Plan", "Classification": "Mandatory_IAI", "Required_Level": "U", "Status": "Approved", "CM_Released": "Yes", "Peer_Review_Done": "Yes", "Open_Review_Comments": 0},
            {"Discipline": "CM", "Artifact_ID": "CMP-01", "Artifact_Name": "Configuration Management Plan", "Classification": "Mandatory_IAI", "Required_Level": "U", "Status": "Approved", "CM_Released": "Yes", "Peer_Review_Done": "Yes", "Open_Review_Comments": 0},
            {"Discipline": "ENG", "Artifact_ID": "SDP-01", "Artifact_Name": "Software Development Plan", "Classification": "Mandatory_Conditional", "Required_Level": "U", "Status": "Approved", "CM_Released": "Yes", "Peer_Review_Done": "Yes", "Open_Review_Comments": 0},
            {"Discipline": "ENG", "Artifact_ID": "SDD-01", "Artifact_Name": "Software Design Description", "Classification": "Mandatory_Conditional", "Required_Level": "F", "Status": "Approved", "CM_Released": "Yes", "Peer_Review_Done": "Yes", "Open_Review_Comments": 0},
            {"Discipline": "ENG", "Artifact_ID": "STD-01", "Artifact_Name": "Software Test Description", "Classification": "Mandatory_Conditional", "Required_Level": "U", "Status": "Approved", "CM_Released": "Yes", "Peer_Review_Done": "Yes", "Open_Review_Comments": 0},
            {"Discipline": "PMO", "Artifact_ID": "GANTT-01", "Artifact_Name": "Master Schedule & Budget Baseline", "Classification": "Mandatory_IAI", "Required_Level": "U", "Status": "Approved", "CM_Released": "Yes", "Peer_Review_Done": "Yes", "Open_Review_Comments": 0},
            {"Discipline": "QA", "Artifact_ID": "QAP-01", "Artifact_Name": "Quality Assurance Plan & Quality Table", "Classification": "Mandatory_IAI", "Required_Level": "U", "Status": "Approved", "CM_Released": "Yes", "Peer_Review_Done": "Yes", "Open_Review_Comments": 0},
        ]).to_excel(writer, sheet_name="Deliverables_Status", index=False)

        pd.DataFrame([
            {"Req_ID": "LIMIT-W", "Subsystem": "SYSTEM CONSTRAINT", "Allocated_Weight_Kg": 45.0, "Status": "Baseline"},
            {"Req_ID": "REQ-01", "Subsystem": "Avionics", "Allocated_Weight_Kg": 20.0, "Status": "Approved"},
            {"Req_ID": "REQ-02", "Subsystem": "Payload", "Allocated_Weight_Kg": 23.5, "Status": "Approved"},
        ]).to_excel(writer, sheet_name="System_Requirements_SE", index=False)

        pd.DataFrame([{
            "Schedule_Variance_Days": 0,
            "Budget_Overrun_Pct": 0.0,
            "Quality_Table_Submitted_Days_Before_Gate": 8,
            "Open_Overdue_QM7_Actions": 0,
        }]).to_excel(writer, sheet_name="Schedule_Budget_PMO", index=False)

        pd.DataFrame([{
            "PPQA_Audit_Done": "Yes",
            "Open_Major_Critical_NCRs": 0,
            "Unapproved_Waivers": 0,
        }]).to_excel(writer, sheet_name="Quality_Audits_QA", index=False)

    # --- CASE 2: ORANGE (All Mandatory passed; Non-Mandatory delayed + Late Quality Table) ---
    with pd.ExcelWriter(out / "2_DDRR_Amber_Case.xlsx") as writer:
        pd.DataFrame([{
            "Project_ID": "PRJ-NPI-AMBER-02",
            "Lifecycle_Model": "Standard Development & Production",
            "SW_Work_Hours": 1200,  # Below 1,800 hr threshold
            "Budget_USD": 800000,
        }]).to_excel(writer, sheet_name="Project_Metadata", index=False)

        pd.DataFrame([
            {"Discipline": "SE", "Artifact_ID": "SRS-01", "Artifact_Name": "System Requirements Spec", "Classification": "Mandatory_IAI", "Required_Level": "F", "Status": "Approved", "CM_Released": "Yes", "Peer_Review_Done": "Yes", "Open_Review_Comments": 0},
            {"Discipline": "SE", "Artifact_ID": "TRADE-02", "Artifact_Name": "Optional Trade Study", "Classification": "Non-Mandatory", "Required_Level": "P", "Status": "In_Progress", "CM_Released": "No", "Peer_Review_Done": "No", "Open_Review_Comments": 0},
            {"Discipline": "PM", "Artifact_ID": "PMP-01", "Artifact_Name": "Project Management Plan", "Classification": "Mandatory_IAI", "Required_Level": "U", "Status": "Approved", "CM_Released": "Yes", "Peer_Review_Done": "Yes", "Open_Review_Comments": 0},
            {"Discipline": "CM", "Artifact_ID": "CMP-01", "Artifact_Name": "Configuration Management Plan", "Classification": "Mandatory_IAI", "Required_Level": "U", "Status": "Approved", "CM_Released": "Yes", "Peer_Review_Done": "Yes", "Open_Review_Comments": 0},
            {"Discipline": "ENG", "Artifact_ID": "DDD-01", "Artifact_Name": "Detailed Design Package", "Classification": "Mandatory_IAI", "Required_Level": "F", "Status": "Approved", "CM_Released": "Yes", "Peer_Review_Done": "Yes", "Open_Review_Comments": 0},
            {"Discipline": "PMO", "Artifact_ID": "GANTT-01", "Artifact_Name": "Master Schedule & Budget Baseline", "Classification": "Mandatory_IAI", "Required_Level": "U", "Status": "Approved", "CM_Released": "Yes", "Peer_Review_Done": "Yes", "Open_Review_Comments": 0},
            {"Discipline": "QA", "Artifact_ID": "QAP-01", "Artifact_Name": "Quality Assurance Plan", "Classification": "Mandatory_IAI", "Required_Level": "U", "Status": "Approved", "CM_Released": "Yes", "Peer_Review_Done": "Yes", "Open_Review_Comments": 0},
        ]).to_excel(writer, sheet_name="Deliverables_Status", index=False)

        pd.DataFrame([
            {"Req_ID": "LIMIT-W", "Subsystem": "SYSTEM CONSTRAINT", "Allocated_Weight_Kg": 50.0, "Status": "Baseline"},
            {"Req_ID": "REQ-01", "Subsystem": "Core", "Allocated_Weight_Kg": 48.0, "Status": "Approved"},
        ]).to_excel(writer, sheet_name="System_Requirements_SE", index=False)

        pd.DataFrame([{
            "Schedule_Variance_Days": 0,
            "Budget_Overrun_Pct": 1.5,
            "Quality_Table_Submitted_Days_Before_Gate": 3,  # Minor finding: submitted 3 days before gate (< 7 days)
            "Open_Overdue_QM7_Actions": 0,
        }]).to_excel(writer, sheet_name="Schedule_Budget_PMO", index=False)

        pd.DataFrame([{
            "PPQA_Audit_Done": "Yes",
            "Open_Major_Critical_NCRs": 0,
            "Unapproved_Waivers": 0,
        }]).to_excel(writer, sheet_name="Quality_Audits_QA", index=False)

    # --- CASE 3: RED (Weight exceeded + TBD open + Approved artifact with CM_Released=No) ---
    with pd.ExcelWriter(out / "3_DDRR_Red_Case.xlsx") as writer:
        pd.DataFrame([{
            "Project_ID": "PRJ-NPI-RED-03",
            "Lifecycle_Model": "Standard Development & Production",
            "SW_Work_Hours": 2500,
            "Budget_USD": 2000000,
        }]).to_excel(writer, sheet_name="Project_Metadata", index=False)

        pd.DataFrame([
            {"Discipline": "SE", "Artifact_ID": "SRS-01", "Classification": "Mandatory_IAI", "Required_Level": "F", "Status": "Approved", "CM_Released": "Yes", "Peer_Review_Done": "Yes", "Open_Review_Comments": 0},
            {"Discipline": "CM", "Artifact_ID": "CMP-01", "Classification": "Mandatory_IAI", "Required_Level": "U", "Status": "Approved", "CM_Released": "No", "Peer_Review_Done": "Yes", "Open_Review_Comments": 3},
            {"Discipline": "ENG", "Artifact_ID": "SDD-01", "Classification": "Mandatory_Conditional", "Required_Level": "F", "Status": "Missing", "CM_Released": "No", "Peer_Review_Done": "No", "Open_Review_Comments": 0},
        ]).to_excel(writer, sheet_name="Deliverables_Status", index=False)

        pd.DataFrame([
            {"Req_ID": "LIMIT-W", "Subsystem": "SYSTEM CONSTRAINT", "Allocated_Weight_Kg": 45.0, "Status": "Baseline"},
            {"Req_ID": "REQ-01", "Subsystem": "Avionics", "Allocated_Weight_Kg": 28.0, "Status": "Approved"},
            {"Req_ID": "REQ-02", "Subsystem": "Payload", "Allocated_Weight_Kg": 27.0, "Status": "TBD"},
        ]).to_excel(writer, sheet_name="System_Requirements_SE", index=False)

        pd.DataFrame([{
            "Schedule_Variance_Days": 12,
            "Budget_Overrun_Pct": 8.0,
            "Quality_Table_Submitted_Days_Before_Gate": 2,
            "Open_Overdue_QM7_Actions": 1,
        }]).to_excel(writer, sheet_name="Schedule_Budget_PMO", index=False)

        pd.DataFrame([{
            "PPQA_Audit_Done": "Yes",
            "Open_Major_Critical_NCRs": 1,
            "Unapproved_Waivers": 0,
        }]).to_excel(writer, sheet_name="Quality_Audits_QA", index=False)

    print(f"Created 3 synthetic Excel test cases in '{output_dir}/'.")


if __name__ == "__main__":
    create_synthetic_excel_cases()
    for test_file in [
        "test_data/1_DDRR_Green_Case.xlsx",
        "test_data/2_DDRR_Amber_Case.xlsx",
        "test_data/3_DDRR_Red_Case.xlsx",
    ]:
        result = run_gate_audit(test_file, gate_name="DDRR")
        print(f"\n================ RESULT FOR {test_file} ================\n")
        print_concise_report(result)