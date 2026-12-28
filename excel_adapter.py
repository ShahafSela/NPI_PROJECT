import re
from pathlib import Path
import pandas as pd
from npi_constants import QUALITY_TABLE_LEAD_DAYS, evaluate_table10_triggers


def _sheet_matches(name: str, keywords: list[str]) -> bool:
    """Word/token-boundary aware sheet-name match (splits on _, -, spaces, /)."""
    name_low = name.lower()
    tokens = {t for t in re.split(r"[^a-z0-9]+", name_low) if t}
    for kw in keywords:
        kw_low = kw.lower()
        if len(kw_low) <= 3:
            if kw_low in tokens:
                return True
        elif kw_low in name_low:
            return True
    return False


def _get_sheet_by_keywords(
    sheets: dict[str, pd.DataFrame],
    keywords: list[str],
    used_sheets: set[str],
    exclude_keywords: list[str] | None = None,
) -> pd.DataFrame:
    """Finds the first unused sheet matching any keyword (token-safe, case-insensitive)."""
    for name, df in sheets.items():
        if name in used_sheets:
            continue
        if exclude_keywords and _sheet_matches(name, exclude_keywords):
            continue
        if _sheet_matches(name, keywords):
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

    with pd.ExcelFile(path) as xls:
        sheets = {name: pd.read_excel(xls, sheet_name=name) for name in xls.sheet_names}
    used_sheets: set[str] = set()

    # 1. Flexible Sheet Discovery (ordered to avoid cross-sheet collisions,
    # e.g., "Schedule_Budget_PMO" being stolen by "project" or "budget", or
    # "CM_Baselines" matching substring "se").
    non_meta_tokens = [
        "deliverable", "artifact", "output", "tailoring", "checklist",
        "schedule", "pmo", "gantt", "milestone", "qm7",
        "req", "requirement", "spec", "quality", "audit", "ncr", "fracas", "ppqa",
        "cm", "config", "baseline", "bom", "mantara", "tcs", "eng", "verification",
    ]
    meta_df = _get_sheet_by_keywords(sheets, ["metadata", "meta", "overview", "general", "info"], used_sheets)
    if meta_df.empty:
        meta_df = _get_sheet_by_keywords(sheets, ["project"], used_sheets, exclude_keywords=non_meta_tokens)

    deliv_df = _get_sheet_by_keywords(sheets, ["deliverable", "artifact", "output", "tailoring", "checklist"], used_sheets)
    if deliv_df.empty:
        deliv_df = _get_sheet_by_keywords(sheets, ["gate"], used_sheets, exclude_keywords=["schedule", "pmo", "audit", "quality"])

    pmo_df = _get_sheet_by_keywords(sheets, ["schedule", "pmo", "gantt", "milestone", "qm7", "budget"], used_sheets)
    req_df = _get_sheet_by_keywords(sheets, ["req", "requirement", "se", "spec", "weight"], used_sheets)
    if req_df.empty:
        req_df = _get_sheet_by_keywords(sheets, ["system"], used_sheets)
    qa_df = _get_sheet_by_keywords(sheets, ["qa", "quality", "audit", "ncr", "fracas", "ppqa", "review"], used_sheets)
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

    # 5. PMO, QA, and CM Data (parsed before indicator fallback below)
    pmo_data = _clean_records(pmo_df)
    qa_data = _clean_records(qa_df)
    cm_data = _clean_records(cm_df)

    # 4b. Deterministic project-metadata indicators (quality-table timing,
    # budget/schedule variance, QM7/NCR/waiver/PPQA). Primary source is
    # project_metadata; if absent there, fall back to gate-scoped rows in
    # PMO/QA sheets so workbooks storing indicators on those sheets are not
    # silently ignored.
    def _lookup_num(mapping: dict, candidates: list[str]):
        cols = {str(k).strip().lower(): v for k, v in (mapping or {}).items()}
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

    def _lookup_str(mapping: dict, candidates: list[str]):
        cols = {str(k).strip().lower(): v for k, v in (mapping or {}).items()}
        for cand in candidates:
            if cand.lower() in cols:
                val = cols[cand.lower()]
                return str(val) if val != "" else None
        return None

    def _meta_num(candidates):
        return _lookup_num(metadata, candidates)

    def _meta_str(candidates):
        return _lookup_str(metadata, candidates)

    def _gate_rows(records: list[dict]) -> list[dict]:
        if any(str(r.get("Gate", "")).strip() for r in records):
            matched = [r for r in records if str(r.get("Gate", "")).upper().strip() == gate_name.upper().strip()]
            return matched
        return records

    def _rows_nums(records: list[dict], candidates: list[str]) -> list[float]:
        vals = []
        for r in _gate_rows(records):
            v = _lookup_num(r, candidates)
            if v is not None:
                vals.append(v)
        return vals

    def _rows_strs(records: list[dict], candidates: list[str]) -> list[str]:
        vals = []
        for r in _gate_rows(records):
            v = _lookup_str(r, candidates)
            if v is not None:
                vals.append(v)
        return vals

    qdays = _meta_num(["Quality_Table_Submitted_Days_Before_Gate", "Quality_Table_Submitted_Days_Before"])
    if qdays is None:
        qvals = _rows_nums(qa_data + pmo_data, ["Quality_Table_Submitted_Days_Before_Gate", "Quality_Table_Submitted_Days_Before"])
        qdays = min(qvals) if qvals else None

    budget_var = _meta_num(["Budget_Variance_Pct", "Budget_Overrun_Pct"])
    if budget_var is None:
        bvals = _rows_nums(pmo_data, ["Budget_Variance_Pct", "Budget_Overrun_Pct"])
        budget_var = max(bvals) if bvals else None

    sched_var = _meta_num(["Schedule_Variance_Days"])
    if sched_var is None:
        svals = _rows_nums(pmo_data, ["Schedule_Variance_Days"])
        sched_var = max(svals) if svals else None

    qm7 = _meta_num(["Open_Overdue_QM7_Actions", "QM7_Open_Items"])
    if qm7 is None:
        q_items = _rows_nums(pmo_data, ["Open_Overdue_QM7_Actions", "QM7_Open_Items"])
        qm7 = sum(q_items) if q_items else None

    ncrs = _meta_num(["Open_Major_Critical_NCRs", "Open_Critical_NCRs"])
    if ncrs is None:
        nvals = _rows_nums(qa_data, ["Open_Major_Critical_NCRs", "Open_Critical_NCRs"])
        ncrs = sum(nvals) if nvals else None

    waivers = _meta_num(["Unapproved_Waivers"])
    if waivers is None:
        wvals = _rows_nums(qa_data, ["Unapproved_Waivers"])
        waivers = sum(wvals) if wvals else None

    ppqa = _meta_str(["PPQA_Audit_Done"])
    if ppqa is None:
        pvals = _rows_strs(qa_data, ["PPQA_Audit_Done"])
        if pvals:
            ppqa = "No" if any(v.strip().lower() == "no" for v in pvals) else pvals[0]

    table10_triggers = evaluate_table10_triggers(metadata)
    meta_checks = {
        "quality_table_submitted_days_before_gate": qdays,
        "quality_table_submitted_late": (qdays < QUALITY_TABLE_LEAD_DAYS) if qdays is not None else None,
        "budget_variance_pct": budget_var,
        "schedule_variance_days": sched_var,
        "open_overdue_qm7_actions": qm7,
        "open_major_critical_ncrs": ncrs,
        "unapproved_waivers": waivers,
        "ppqa_audit_done": ppqa,
        "table10_triggers": table10_triggers,
    }
    deterministic_checks = {**se_summary.get("deterministic_checks", {}), **meta_checks}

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
        "table10_triggers": table10_triggers,
    }


if __name__ == "__main__":
    print("Fault-tolerant excel_adapter loaded successfully.")