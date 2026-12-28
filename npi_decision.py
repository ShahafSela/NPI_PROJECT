"""
Deterministic decision layer for IAI NPI gate audits (Code -> LLM -> Code).

Responsibilities are deliberately split:
  * FACTS: computed ONLY here, in code, from the structured input contract
    (mandatory-deliverable gaps, open TBDs, weight-budget exceedance,
    missing STP at TRR, critical-path delays, critical/recurring FRACAS,
    and project-metadata indicators). Every fact carries an evidence string
    pointing at the exact contract field it came from, and a severity
    assigned by CODE rules -- never trusted from an LLM.
  * JUDGEMENT: the discipline agents (LLM) may add findings of their own
    (e.g. document-content quality). A discipline 'fail' with no matching
    deterministic fact is surfaced as a discrepancy and can tilt the gate
    to ORANGE (human review), but can never by itself produce RED.
  * DECISION: RED iff at least one blocking fact; ORANGE iff any
    major/minor fact, any LLM-discipline fail, or any insufficient-info
    discipline; otherwise DARK GREEN.
"""
import json
import re
from collections import Counter
from npi_constants import (
    QUALITY_TABLE_LEAD_DAYS,
    evaluate_table10_triggers,
    is_conditional_trigger_met,
)

SEVERITY_RANK = {"blocking": 3, "major": 2, "minor": 1}
_SEVERITY_ALIASES = {
    "critical": "blocking", "blocking": "blocking", "blocker": "blocking", "severe": "blocking",
    "major": "major", "minor": "minor",
}


def normalize_severity(value) -> str | None:
    if value is None:
        return None
    return _SEVERITY_ALIASES.get(str(value).strip().lower())


def extract_json_object(text: str) -> dict:
    """Extract the first valid JSON object from an LLM response (tolerant)."""
    if not isinstance(text, str):
        raise ValueError("response is not text")
    start = text.find("{")
    if start == -1:
        raise ValueError("No JSON object found in response")
    obj, _ = json.JSONDecoder().raw_decode(text, start)
    if not isinstance(obj, dict):
        raise ValueError("JSON root is not an object")
    return obj


