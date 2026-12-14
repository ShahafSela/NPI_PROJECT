import pandas as pd

OUTPUT_FILE = "Multi_Gate_Test_Suite.xlsx"

# 1. Project Metadata
df_meta = pd.DataFrame([
    {
        "Project_ID": "PRJ-2026-MULTI-01",
        "Project_Name": "Airborne Multi-Mode Radar Upgrade",
        "Lifecycle_Model": "Full Development",
        "Budget_USD": 2500000,
        "SW_Work_Hours": 2600,
        "Includes_Hardware_Manufacturing": "Yes",
        "Risk_Level": "Medium",
    }
])

# 2. Deliverables across multiple gates (SRR = GREEN, CDRR = ORANGE/RED, TRR = RED, PRR = RED)
deliverables = [
    # --- SRR: ALL APPROVED (Expected: DARK GREEN) ---
    {"Project_ID": "PRJ-2026-MULTI-01", "Gate": "SRR", "Artifact_ID": "SRR-01", "Artifact_Name": "Project Management Plan (PMP)", "Discipline": "PM", "Mandatory_Type": "Mandatory_IAI", "Release_Level": "P", "Artifact_Status": "Approved", "CM_Released": "Yes", "Peer_Review_Done": "Yes", "Open_Review_Comments": 0},
    {"Project_ID": "PRJ-2026-MULTI-01", "Gate": "SRR", "Artifact_ID": "SRR-02", "Artifact_Name": "System Engineering Management Plan (SEMP)", "Discipline": "SE", "Mandatory_Type": "Mandatory_IAI", "Release_Level": "P", "Artifact_Status": "Approved", "CM_Released": "Yes", "Peer_Review_Done": "Yes", "Open_Review_Comments": 0},
    {"Project_ID": "PRJ-2026-MULTI-01", "Gate": "SRR", "Artifact_ID": "SRR-03", "Artifact_Name": "System Requirements Specification (SRS)", "Discipline": "SE", "Mandatory_Type": "Mandatory_IAI", "Release_Level": "P", "Artifact_Status": "Approved", "CM_Released": "Yes", "Peer_Review_Done": "Yes", "Open_Review_Comments": 0},
    {"Project_ID": "PRJ-2026-MULTI-01", "Gate": "SRR", "Artifact_ID": "SRR-04", "Artifact_Name": "Master Schedule & Budget Baseline", "Discipline": "PMO", "Mandatory_Type": "Mandatory_IAI", "Release_Level": "P", "Artifact_Status": "Approved", "CM_Released": "Yes", "Peer_Review_Done": "Yes", "Open_Review_Comments": 0},
    {"Project_ID": "PRJ-2026-MULTI-01", "Gate": "SRR", "Artifact_ID": "SRR-05", "Artifact_Name": "Quality Assurance Plan (QAP)", "Discipline": "QA", "Mandatory_Type": "Mandatory_IAI", "Release_Level": "P", "Artifact_Status": "Approved", "CM_Released": "Yes", "Peer_Review_Done": "Yes", "Open_Review_Comments": 0},
    {"Project_ID": "PRJ-2026-MULTI-01", "Gate": "SRR", "Artifact_ID": "SRR-06", "Artifact_Name": "Deliverables Quality Review Table (7-Day Pre-Gate)", "Discipline": "QA", "Mandatory_Type": "Mandatory_IAI", "Release_Level": "F", "Artifact_Status": "Approved", "CM_Released": "Yes", "Peer_Review_Done": "Yes", "Open_Review_Comments": 0},
    {"Project_ID": "PRJ-2026-MULTI-01", "Gate": "SRR", "Artifact_ID": "SRR-07", "Artifact_Name": "Software Development Plan (SDP)", "Discipline": "ENG", "Mandatory_Type": "Mandatory_Conditional", "Release_Level": "P", "Artifact_Status": "Approved", "CM_Released": "Yes", "Peer_Review_Done": "Yes", "Open_Review_Comments": 0},

    # --- CDRR: MINOR CONDITIONAL GAPS ONLY (Mandatory_IAI all approved, 1 optional/conditional open comment -> Expected: ORANGE or targeted failure) ---
    {"Project_ID": "PRJ-2026-MULTI-01", "Gate": "CDRR", "Artifact_ID": "CDRR-01", "Artifact_Name": "Project Management Plan (PMP)", "Discipline": "PM", "Mandatory_Type": "Mandatory_IAI", "Release_Level": "U", "Artifact_Status": "Approved", "CM_Released": "Yes", "Peer_Review_Done": "Yes", "Open_Review_Comments": 0},
    {"Project_ID": "PRJ-2026-MULTI-01", "Gate": "CDRR", "Artifact_ID": "CDRR-02", "Artifact_Name": "System Requirements Specification (SRS)", "Discipline": "SE", "Mandatory_Type": "Mandatory_IAI", "Release_Level": "U", "Artifact_Status": "Approved", "CM_Released": "Yes", "Peer_Review_Done": "Yes", "Open_Review_Comments": 0},
    {"Project_ID": "PRJ-2026-MULTI-01", "Gate": "CDRR", "Artifact_ID": "CDRR-03", "Artifact_Name": "Master Schedule & Budget Baseline", "Discipline": "PMO", "Mandatory_Type": "Mandatory_IAI", "Release_Level": "U", "Artifact_Status": "Approved", "CM_Released": "Yes", "Peer_Review_Done": "Yes", "Open_Review_Comments": 0},
    {"Project_ID": "PRJ-2026-MULTI-01", "Gate": "CDRR", "Artifact_ID": "CDRR-04", "Artifact_Name": "Quality Assurance Plan (QAP)", "Discipline": "QA", "Mandatory_Type": "Mandatory_IAI", "Release_Level": "U", "Artifact_Status": "Approved", "CM_Released": "Yes", "Peer_Review_Done": "Yes", "Open_Review_Comments": 0},
    {"Project_ID": "PRJ-2026-MULTI-01", "Gate": "CDRR", "Artifact_ID": "CDRR-05", "Artifact_Name": "Deliverables Quality Review Table (7-Day Pre-Gate)", "Discipline": "QA", "Mandatory_Type": "Mandatory_IAI", "Release_Level": "F", "Artifact_Status": "Approved", "CM_Released": "Yes", "Peer_Review_Done": "Yes", "Open_Review_Comments": 0},
    {"Project_ID": "PRJ-2026-MULTI-01", "Gate": "CDRR", "Artifact_ID": "CDRR-06", "Artifact_Name": "Configuration Management Plan (CMP)", "Discipline": "CM", "Mandatory_Type": "Mandatory_IAI", "Release_Level": "U", "Artifact_Status": "Approved", "CM_Released": "Yes", "Peer_Review_Done": "Yes", "Open_Review_Comments": 0},
    {"Project_ID": "PRJ-2026-MULTI-01", "Gate": "CDRR", "Artifact_ID": "CDRR-07", "Artifact_Name": "Software Design Description (SDD)", "Discipline": "ENG", "Mandatory_Type": "Mandatory_Conditional", "Release_Level": "U", "Artifact_Status": "Completed - Minor Action Items", "CM_Released": "Yes", "Peer_Review_Done": "Yes", "Open_Review_Comments": 2},

    # --- TRR: CRITICAL FAILURES IN ENG & QA (Expected: RED) ---
    {"Project_ID": "PRJ-2026-MULTI-01", "Gate": "TRR", "Artifact_ID": "TRR-01", "Artifact_Name": "Project Management Plan (PMP)", "Discipline": "PM", "Mandatory_Type": "Mandatory_IAI", "Release_Level": "F", "Artifact_Status": "Approved", "CM_Released": "Yes", "Peer_Review_Done": "Yes", "Open_Review_Comments": 0},
    {"Project_ID": "PRJ-2026-MULTI-01", "Gate": "TRR", "Artifact_ID": "TRR-02", "Artifact_Name": "System Verification & Test Plan (STP)", "Discipline": "SE", "Mandatory_Type": "Mandatory_IAI", "Release_Level": "F", "Artifact_Status": "Approved", "CM_Released": "Yes", "Peer_Review_Done": "Yes", "Open_Review_Comments": 0},
    {"Project_ID": "PRJ-2026-MULTI-01", "Gate": "TRR", "Artifact_ID": "TRR-03", "Artifact_Name": "Master Schedule & Budget Baseline", "Discipline": "PMO", "Mandatory_Type": "Mandatory_IAI", "Release_Level": "F", "Artifact_Status": "Approved", "CM_Released": "Yes", "Peer_Review_Done": "Yes", "Open_Review_Comments": 0},
    {"Project_ID": "PRJ-2026-MULTI-01", "Gate": "TRR", "Artifact_ID": "TRR-04", "Artifact_Name": "Configuration Management Baseline Report", "Discipline": "CM", "Mandatory_Type": "Mandatory_IAI", "Release_Level": "F", "Artifact_Status": "Approved", "CM_Released": "Yes", "Peer_Review_Done": "Yes", "Open_Review_Comments": 0},
    {"Project_ID": "PRJ-2026-MULTI-01", "Gate": "TRR", "Artifact_ID": "TRR-05", "Artifact_Name": "Software Test Description (STD)", "Discipline": "ENG", "Mandatory_Type": "Mandatory_Conditional", "Release_Level": "P", "Artifact_Status": "In Work", "CM_Released": "No", "Peer_Review_Done": "No", "Open_Review_Comments": 5},
    {"Project_ID": "PRJ-2026-MULTI-01", "Gate": "TRR", "Artifact_ID": "TRR-06", "Artifact_Name": "Deliverables Quality Review Table (7-Day Pre-Gate)", "Discipline": "QA", "Mandatory_Type": "Mandatory_IAI", "Release_Level": "P", "Artifact_Status": "Draft", "CM_Released": "No", "Peer_Review_Done": "No", "Open_Review_Comments": 1},
]
df_deliv = pd.DataFrame(deliverables)

