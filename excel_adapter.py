import re
from pathlib import Path
import pandas as pd


def _get_sheet_by_keywords(sheets: dict[str, pd.DataFrame], keywords: list[str], used_sheets: set[str]) -> pd.DataFrame:
    """Finds the first unused sheet matching any keyword (case-insensitive)."""
    for name, df in sheets.items():
        if name in used_sheets:
            continue
        if any(kw.lower() in name.lower() for kw in keywords):
            used_sheets.add(name)
            return df
    return pd.DataFrame()


def _find_column(df: pd.DataFrame, candidates: list[str]) -> str | None:
    """Finds the first column matching any candidate name (case-insensitive, substring-friendly)."""
    if df.empty:
        return None
    cols_lower = {str(c).strip().lower(): str(c) for c in df.columns}
    # 1. Exact case-insensitive match first
    for cand in candidates:
        if cand.lower() in cols_lower:
            return cols_lower[cand.lower()]
    # 2. Substring match fallback
    for cand in candidates:
        for col_low, col_orig in cols_lower.items():
            if cand.lower() in col_low:
                return col_orig
    return None


def _clean_records(df: pd.DataFrame) -> list[dict]:
    """Converts a DataFrame into clean JSON-serializable records without NaN/Timestamp issues."""
    if df.empty:
        return []
    cleaned = df.dropna(how="all").fillna("")
    records = []
    for row in cleaned.to_dict(orient="records"):
        clean_row = {}
        for k, v in row.items():
            key_str = str(k).strip()
            if pd.isna(v) or v == "":
                clean_row[key_str] = ""
            elif hasattr(v, "isoformat"):
                clean_row[key_str] = v.isoformat()
            else:
                clean_row[key_str] = v
        records.append(clean_row)
    return records