def parse_discipline_result(agent: str, payload: dict) -> dict:
    """Normalize one discipline-agent invoke result into a stable structure.

    Accepts the orchestrator's invoke dicts: {agent, raw_response},
    {agent, verdict, error}, or skipped markers {agent, verdict='not_evaluated'}.
    Tolerant to the Uniform Response Contract variants used by the Foundry agents.
    """
    parsed = {"agent": agent, "verdict": "unknown", "findings": [],
              "confidence": None, "escalate": False, "parse_error": None, "raw": None}
    if not isinstance(payload, dict):
        parsed["parse_error"] = "payload is not a dict"
        return parsed
    if payload.get("verdict") == "not_evaluated":
        parsed["verdict"] = "not_evaluated"
        parsed["reason"] = payload.get("reason", "")
        return parsed
    if payload.get("error") and not payload.get("raw_response"):
        parsed["verdict"] = "insufficient information"
        parsed["parse_error"] = str(payload["error"])
        return parsed
    raw = payload.get("raw_response", "")
    try:
        obj = extract_json_object(raw)
    except Exception as e:  # noqa: BLE001 - surface as parse_error, never crash the audit
        parsed["parse_error"] = f"{type(e).__name__}: {e}"
        return parsed
    parsed["raw"] = obj
    # Agents sometimes place the verdict under a synonym key; be tolerant.
    verdict_raw = ""
    for key in ("verdict", "overall_verdict", "result", "decision", "status", "assessment", "gate_verdict"):
        val = obj.get(key)
        if isinstance(val, str) and val.strip():
            verdict_raw = val.strip().lower()
            break
    if "insufficient" in verdict_raw or verdict_raw in ("unknown", "cannot determine", "n/a"):
        parsed["verdict"] = "insufficient information"
    elif "pass" in verdict_raw:
        parsed["verdict"] = "pass"
    elif "fail" in verdict_raw or "not_ready" in verdict_raw or "not ready" in verdict_raw or "reject" in verdict_raw:
        parsed["verdict"] = "fail"
    parsed["confidence"] = obj.get("confidence")
    esc = obj.get("escalate")
    parsed["escalate"] = bool(esc.get("required")) if isinstance(esc, dict) else bool(esc)
    findings = []
    raw_findings = obj.get("findings") or obj.get("issues") or obj.get("gaps") or obj.get("problems") or []
    if isinstance(raw_findings, dict):
        raw_findings = list(raw_findings.values())
    for i, f in enumerate(raw_findings if isinstance(raw_findings, list) else []):
        # Skip informational pseudo-findings some agents emit with severity="pass".
        if isinstance(f, dict) and str(f.get("severity", "")).strip().lower() == "pass":
            continue
        if isinstance(f, dict):
            evidence = f.get("evidence") or f.get("evidence_ref") or ""
            if isinstance(evidence, list):
                evidence = "; ".join(str(x) for x in evidence)
            findings.append({
                "id": str(f.get("id") or f"finding-{i+1}"),
                "severity": normalize_severity(f.get("severity")),
                "category": f.get("category"),
                "description": str(f.get("description") or f.get("detail") or ""),
                "evidence": str(evidence),
            })
        else:
            findings.append({"id": f"finding-{i+1}", "severity": None, "category": None,
                             "description": str(f), "evidence": ""})
    # Top-level evidence list (SE contract variant) is attached to the first finding if empty.
    top_evidence = obj.get("evidence") or []
    if isinstance(top_evidence, list) and top_evidence and findings and not findings[0]["evidence"]:
        findings[0]["evidence"] = "; ".join(str(x) for x in top_evidence)
    parsed["findings"] = findings
    return parsed


def _num(value):
    if value is None:
        return None
    try:
        if isinstance(value, str):
            value = value.strip().replace(",", "")
            if not value:
                return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _meta_get(metadata: dict, candidates: list[str]):
    """Case-insensitive exact-then-substring metadata lookup."""
    lowered = {str(k).strip().lower(): v for k, v in (metadata or {}).items()}
    for cand in candidates:
        if cand.lower() in lowered:
            return lowered[cand.lower()]
    for cand in candidates:
        for key_low, val in lowered.items():
            if cand.lower() in key_low:
                return val
    return None


def _fact(category, severity, discipline, evidence, artifact_id=None):
    return {"category": category, "severity": severity, "discipline": discipline,
            "artifact_id": artifact_id, "evidence": evidence}