# 3. SE Requirements (Clean, within weight limit, zero TBDs)
df_reqs = pd.DataFrame([
    {"Project_ID": "PRJ-2026-MULTI-01", "Req_ID": "REQ-01", "Sub_System": "System_Level", "Requirement": "SYSTEM CONSTRAINT: Total dry weight shall not exceed 50.0 kg.", "Allocated_Weight_Kg": 0.0, "Status": "Approved"},
    {"Project_ID": "PRJ-2026-MULTI-01", "Req_ID": "REQ-02", "Sub_System": "Radar_Core", "Requirement": "Radar processor weight shall not exceed 18.5 kg.", "Allocated_Weight_Kg": 18.5, "Status": "Approved"},
    {"Project_ID": "PRJ-2026-MULTI-01", "Req_ID": "REQ-03", "Sub_System": "RF_Unit", "Requirement": "RF transceiver weight shall not exceed 22.0 kg.", "Allocated_Weight_Kg": 22.0, "Status": "Approved"},
])

# 4. PMO Schedule & Budget
df_pmo = pd.DataFrame([
    {"Project_ID": "PRJ-2026-MULTI-01", "WBS_Code": "WBS-1.1", "Task_Name": "Gate Readiness Package Submission (7 Days Pre-Gate)", "Planned_End": "2026-12-01", "Forecast_End": "2026-12-01", "Delay_Days": 0, "Critical_Path": "Yes", "Budget_Variance_Pct": 1.2, "QM7_Open_Items": 0, "Status": "Completed"},
    {"Project_ID": "PRJ-2026-MULTI-01", "WBS_Code": "WBS-1.2", "Task_Name": "System Architecture & Requirements Freeze", "Planned_End": "2026-11-25", "Forecast_End": "2026-11-25", "Delay_Days": 0, "Critical_Path": "Yes", "Budget_Variance_Pct": 0.5, "QM7_Open_Items": 0, "Status": "Completed"},
])

