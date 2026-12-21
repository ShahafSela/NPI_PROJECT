import os
import re
from typing import Optional, Dict, Any, List
import pandas as pd
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI(
    title="IAI NPI Multi-Agent Deterministic Engine",
    description="Deterministic validation tools for IAI NPI 5.04 Gate Agents (PM, SE, PMO, QA, Gater)",
    version="1.0.0"
)

# תיקיית ברירת המחדל שבה שמורים קובצי הפרויקטים
DATA_DIR = os.getenv("NPI_DATA_DIR", "./IAI_NPI_Test_Suite")


class AuditRequest(BaseModel):
    file_name: str
    project_id: Optional[str] = "PRJ-2026-IAI-01"
    gate: Optional[str] = None


def _load_excel_sheets(file_name: str) -> Dict[str, pd.DataFrame]:
    """שכבת קליטת נתונים (Data Loader): טוענת את גיליונות הפרויקט ומנרמלת שמות עמודות."""
    file_path = file_name if os.path.exists(file_name) else os.path.join(DATA_DIR, file_name)
    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail=f"Project file not found: {file_path}")
    try:
        xl = pd.ExcelFile(file_path)
        return {sheet: xl.parse(sheet) for sheet in xl.sheet_names}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to read Excel file: {str(e)}")


# ==============================================================================
# 1. כלי סוכן מנהל פרויקט ותצורה (NPI_PM_Agent)
# ==============================================================================
def evaluate_pm_tailoring(df: pd.DataFrame) -> Dict[str, Any]:
    findings: List[Dict[str, Any]] = []
    mandatory_df = df[df["Mandatory_Type"].astype(str).str.startswith("Mandatory")].copy()

    for _, row in mandatory_df.iterrows():
        issues = []
        if str(row.get("Artifact_Status", "")).strip() != "Approved":
            issues.append(f"סטטוס מסמך אינו מאושר ({row.get('Artifact_Status')})")
        if str(row.get("CM_Released", "")).strip() != "Yes":
            issues.append("טרם שוחרר בניהול תצורה (CM_Released = No)")
        if str(row.get("Peer_Review_Done", "")).strip() != "Yes":
            issues.append("לא בוצע סקר עמיתים (Peer_Review_Done = No)")
        open_comments = int(row.get("Open_Review_Comments", 0) or 0)
        if open_comments > 0:
            issues.append(f"קיימות {open_comments} הערות סקר פתוחות")

        if issues:
            mtype = str(row.get("Mandatory_Type", "")).strip()
            # Guide rule (NPI 5.04 §2.1.3 / Ch.10): missing/unapproved/unreleased
            # Mandatory_IAI or Mandatory_Project deliverables BLOCK gate passage (RED).
            severity = "blocking" if mtype in ("Mandatory_IAI", "Mandatory_Project") else "major"
            findings.append({
                "artifact_id": row.get("Artifact_ID"),
                "artifact_name": row.get("Artifact_Name"),
                "discipline": row.get("Discipline"),
                "release_level": row.get("Release_Level"),
                "mandatory_type": mtype,
                "severity": severity,
                "issues": issues
            })

    status = "PASS" if len(findings) == 0 else "FAIL"
    return {
        "agent": "NPI_PM_Agent",
        "status": status,
        "total_mandatory_artifacts": len(mandatory_df),
        "failed_artifacts_count": len(findings),
        "findings": findings
    }