def compute_deterministic_facts(contract: dict) -> list[dict]:
    """All gate facts computed by code from the input contract. LLM-independent."""
    facts: list[dict] = []
    gate = str(contract.get("target_gate", "")).upper().strip()
    metadata = contract.get("project_metadata", {}) or {}
    table10_triggers = evaluate_table10_triggers(metadata)

    # --- Deliverables (Full-Kit rules, field-name tolerant) ---
    deliverables = contract.get("deliverables", []) or []
    has_gate_col = any("Gate" in d and str(d.get("Gate", "")).strip() for d in deliverables)
    gate_deliverables = ([d for d in deliverables if str(d.get("Gate", "")).upper().strip() == gate]
                         if has_gate_col else deliverables)
    for d in gate_deliverables:
        artifact_id = str(d.get("Artifact_ID", "") or d.get("Artifact_Name", "") or "?")
        artifact_name = str(d.get("Artifact_Name", "") or "")
        discipline = str(d.get("Discipline", "") or "").upper().strip() or None
        mtype = str(d.get("Mandatory_Type") or d.get("Classification") or "").strip()
        trigger_rule = str(d.get("Trigger_Rule", "") or "").strip()
        status = str(d.get("Artifact_Status") or d.get("Status") or "").strip()
        cm = str(d.get("CM_Released", "") or "").strip()
        peer = str(d.get("Peer_Review_Done", "") or "").strip()
        comments = _num(d.get("Open_Review_Comments")) or 0.0
        is_mandatory = mtype.lower().startswith("mandatory")
        blocking_types = ("mandatory_iai", "mandatory_project")
        if mtype.lower() == "mandatory_conditional":
            triggered, trigger_label = is_conditional_trigger_met(trigger_rule, table10_triggers, artifact_name)
        else:
            triggered, trigger_label = True, ""

        def sev(kind):  # kind: 'status' (hard) or 'process' (peer/comments)
            if not is_mandatory:
                return "minor"
            if mtype.lower() in blocking_types:
                return "blocking" if kind == "status" else "major"
            if mtype.lower() == "mandatory_conditional":
                if not triggered:
                    return "minor"
                return "major" if kind == "status" else "minor"
            return "major"

        issues = []
        if status.lower() != "approved":
            issues.append((sev("status"), f"status={status or 'missing'}"))
        if cm and cm.lower() != "yes":
            issues.append((sev("status"), f"CM_Released={cm}"))
        if peer and peer.lower() != "yes":
            issues.append((sev("process"), f"Peer_Review_Done={peer}"))
        if comments > 0:
            issues.append((sev("process"), f"Open_Review_Comments={int(comments)}"))
        if issues:
            worst = max(issues, key=lambda x: SEVERITY_RANK[x[0]])[0]
            detail = "; ".join(msg for _, msg in issues)
            trig_suffix = f" [trigger={trigger_label}:{'met' if triggered else 'not_met'}]" if trigger_label else ""
            facts.append(_fact("MISSING_OR_INCOMPLETE_DELIVERABLE", worst, discipline,
                               f"deliverables[{artifact_id}] Mandatory_Type={mtype or 'n/a'}{trig_suffix}: {detail}", artifact_id))

    # --- SE engineering facts (from adapter deterministic checks) ---
    se_checks = (contract.get("se_engineering_data", {}) or {}).get("deterministic_checks", {}) or {}
    for req_id in se_checks.get("open_tbd_ids") or []:
        facts.append(_fact("OPEN_TBD", "major", "SE",
                           f"System_Requirements_SE[{req_id}].Status contains TBD/TBR", str(req_id)))
    if not se_checks.get("open_tbd_ids") and (se_checks.get("open_tbd_count") or 0):
        facts.append(_fact("OPEN_TBD", "major", "SE",
                           f"open_tbd_count={se_checks['open_tbd_count']} (ids unavailable)"))
    exceeded = _num(se_checks.get("weight_exceeded_by_kg"))
    if exceeded is not None and exceeded > 0:
        facts.append(_fact("WEIGHT_BUDGET_EXCEEDED", "blocking", "SE",
                           f"total_allocated_weight_kg={se_checks.get('total_allocated_weight_kg')} "
                           f"exceeds system_weight_limit_kg={se_checks.get('system_weight_limit_kg')} by {exceeded} kg"))

    # --- TRR traceability: requirements without linked test procedure ---
    if gate in ("TRR", "PRR"):
        for r in (contract.get("se_engineering_data", {}) or {}).get("requirements", []) or []:
            link = str(r.get("Test_Procedure_Linked", "") or "")
            if "MISSING" in link.upper():
                facts.append(_fact("MISSING_STP", "blocking", "SE",
                                   f"System_Requirements_SE[{r.get('Req_ID', '?')}].Test_Procedure_Linked={link}",
                                   str(r.get("Req_ID", ""))))

    # --- PMO schedule facts ---
    pmo_rows = contract.get("pmo_schedule_budget", []) or []
    pmo_has_gate_col = any(str(x.get("Gate", "")).strip() for x in pmo_rows)
    for t in pmo_rows:
        tgate = str(t.get("Gate", gate)).upper().strip()
        if pmo_has_gate_col and t.get("Gate") and tgate != gate:
            continue
        delay = _num(t.get("Delay_Days")) or 0.0
        if str(t.get("Critical_Path", "")).strip().lower() == "yes" and delay > 0:
            facts.append(_fact("CRITICAL_PATH_DELAY", "major", "PMO",
                               f"Project_Schedule_PMO[{t.get('WBS_Code', '?')}] Delay_Days={int(delay)} on critical path",
                               str(t.get("WBS_Code", ""))))

    # --- QA FRACAS facts (records may be the FRACAS sheet mapped by the adapter) ---
    qa_records = contract.get("qa_audits_and_ncrs", []) or []
    fracas = [r for r in qa_records if "Severity" in r and "Ticket_Status" in r]
    for r in fracas:
        sev = str(r.get("Severity", "")).strip().lower()
        open_ = str(r.get("Ticket_Status", "")).strip().lower() != "closed"
        rca_open = str(r.get("RCA_Status", "")).strip().lower() != "completed"
        if sev == "critical" and (open_ or rca_open):
            facts.append(_fact("CRITICAL_FRACAS_OPEN", "blocking", "QA",
                               f"Quality_FRACAS_QA[{r.get('Ticket_ID', '?')}] Severity=Critical "
                               f"Ticket_Status={r.get('Ticket_Status')} RCA_Status={r.get('RCA_Status')}",
                               str(r.get("Ticket_ID", ""))))
    for comp, count in Counter(str(r.get("Component_Name", "") or "") for r in fracas).items():
        if comp and count >= 3:
            facts.append(_fact("RECURRING_FRACAS_FAILURE", "blocking", "QA",
                               f"Quality_FRACAS_QA Component_Name={comp} occurrences={count} (>=3)", comp))

    # --- Project-metadata indicators (with deterministic_checks fallback from PMO/QA sheets) ---
    det_checks = contract.get("deterministic_checks", {}) or {}

    def _indicator_num(meta_keys: list[str], det_key: str) -> tuple[float | None, str]:
        val = _num(_meta_get(metadata, meta_keys))
        if val is not None:
            return val, f"project_metadata.{meta_keys[0]}"
        val = _num(det_checks.get(det_key))
        if val is not None:
            return val, f"deterministic_checks.{det_key}"
        return None, ""

    def _indicator_str(meta_keys: list[str], det_key: str) -> tuple[str | None, str]:
        val = _meta_get(metadata, meta_keys)
        if val is not None and str(val).strip() != "":
            return str(val).strip(), f"project_metadata.{meta_keys[0]}"
        val = det_checks.get(det_key)
        if val is not None and str(val).strip() != "":
            return str(val).strip(), f"deterministic_checks.{det_key}"
        return None, ""

    qdays, qdays_src = _indicator_num(
        ["Quality_Table_Submitted_Days_Before_Gate", "Quality_Table_Submitted_Days_Before"],
        "quality_table_submitted_days_before_gate",
    )
    if qdays is not None and qdays < QUALITY_TABLE_LEAD_DAYS:
        facts.append(_fact("QUALITY_TABLE_LATE", "minor", "QA", f"{qdays_src}={int(qdays)} (<{QUALITY_TABLE_LEAD_DAYS})"))

    budget_var, bvar_src = _indicator_num(
        ["Budget_Variance_Pct", "Budget_Overrun_Pct"],
        "budget_variance_pct",
    )
    if budget_var is not None and budget_var > 5:
        facts.append(_fact("BUDGET_VARIANCE", "major", "PMO", f"{bvar_src}={budget_var} (>5%)"))
    elif budget_var is not None and budget_var > 2:
        facts.append(_fact("BUDGET_VARIANCE", "minor", "PMO", f"{bvar_src}={budget_var} (>2%)"))

    qm7, qm7_src = _indicator_num(
        ["Open_Overdue_QM7_Actions", "QM7_Open_Items"],
        "open_overdue_qm7_actions",
    )
    if qm7:
        facts.append(_fact("QM7_OVERDUE", "minor", "PMO", f"{qm7_src}={int(qm7)}"))

    ncrs, ncrs_src = _indicator_num(
        ["Open_Major_Critical_NCRs", "Open_Critical_NCRs"],
        "open_major_critical_ncrs",
    )
    if ncrs:
        facts.append(_fact("OPEN_MAJOR_NCR", "major", "QA", f"{ncrs_src}={int(ncrs)}"))

    waivers, waivers_src = _indicator_num(["Unapproved_Waivers"], "unapproved_waivers")
    if waivers:
        facts.append(_fact("UNAPPROVED_WAIVER", "major", "QA", f"{waivers_src}={int(waivers)}"))

    ppqa, ppqa_src = _indicator_str(["PPQA_Audit_Done"], "ppqa_audit_done")
    if ppqa is not None and ppqa.lower() == "no":
        facts.append(_fact("PPQA_NOT_DONE", "major", "QA", f"{ppqa_src}=No"))

    facts.sort(key=lambda f: -SEVERITY_RANK[f["severity"]])
    return facts