# 5. QA Audits & NCRs
df_qa = pd.DataFrame([
    {"Project_ID": "PRJ-2026-MULTI-01", "Audit_ID": "PPQA-01", "Gate": "SRR", "Audit_Status": "Completed - Passed", "Open_Critical_NCRs": 0, "Quality_Table_Submitted_Days_Before": 9},
    {"Project_ID": "PRJ-2026-MULTI-01", "Audit_ID": "PPQA-02", "Gate": "CDRR", "Audit_Status": "Completed - Passed", "Open_Critical_NCRs": 0, "Quality_Table_Submitted_Days_Before": 8},
    {"Project_ID": "PRJ-2026-MULTI-01", "Audit_ID": "PPQA-03", "Gate": "TRR", "Audit_Status": "Pending", "Open_Critical_NCRs": 2, "Quality_Table_Submitted_Days_Before": 1},
])

# 6. CM Configuration Baselines
df_cm = pd.DataFrame([
    {"Project_ID": "PRJ-2026-MULTI-01", "Baseline_ID": "BL-FUNC-01", "Gate": "SRR", "Baseline_Status": "Frozen & Released in Mantara", "Open_ECRs": 0},
    {"Project_ID": "PRJ-2026-MULTI-01", "Baseline_ID": "BL-ALLOC-02", "Gate": "CDRR", "Baseline_Status": "Frozen & Released in Mantara", "Open_ECRs": 0},
    {"Project_ID": "PRJ-2026-MULTI-01", "Baseline_ID": "BL-PROD-03", "Gate": "TRR", "Baseline_Status": "Frozen & Released in Mantara", "Open_ECRs": 0},
])

with pd.ExcelWriter(OUTPUT_FILE, engine="openpyxl") as writer:
    df_meta.to_excel(writer, sheet_name="Project_Metadata", index=False)
    df_deliv.to_excel(writer, sheet_name="Tailoring_Checklist_PM_Gater", index=False)
    df_reqs.to_excel(writer, sheet_name="System_Requirements_SE", index=False)
    df_pmo.to_excel(writer, sheet_name="Project_Schedule_PMO", index=False)
    df_qa.to_excel(writer, sheet_name="Quality_Audits_QA", index=False)
    df_cm.to_excel(writer, sheet_name="CM_Baselines", index=False)

print(f"✅ Created '{OUTPUT_FILE}' successfully with SRR, CDRR, and TRR scenarios!")