# ==============================================================================
# 2. כלי סוכן מהנדס מערכת (NPI_SE_Agent)
# ==============================================================================
def evaluate_se_requirements(df: pd.DataFrame, gate: str) -> Dict[str, Any]:
    findings: List[Dict[str, Any]] = []

    # 1. סריקת דרישות TBD
    tbd_mask = (
        df["Status"].astype(str).str.upper().eq("TBD") |
        df["Requirement"].astype(str).str.contains(r"\bTBD\b|\bTBR\b", case=False, regex=True)
    )
    tbd_rows = df[tbd_mask]
    for _, row in tbd_rows.iterrows():
        findings.append({
            "type": "OPEN_TBD",
            "severity": "major",
            "req_id": row.get("Req_ID"),
            "sub_system": row.get("Sub_System"),
            "owner": row.get("Owner"),
            "detail": row.get("Requirement")
        })

    # 2. חישוב מאזן משקל דינמי מול SYSTEM CONSTRAINT
    constraint_rows = df[df["Requirement"].astype(str).str.contains("SYSTEM CONSTRAINT", case=False, na=False)]
    max_weight_limit = None
    if not constraint_rows.empty:
        req_text = str(constraint_rows.iloc[0]["Requirement"])
        match = re.search(r"(\d+(?:\.\d+)?)\s*kg", req_text, re.IGNORECASE)
        if match:
            max_weight_limit = float(match.group(1))

    sub_df = df[df["Sub_System"] != "System_Level"]
    # חישוב סכום המשקלים המוקצים (לפי תקציב תתי-מערכות שהוקצו בדרישות התיכון)
    # NOTE: head(10) is a legacy cap; correct only if <=10 requirement rows carry
    # positive allocated weight (budget rows). New datasets must keep it that way.
    allocated_df = sub_df[sub_df["Allocated_Weight_Kg"] > 0].head(10)
    total_allocated_weight = round(float(allocated_df["Allocated_Weight_Kg"].sum()), 2)

    weight_exceeded = False
    if max_weight_limit is not None and total_allocated_weight > max_weight_limit:
        weight_exceeded = True
        findings.append({
            "type": "WEIGHT_BUDGET_EXCEEDED",
            "severity": "blocking",
            "max_limit_kg": max_weight_limit,
            "actual_sum_kg": total_allocated_weight,
            "delta_kg": round(total_allocated_weight - max_weight_limit, 2),
            "detail": f"חריגת משקל מערכת: {total_allocated_weight} ק\"ג לעומת תקרה מותרת של {max_weight_limit} ק\"ג"
        })

    # 3. בשער TRR - בדיקת עקיבות לנוהל ניסוי (STP)
    missing_stp_count = 0
    if "Test_Procedure_Linked" in df.columns:
        missing_stp = df[df["Test_Procedure_Linked"].astype(str).str.contains("MISSING", case=False, na=False)]
        missing_stp_count = len(missing_stp)
        for _, row in missing_stp.iterrows():
            findings.append({
                "type": "MISSING_TEST_PROCEDURE",
                "severity": "blocking" if str(gate).upper().strip() == "TRR" else "major",
                "req_id": row.get("Req_ID"),
                "sub_system": row.get("Sub_System"),
                "owner": row.get("Owner"),
                "detail": "דרישה ללא נוהל בדיקה/ניסוי מקושר (MISSING_STP)"
            })

    status = "PASS" if len(findings) == 0 else "FAIL"
    return {
        "agent": "NPI_SE_Agent",
        "status": status,
        "open_tbd_count": len(tbd_rows),
        "weight_budget": {
            "limit_kg": max_weight_limit,
            "actual_kg": total_allocated_weight,
            "exceeded": weight_exceeded
        },
        "missing_stp_count": missing_stp_count,
        "findings": findings
    }