def decide_gate(contract: dict, parsed_results: dict[str, dict]) -> dict:
    """Deterministic gate decision from code-computed facts + LLM discipline verdicts."""
    facts = compute_deterministic_facts(contract)
    by_sev = {s: [f for f in facts if f["severity"] == s] for s in SEVERITY_RANK}
    fact_disciplines = {f["discipline"] for f in facts if f["discipline"]}

    evaluated = [a for a, p in parsed_results.items() if p.get("verdict") != "not_evaluated"]
    approved = [a for a in evaluated if parsed_results[a].get("verdict") == "pass"]
    rejected = []
    for agent in evaluated:
        p = parsed_results[agent]
        if p.get("verdict") == "pass":
            continue
        reasons = [f["description"] for f in p.get("findings", []) if f.get("description")]
        if p.get("parse_error"):
            reasons = [f"unparseable/insufficient agent output: {p['parse_error']}"] + reasons
        rejected.append({"agent": agent, "verdict": p.get("verdict", "unknown"),
                         "reasons": reasons or ["no findings supplied by agent"]})

    llm_only_fail = [a for a in evaluated
                     if parsed_results[a].get("verdict") == "fail" and a not in fact_disciplines]
    insufficient = [a for a in evaluated if parsed_results[a].get("verdict") in ("insufficient information", "unknown")]

    if by_sev["blocking"]:
        decision = "RED"
        basis = [f"BLOCKING [{f['category']}] {f['evidence']}" for f in by_sev["blocking"]]
    elif evaluated and len(insufficient) == len(evaluated) and not facts:
        decision = "INSUFFICIENT INFORMATION"
        basis = [f"All evaluated disciplines returned insufficient/unparseable output: {insufficient}"]
    elif facts or any(parsed_results[a].get("verdict") == "fail" for a in evaluated) or insufficient:
        decision = "ORANGE"
        basis = [f"{f['severity'].upper()} [{f['category']}] {f['evidence']}" for f in facts]
        basis += [f"LLM-only fail (no deterministic fact for {a}) -- requires human review" for a in llm_only_fail]
        basis += [f"Discipline {a} returned insufficient information" for a in insufficient]
    else:
        decision = "DARK GREEN"
        basis = ["No deterministic facts and all evaluated disciplines passed."]

    return {"final_decision": decision, "decision_source": "deterministic_code (npi_decision.py)",
            "decision_basis": basis, "deterministic_facts": facts,
            "fact_counts": {s: len(by_sev[s]) for s in by_sev},
            "approved_agents": approved, "rejected_agents": rejected,
            "llm_only_fail_agents": llm_only_fail, "insufficient_agents": insufficient}