def parse_excel_to_npi_contract(excel_path: str, gate_name: str = "DDRR") -> dict:
    """
    Fault-tolerant Thin Adapter: Reads ANY NPI project Excel workbook regardless of
    file name, sheet naming variations, or column naming differences, and maps it
    into the generic NPI Input Contract + deterministic engineering pre-checks.
    """
    path = Path(excel_path)
    if not path.exists():
        raise FileNotFoundError(f"Excel file not found: {excel_path}")

    xls = pd.ExcelFile(path)
    sheets = {name: xls.parse(name) for name in xls.sheet_names}
    used_sheets: set[str] = set()

    # 1. Flexible Sheet Discovery
    meta_df = _get_sheet_by_keywords(sheets, ["meta", "project", "info", "overview", "general"], used_sheets)
    deliv_df = _get_sheet_by_keywords(sheets, ["deliverable", "artifact", "output", "tailoring", "gate"], used_sheets)
    req_df = _get_sheet_by_keywords(sheets, ["req", "se", "system", "spec", "budget", "weight"], used_sheets)
    pmo_df = _get_sheet_by_keywords(sheets, ["schedule", "budget", "pmo", "gantt", "milestone", "qm7"], used_sheets)
    qa_df = _get_sheet_by_keywords(sheets, ["qa", "quality", "audit", "ncr", "review"], used_sheets)
    cm_df = _get_sheet_by_keywords(sheets, ["cm", "config", "baseline", "bom", "mantara", "tcs"], used_sheets)

    # Preserve any extra/unmatched sheets so zero data is ever lost
    extra_sheets = {
        name: _clean_records(df)
        for name, df in sheets.items()
        if name not in used_sheets and not df.dropna(how="all").empty
    }

    # 2. Extract Metadata (supports both horizontal row-based and vertical Key-Value tables)
    metadata_records = _clean_records(meta_df)
    if len(metadata_records) == 1:
        metadata = metadata_records[0]
    elif len(metadata_records) > 1 and len(meta_df.columns) == 2:
        # Handle 2-column Key/Value metadata sheets
        k_col, v_col = meta_df.columns[0], meta_df.columns[1]
        metadata = {
            str(r[k_col]).strip(): r[v_col]
            for r in metadata_records
            if str(r.get(k_col, "")).strip()
        }
    else:
        metadata = metadata_records[0] if metadata_records else {"File_Name": path.stem}

    # 3. Deliverables
    deliverables = _clean_records(deliv_df)

    # 4. Fault-Tolerant Deterministic SE Pre-Checks (Weight Budget & Open TBDs)
    se_records = _clean_records(req_df)
    se_summary = {
        "requirements": se_records,
        "deterministic_checks": {},
    }

    if not req_df.empty:
        req_clean = req_df.dropna(how="all").fillna("")
        id_col = _find_column(req_clean, ["Req_ID", "Requirement_ID", "ID", "Item"])
        subsys_col = _find_column(req_clean, ["Subsystem", "Sub_System", "Component", "Category", "Item"])
        weight_col = _find_column(req_clean, ["Allocated_Weight_Kg", "Weight_Kg", "Weight", "Mass"])

        # Count open TBDs/TBRs across all text cells in the requirements sheet
        tbd_mask = req_clean.apply(
            lambda row: any("TBD" in str(val).upper() or "TBR" in str(val).upper() for val in row),
            axis=1,
        )
        tbd_rows = req_clean[tbd_mask]
        open_tbd_ids = (
            [str(x) for x in tbd_rows[id_col].tolist() if str(x).strip()]
            if id_col
            else [f"Row_{idx + 2}" for idx in tbd_rows.index]
        )

        max_weight = None
        total_allocated_weight = None
        weight_limit_source = None

        if weight_col:
            if subsys_col:
                constraint_mask = req_clean[subsys_col].astype(str).str.upper().str.contains(
                    "SYSTEM CONSTRAINT|LIMIT|MAX|BUDGET", regex=True
                )
                constraint_rows = req_clean[constraint_mask]
                subsys_rows = req_clean[~constraint_mask]
            else:
                constraint_rows = pd.DataFrame()
                subsys_rows = req_clean

            if not constraint_rows.empty:
                max_weight = float(pd.to_numeric(constraint_rows[weight_col], errors="coerce").fillna(0).sum())
                weight_limit_source = "subsystem_constraint_row"

            # Preferred source: the SYSTEM CONSTRAINT limit stated in requirement
            # TEXT (e.g. "shall not exceed 28.0 kg"), as in npi_agents_server.py.
            # The subsystem-column heuristic above misses rows labelled
            # "System_Level", which previously left the limit as None.
            text_cols = [c for c in req_clean.columns
                         if any(k in str(c).lower() for k in ("requirement", "description", "text"))]
            for col in text_cols:
                for val in req_clean[col].astype(str):
                    if "SYSTEM CONSTRAINT" in val.upper():
                        m = re.search(r"(\d+(?:\.\d+)?)\s*kg", val, re.IGNORECASE)
                        if m:
                            max_weight = float(m.group(1))
                            weight_limit_source = f"requirement_text:{col}"
                            break
                if weight_limit_source and weight_limit_source.startswith("requirement_text"):
                    break

            total_allocated_weight = float(
                pd.to_numeric(subsys_rows[weight_col], errors="coerce").fillna(0).sum()
            )

        se_summary["deterministic_checks"] = {
            "open_tbd_count": int(len(tbd_rows)),
            "open_tbd_ids": open_tbd_ids,
            "system_weight_limit_kg": max_weight,
            "weight_limit_source": weight_limit_source,
            "total_allocated_weight_kg": round(total_allocated_weight, 2)
            if total_allocated_weight is not None
            else None,
            "weight_exceeded_by_kg": round(total_allocated_weight - max_weight, 2)
            if (max_weight is not None and total_allocated_weight is not None)
            else None,
        }

    # 4b. Deterministic project-metadata indicators (quality-table timing,
    # budget/schedule variance, QM7/NCR/waiver/PPQA). Agents must cite these
    # facts instead of re-deriving or claiming them missing.
    def _meta_num(candidates):
        cols = {str(k).strip().lower(): v for k, v in metadata.items()}
        for cand in candidates:
            if cand.lower() in cols:
                try:
                    return float(cols[cand.lower()])
                except (TypeError, ValueError):
                    return None
        for cand in candidates:
            for key_low, val in cols.items():
                if cand.lower() in key_low:
                    try:
                        return float(val)
                    except (TypeError, ValueError):
                        return None
        return None

    def _meta_str(candidates):
        cols = {str(k).strip().lower(): v for k, v in metadata.items()}
        for cand in candidates:
            if cand.lower() in cols:
                return str(cols[cand.lower()])
        return None

    qdays = _meta_num(["Quality_Table_Submitted_Days_Before_Gate", "Quality_Table_Submitted_Days_Before"])
    meta_checks = {
        "quality_table_submitted_days_before_gate": qdays,
        "quality_table_submitted_late": (qdays < 7) if qdays is not None else None,
        "budget_variance_pct": _meta_num(["Budget_Variance_Pct"]),
        "schedule_variance_days": _meta_num(["Schedule_Variance_Days"]),
        "open_overdue_qm7_actions": _meta_num(["Open_Overdue_QM7_Actions", "QM7_Open_Items"]),
        "open_major_critical_ncrs": _meta_num(["Open_Major_Critical_NCRs", "Open_Critical_NCRs"]),
        "unapproved_waivers": _meta_num(["Unapproved_Waivers"]),
        "ppqa_audit_done": _meta_str(["PPQA_Audit_Done"]),
    }
    deterministic_checks = {**se_summary.get("deterministic_checks", {}), **meta_checks}

    # 5. PMO, QA, and CM Data
    pmo_data = _clean_records(pmo_df)
    qa_data = _clean_records(qa_df)
    cm_data = _clean_records(cm_df)

    return {
        "target_gate": gate_name,
        "source_file": path.name,
        "available_sheets": list(sheets.keys()),
        "project_metadata": metadata,
        "deliverables": deliverables,
        "se_engineering_data": se_summary,
        "pmo_schedule_budget": pmo_data,
        "qa_audits_and_ncrs": qa_data,
        "cm_configuration_data": cm_data,
        "additional_unmapped_sheets": extra_sheets,
        "deterministic_checks": deterministic_checks,
    }


if __name__ == "__main__":
    print("Fault-tolerant excel_adapter loaded successfully.")