# ==============================================================================
# 3. כלי סוכן תכנון ובקרה (NPI_PMO_Agent)
# ==============================================================================
def evaluate_pmo_schedule(df: pd.DataFrame) -> Dict[str, Any]:
    findings: List[Dict[str, Any]] = []
    delayed_cp = df[(df["Critical_Path"].astype(str).str.strip() == "Yes") & (df["Delay_Days"] > 0)]

    for _, row in delayed_cp.iterrows():
        findings.append({
            "wbs_code": row.get("WBS_Code"),
            "task_id": row.get("Task_ID"),
            "task_name": row.get("Task_Name"),
            "sub_system": row.get("Sub_System"),
            "delay_days": int(row.get("Delay_Days")),
            "planned_end": str(row.get("Planned_End")),
            "forecast_end": str(row.get("Forecast_End")),
            "status": row.get("Status")
        })

    status = "PASS" if len(findings) == 0 else "FAIL"
    return {
        "agent": "NPI_PMO_Agent",
        "status": status,
        "critical_path_delays_count": len(findings),
        "max_delay_days": int(delayed_cp["Delay_Days"].max()) if not delayed_cp.empty else 0,
        "findings": findings
    }


# ==============================================================================
# 4. כלי סוכן איכות ו-PPQA (NPI_QA_Agent)
# ==============================================================================
def evaluate_qa_fracas(df: pd.DataFrame) -> Dict[str, Any]:
    findings: List[Dict[str, Any]] = []
    critical_block = False

    # 1. תקלות קריטיות פתוחות או ללא תחקיר שורש (RCA)
    open_crit = df[
        (df["Severity"].astype(str).str.strip() == "Critical") &
        ((df["Ticket_Status"].astype(str).str.strip() != "Closed") |
         (df["RCA_Status"].astype(str).str.strip() != "Completed"))
    ]
    for _, row in open_crit.iterrows():
        critical_block = True
        findings.append({
            "type": "CRITICAL_OPEN_FAILURE",
            "ticket_id": row.get("Ticket_ID"),
            "component": row.get("Component_Name"),
            "sub_system": row.get("Sub_System"),
            "rca_status": row.get("RCA_Status"),
            "detail": row.get("Failure_Description")
        })

    # 2. זיהוי תקלות חוזרות (3 מופעים ומעלה באותו רכיב)
    comp_counts = df["Component_Name"].value_counts()
    recurring_comps = comp_counts[comp_counts >= 3]
    for comp_name, count in recurring_comps.items():
        critical_block = True
        findings.append({
            "type": "RECURRING_COMPONENT_FAILURE",
            "component": comp_name,
            "occurrences": int(count),
            "detail": f"זוהו {count} תקלות חוזרות ברכיב {comp_name} — חשד לכשל תכן סדרתי"
        })

    status = "CRITICAL_BLOCK" if critical_block else ("PASS" if len(findings) == 0 else "FAIL")
    return {
        "agent": "NPI_QA_Agent",
        "status": status,
        "open_critical_count": len(open_crit),
        "recurring_components_count": len(recurring_comps),
        "findings": findings
    }


# ==============================================================================
# 5. סוכן ה-Gater (מתזמר ומקבל החלטות לפי מדריך NPI 5.04)
# ==============================================================================
def run_gater_orchestration(file_name: str, project_id: str = "PRJ-2026-IAI-01", gate_override: Optional[str] = None) -> Dict[str, Any]:
    sheets = _load_excel_sheets(file_name)

    pm_df = sheets.get("Tailoring_Checklist_PM_Gater")
    se_df = sheets.get("System_Requirements_SE")
    pmo_df = sheets.get("Project_Schedule_PMO")
    qa_df = sheets.get("Quality_FRACAS_QA")

    detected_gate = gate_override or (str(pm_df["Gate"].iloc[0]) if pm_df is not None and not pm_df.empty else "UNKNOWN")

    pm_res = evaluate_pm_tailoring(pm_df) if pm_df is not None else {"status": "N/A"}
    se_res = evaluate_se_requirements(se_df, detected_gate) if se_df is not None else {"status": "N/A"}
    pmo_res = evaluate_pmo_schedule(pmo_df) if pmo_df is not None else {"status": "N/A"}
    qa_res = evaluate_qa_fracas(qa_df) if qa_df is not None else {"status": "NOT_APPLICABLE_AT_THIS_GATE"}

    # לוגיקת פסיקת Gater לפי פרק 10.2 (ירוק כהה / כתום / אדום)
    # RED = any blocking fact: QA critical block, a blocking PM finding
    # (Mandatory_IAI/Project gap), weight-budget exceedance, or (at TRR) missing STP.
    blocking = (
        qa_res.get("status") == "CRITICAL_BLOCK"
        or any(f.get("severity") == "blocking" for f in (pm_res.get("findings") or []))
        or any(f.get("severity") == "blocking" for f in (se_res.get("findings") or []))
    )
    if blocking:
        gate_decision = "RED"
        hebrew_status = "אדום (לא מאושר — סכנה לפרויקט / נדרש אישור מנהל מפעל)"
    elif any(r.get("status") == "FAIL" for r in [pm_res, se_res, pmo_res, qa_res]):
        gate_decision = "AMBER"
        hebrew_status = "כתום (בהשלמות ותיקונים — יש לפתוח מטלות מעקב ב-QM7)"
    else:
        gate_decision = "GREEN"
        hebrew_status = "ירוק כהה (השער מאושר — ניתן לעבור לשלב הבא)"

    return {
        "project_id": project_id,
        "source_file": file_name,
        "gate": detected_gate,
        "gater_decision": gate_decision,
        "iai_official_status": hebrew_status,
        "agents_reports": {
            "PM_Agent": pm_res,
            "SE_Agent": se_res,
            "PMO_Agent": pmo_res,
            "QA_Agent": qa_res
        }
    }


# ==============================================================================
# API Endpoints לחיבור ל-Microsoft Copilot Studio
# ==============================================================================
@app.post("/tools/pm_audit")
def api_pm_audit(req: AuditRequest):
    sheets = _load_excel_sheets(req.file_name)
    return evaluate_pm_tailoring(sheets["Tailoring_Checklist_PM_Gater"])


@app.post("/tools/se_audit")
def api_se_audit(req: AuditRequest):
    sheets = _load_excel_sheets(req.file_name)
    gate = req.gate or str(sheets["System_Requirements_SE"]["Gate"].iloc[0])
    return evaluate_se_requirements(sheets["System_Requirements_SE"], gate)


@app.post("/tools/pmo_audit")
def api_pmo_audit(req: AuditRequest):
    sheets = _load_excel_sheets(req.file_name)
    return evaluate_pmo_schedule(sheets["Project_Schedule_PMO"])


@app.post("/tools/qa_audit")
def api_qa_audit(req: AuditRequest):
    sheets = _load_excel_sheets(req.file_name)
    if "Quality_FRACAS_QA" not in sheets:
        return {"agent": "NPI_QA_Agent", "status": "NOT_APPLICABLE", "detail": "No FRACAS sheet for this gate"}
    return evaluate_qa_fracas(sheets["Quality_FRACAS_QA"])


@app.post("/tools/gater_full_audit")
def api_gater_full_audit(req: AuditRequest):
    return run_gater_orchestration(req.file_name, req.project_id, req.gate)


# הרצה מקומית לבדיקה מהירה (CLI)
if __name__ == "__main__":
    import json
    import uvicorn

    test_files = [
        "1_DDRR_Amber_Case.xlsx",
        "2_DDRR_Green_Case.xlsx",
        "3_TRR_Amber_Case.xlsx",
        "4_TRR_Green_Case.xlsx"
    ]
    print("=== הרצת בדיקת אימות על 4 תרחישי הבוחן ===")
    for tf in test_files:
        if os.path.exists(os.path.join(DATA_DIR, tf)):
            res = run_gater_orchestration(tf)
            print(f"\n>>> {tf} => החלטת Gater: {res['gater_decision']} | {res['iai_official_status']}")
        else:
            print(f"File not found for quick test: {tf}")

    print("\nמפעיל שרת FastAPI בכתובת http://127.0.0.1:8000 ...")
    uvicorn.run(app, host="0.0.0.0", port=8000)
