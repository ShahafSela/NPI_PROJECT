import json
import re
import tempfile
from pathlib import Path

import pandas as pd
import streamlit as st

from excel_adapter import parse_excel_to_npi_contract
from npi_decision import decide_gate
from npi_orchestrator import DISCIPLINE_AGENTS, run_gate_audit
from npi_tailoring import export_tailoring_plan_to_excel, invoke_tailoring_agent

REPO_ROOT = Path(__file__).resolve().parent
CENTRAL_GATES = [
    ("PDC", "Proposal Delivery Confirmation"),
    ("ERR", "Evaluation Readiness"),
    ("PDRR", "Preliminary Design Readiness"),
    ("CDRR", "Critical Design Readiness (internal)"),
    ("DDRR", "Detailed Design Readiness"),
    ("EMRR", "Engineering Model Readiness"),
    ("FMRR", "Flight Model Readiness"),
    ("TRR", "Test Readiness"),
    ("DCR", "Development Completion"),
    ("PRR", "Production Readiness"),
    ("SPR", "Serial Production Readiness"),
    ("ST", "Service Tag"),
    ("COD", "Completion of Delivery"),
    ("CSR", "Customer Service Readiness"),
]
GATE_NAME_RE = re.compile(r"_(PDC|ERR|PDRR|CDRR|DDRR|EMRR|FMRR|TRR|DCR|PRR|SPR|ST|COD|CSR)_")
GATE_ORDER = [g for g, _ in CENTRAL_GATES]

# Reference list of ALL possible gates (shown below the project roadmap, not in it)
ALL_GATE_REFERENCE = [
    ("PDC", "Proposal Delivery Confirmation", "אישור ההצעה — כניסה להתנעה (Initiation)"),
    ("ERR", "Evaluation Readiness Review", "מוכנות לאוולואציה — Tailoring, ‏PMP/SEMP, צוות IPT"),
    ("PDRR", "Preliminary Design Readiness", "מוכנות לתיכון מוקדם — ארכיטקטורה ראשונית, SRS/ICD ב־P"),
    ("CDRR", "Critical Design Readiness (internal)", "מוכנות לתיכון קריטי (פנימי) — תכן מפורט מתקדם, SDD"),
    ("DDRR", "Detailed Design Readiness", "מוכנות לתיכון מפורט — SRS סופי, SDP, תקציבי הנדסה מאוזנים"),
    ("EMRR", "Engineering Model Readiness", "מוכנות לשילובים ובניית דגם הנדסי (EM)"),
    ("FMRR", "Flight Model Readiness", "מוכנות לשילובים ובניית דגם מבצעי/טיסה (FM)"),
    ("TRR", "Test Readiness Review", "מוכנות לניסויים — STP, עקיבות דרישות־לניסוי, בטיחות, FRACAS"),
    ("DCR", "Development Completion", "סיום פיתוח — השלמת הכנות לייצור, תיק מוצר/ייצור"),
    ("PRR", "Production Readiness", "מוכנות לייצור ראש סדרה"),
    ("SPR", "Serial Production Readiness", "מוכנות לייצור המנה הסדרתית"),
    ("PA", "Proposal Approval (BTP, Ch.8)", "BTP: אישור הצעה — כניסה להתנעה"),
    ("PORR", "Planning & Organization Readiness (BTP)", "BTP: התארגנות לייצור — שלמות TDP, מוכנות ספקים וכלים"),
    ("FPRR", "First Production Readiness (BTP)", "BTP: מוכנות לייצור ראשון (מקביל PRR)"),
    ("ST", "Service Tag", "תג שמיש — מעבר לשירות לקוח"),
    ("COD", "Completion of Delivery", "השלמת מסירה — מעבר לתמיכת אחריות"),
    ("CSR", "Customer Service Readiness", "מוכנות לשירות לקוח / ליווי בתקופת האחריות"),
]


# ------------------------------------------------------------------ helpers
def format_verdict_for_clipboard(report: dict) -> str:
    """Formats the full verdict into clean, paste-ready plain text."""
    summary = report.get("summary", {})
    project_id = report.get("project_id", "N/A")
    gate = report.get("gate", "N/A")
    scope = summary.get("audit_scope", "N/A")
    decision = str(summary.get("final_decision", "UNKNOWN")).upper()
    evaluated = summary.get("evaluated_agents", report.get("evaluated_agents", []))
    approved = summary.get("approved_agents", [])
    rejected = summary.get("rejected_agents", [])

    lines = [
        "================ IAI NPI 5.04 GATE AUDIT VERDICT ================",
        f"Project: {project_id} | Gate: {gate}",
        f"Audit Scope: {scope}",
        f"Final Decision: {decision}",
    ]
    if summary.get("decision_source"):
        lines.append(f"Decision Source: {summary['decision_source']}")
    lines.append(f"Evaluated Agents: {', '.join(evaluated) if evaluated else 'None'}")
    lines.append(f"Approved Agents: {', '.join(approved) if approved else 'None'}")

    basis = summary.get("decision_basis") or []
    if basis:
        lines.append("\nDecision Basis (deterministic facts):")
        for b in basis:
            lines.append(f"  - {b}")

    if not rejected:
        lines.append("Non-Approving Agents: None (All evaluated disciplines passed)")
    else:
        lines.append("\nNon-Approving Agents & Rejection Reasons:")
        for item in rejected:
            agent = item.get("agent", "UNKNOWN")
            verdict = item.get("verdict", "fail")
            lines.append(f"- {agent} ({verdict}):")
            for r in item.get("reasons", []):
                lines.append(f"    * {r}")

    if summary.get("gater_rationale"):
        rat = summary["gater_rationale"]
        if isinstance(rat, dict) and rat.get("rationale"):
            lines.append(f"\nGATER Rationale: {rat['rationale']}")

    lines.append("=================================================================")
    return "\n".join(lines)


def render_copy_verdict_button(text_to_copy: str):
    """Native browser one-click Copy-to-Clipboard button."""
    escaped_json = json.dumps(text_to_copy)
    html_code = f"""
    <div style="margin: 8px 0;">
        <button id="copy-btn" onclick='
            navigator.clipboard.writeText({escaped_json}).then(() => {{
                const btn = document.getElementById("copy-btn");
                btn.innerText = "✅ Verdict Copied to Clipboard!";
                btn.style.backgroundColor = "#198754";
                setTimeout(() => {{
                    btn.innerText = "📋 Copy Full Verdict to Clipboard";
                    btn.style.backgroundColor = "#1f4e78";
                }}, 2500);
            }});
        ' style="
            background-color: #1f4e78;
            color: white;
            border: none;
            padding: 10px 18px;
            border-radius: 8px;
            font-family: sans-serif;
            font-size: 14px;
            font-weight: 600;
            cursor: pointer;
            box-shadow: 0 2px 4px rgba(0,0,0,0.15);
        ">
            📋 Copy Full Verdict to Clipboard
        </button>
    </div>
    """
    st.iframe(html_code, height=52)


def discover_projects() -> list[dict]:
    """Find project folders (any repo-root folder containing 05_gate_cases/)."""
    projects = []
    for folder in sorted(REPO_ROOT.iterdir(), key=lambda p: p.name.lower()):
        cases_dir = folder / "05_gate_cases"
        if not folder.is_dir() or not cases_dir.is_dir():
            continue
        case_files = sorted(cases_dir.glob("*.xlsx"))
        if not case_files:
            continue
        expected = {}
        exp_path = cases_dir / "expected_results.json"
        if exp_path.exists():
            try:
                expected = json.loads(exp_path.read_text(encoding="utf-8")).get("cases", {})
            except Exception:
                expected = {}
        project_id = folder.name
        exp_file = cases_dir / "expected_results.json"
        if exp_path.exists():
            try:
                project_id = json.loads(exp_path.read_text(encoding="utf-8")).get("project_id", folder.name)
            except Exception:
                pass
        projects.append({
            "folder": folder,
            "cases_dir": cases_dir,
            "case_files": case_files,
            "expected": expected,
            "project_id": project_id,
            "label": f"{project_id} — {folder.name}",
        })
    return projects


def gate_of_case(path: Path, expected: dict) -> str | None:
    entry = expected.get(path.name) or {}
    gate = str(entry.get("gate", "")).split("(")[0].strip().upper()
    if gate in {g for g, _ in CENTRAL_GATES}:
        return gate
    m = GATE_NAME_RE.search(path.name)
    return m.group(1) if m else None


def roadmap_gates(project: dict) -> list[tuple[str, str]]:
    """Gate universe: tailoring matrix CSV if present, else central gates —
    always UNIONED with any gate that has a case file (e.g. CDRR), in lifecycle order."""
    gate_labels = dict(CENTRAL_GATES)
    csv_path = project["folder"] / "data" / "tailoring_gates_matrix.csv"
    ordered: list[str] = []
    if csv_path.exists():
        try:
            df = pd.read_csv(csv_path)
            for _, row in df.iterrows():
                g = str(row.get("Gate", "")).strip().upper()
                if g and g not in ordered:
                    ordered.append(g)
        except Exception:
            ordered = []
    if not ordered:
        ordered = [g for g, _ in CENTRAL_GATES]
    # Union: include every gate present in case files, in lifecycle order.
    for cf in project["case_files"]:
        g = gate_of_case(cf, project["expected"])
        if g and g not in ordered:
            ordered.append(g)
    ordered.sort(key=lambda g: GATE_ORDER.index(g) if g in GATE_ORDER else len(GATE_ORDER))
    return [(g, gate_labels.get(g, g)) for g in ordered]


def deliverables_for_file(path: Path, gate: str) -> list[dict]:
    try:
        contract = parse_excel_to_npi_contract(str(path), gate_name=gate)
    except Exception:
        return []
    rows = contract.get("deliverables", []) or []
    has_gate = any(str(r.get("Gate", "")).strip() for r in rows)
    if has_gate:
        rows = [r for r in rows if str(r.get("Gate", "")).strip().upper() == gate.upper()]
    keep = ["Artifact_ID", "Artifact_Name", "Discipline", "Mandatory_Type", "Classification",
            "Release_Level", "Required_Level", "Artifact_Status", "Status", "CM_Released",
            "Peer_Review_Done", "Open_Review_Comments"]
    return [{k: r.get(k, "") for k in keep if k in r} for r in rows]


def evaluate_deterministic(path: Path, gate: str) -> dict:
    """Offline deterministic evaluation (no LLM): facts + decision from code only."""
    contract = parse_excel_to_npi_contract(str(path), gate_name=gate)
    decision = decide_gate(contract, {})
    return {"contract": contract, "decision": decision}


def seq_decision_category(report: dict) -> str:
    """GREEN | ORANGE | RED | OTHER from a run_gate_audit report summary."""
    d = str((report.get("summary") or {}).get("final_decision", "")).upper()
    if "GREEN" in d:
        return "GREEN"
    if "ORANGE" in d or "AMBER" in d or "YELLOW" in d:
        return "ORANGE"
    if "RED" in d:
        return "RED"
    return "OTHER"


def seq_process_current(seq: dict, gate: str, path: Path) -> None:
    """Run one gate file through Foundry agents and park it as awaiting review."""
    report = run_gate_audit(str(path), gate_name=gate)
    seq["results"][path.name] = report
    seq["current"] = {"gate": gate, "file": path.name, "path": str(path)}
    seq["attempts"][path.name] = seq["attempts"].get(path.name, 0) + 1


def seq_advance(seq: dict) -> None:
    """Move past the current gate and process the next file in the queue (or finish)."""
    seq["pos"] += 1
    seq["current"] = None
    if seq["pos"] < len(seq["queue"]):
        gate, path = seq["queue"][seq["pos"]]
        seq_process_current(seq, gate, path)
    else:
        seq["done"] = True


def status_badge(status: str | None) -> str:
    s = (status or "").upper()
    if "RED" in s:
        return "🔴 RED"
    if "ORANGE" in s or "AMBER" in s:
        return "🟠 ORANGE"
    if "GREEN" in s:
        return "🟢 DARK GREEN"
    if "INSUFFICIENT" in s:
        return "⚪ INSUFFICIENT INFORMATION"
    return "⚪ " + (s or "NO DATA")


# ------------------------------------------------------------------ page setup
st.set_page_config(page_title="IAI NPI 5.04 AI Gate & Tailoring System", page_icon="✈️", layout="wide")

st.markdown(
    """
    <style>
    .verdict-box { padding: 20px; border-radius: 12px; text-align: center; font-size: 26px; font-weight: 800; letter-spacing: 1px; margin-bottom: 16px; }
    .verdict-green { background-color: #0b5328; color: #ffffff; border: 2px solid #198754; }
    .verdict-orange { background-color: #b45309; color: #ffffff; border: 2px solid #f59e0b; }
    .verdict-red { background-color: #991b1b; color: #ffffff; border: 2px solid #ef4444; }
    .verdict-neutral { background-color: #334155; color: #ffffff; border: 2px solid #64748b; }
    </style>
    """,
    unsafe_allow_html=True,
)

st.title("✈️ IAI NPI 5.04 — Multi-Agent Gate Audit & Tailoring Platform")
st.caption("Automated Gate Readiness Review & Project Tailoring powered by Microsoft Foundry Agents (NPI Guide 800.01.02 v5.04) • Deterministic decision layer (Code → LLM → Code)")

projects = discover_projects()
project_labels = [p["label"] for p in projects]

with st.sidebar:
    st.header("📁 Project Selection")
    if projects:
        selected_label = st.selectbox("Select project folder", options=project_labels, index=0)
        project = next(p for p in projects if p["label"] == selected_label)
        st.caption(f"**{project['project_id']}**\n\n`{project['folder']}`")
        st.caption(f"Gate case files: **{len(project['case_files'])}**")
    else:
        project = None
        st.warning("No project folders with 05_gate_cases/ found in repo root. Upload mode still available in the Gate Audit tab.")
    st.divider()
    st.caption("Architecture: deterministic facts & decision in code (`npi_decision.py`) → discipline agents provide judgement → GATER provides rationale only.")

tab_roadmap, tab_audit, tab_tailoring = st.tabs([
    "🗺️ Project Roadmap (Full NPI Process)",
    "🚦 Gate Audit (Single Gate / Any Input)",
    "🛠️ NPI Tailoring Generator (Planning Mode)",
])

# =============================================================================
# TAB 1: PROJECT ROADMAP
# =============================================================================
with tab_roadmap:
    if project is None:
        st.info("No project selected/found. Pick a project in the sidebar or use the Gate Audit tab with an uploaded file.")
    else:
        # Relevant gates for THIS project = gates that have case files in its
        # test suite (dynamic per project). Fallback: tailored gate universe.
        case_files_by_gate: dict[str, list[Path]] = {}
        for cf in project["case_files"]:
            if cf.name.startswith("6_"):
                continue
            g = gate_of_case(cf, project["expected"])
            if g:
                case_files_by_gate.setdefault(g, []).append(cf)
        case_by_gate = {g: files[0] for g, files in case_files_by_gate.items()}
        if case_files_by_gate:
            _labels = dict(CENTRAL_GATES)
            gates = [(g, _labels.get(g, g)) for g in sorted(
                case_files_by_gate, key=lambda x: GATE_ORDER.index(x) if x in GATE_ORDER else 99)]
        else:
            gates = roadmap_gates(project)

        pid = project["project_id"]
        det_key = f"roadmap_det_{pid}"
        foundry_key = f"roadmap_foundry_{pid}"
        st.subheader(f"🗺️ NPI Roadmap — {pid}")
        st.caption("Approval status per gate from deterministic facts (instant, offline) and/or full Foundry agent runs. Expand a gate to see its deliverables (תוצרים).")

        c1, c2, c3 = st.columns(3)
        c1.metric("Project", pid)
        c2.metric("Relevant gates (this project)", len(gates))
        c3.metric("Gate case files", sum(len(v) for v in case_files_by_gate.values()))

        btn_col1, btn_col2 = st.columns(2)
        if btn_col1.button("⚡ Run Deterministic Roadmap (no LLM, instant)", use_container_width=True):
            results = {}
            for gate, cf in [(g, f) for g, files in case_files_by_gate.items() for f in files]:
                if cf is None:
                    continue
                try:
                    results[cf.name] = evaluate_deterministic(cf, gate)
                except Exception as e:
                    results[cf.name] = {"error": str(e)}
            st.session_state[det_key] = results
        seq_key = f"seq_{pid}"
        if btn_col2.button("🚀 Run Full Foundry Process (sequential — gate by gate, approval required)", use_container_width=True):
            queue = [(g, f) for g in sorted(case_files_by_gate, key=lambda x: GATE_ORDER.index(x) if x in GATE_ORDER else 99)
                     for f in sorted(case_files_by_gate[g], key=lambda p: p.name)]
            seq = {"queue": queue, "pos": -1, "current": None, "results": {},
                   "attempts": {}, "overrides": [], "done": False, "started": True}
            st.session_state[seq_key] = seq
            if queue:
                seq["pos"] = 0
                _g, _f = queue[0]
                with st.spinner(f"Running Foundry agents for gate **{_g}** ({_f.name})..."):
                    try:
                        seq_process_current(seq, _g, _f)
                    except Exception as e:
                        seq["current"] = {"gate": _g, "file": _f.name, "path": str(_f), "error": str(e)}
            else:
                seq["done"] = True

        det_results = st.session_state.get(det_key, {})
        seq = st.session_state.get(seq_key) or {}
        foundry_results = {**(st.session_state.get(foundry_key, {})), **seq.get("results", {})}

        def _worst(statuses: list[str | None]) -> str | None:
            rank = {"RED": 3, "ORANGE": 2, "AMBER": 2, "DARK GREEN": 1, "GREEN": 1,
                    "INSUFFICIENT INFORMATION": 0}
            vals = [s for s in statuses if s]
            return max(vals, key=lambda s: rank.get(str(s).upper(), 0)) if vals else None

        roadmap_rows = []
        for gate, label in gates:
            files = case_files_by_gate.get(gate, [])
            det_status = _worst([(det_results.get(f.name) or {}).get("decision", {}).get("final_decision")
                                 for f in files])
            foundry_status = _worst([(foundry_results.get(f.name) or {}).get("summary", {}).get("final_decision")
                                     for f in files])
            shown = foundry_status or det_status
            if shown is None and seq.get("started") and not seq.get("done"):
                shown_label = "⏳ Pending in queue"
            elif shown is None:
                shown_label = "⚪ Not evaluated"
            else:
                shown_label = status_badge(shown)
            if seq.get("current") and seq["current"].get("gate") == gate:
                shown_label += " · 🔍 awaiting your approval"
            roadmap_rows.append({
                "Gate": gate,
                "Stage": label,
                "Approval Status": shown_label,
                "Deterministic": status_badge(det_status) if det_status else "— not run —",
                "Foundry Agents": status_badge(foundry_status) if foundry_status else "— not run —",
                "Case Files": len(files),
            })
        st.dataframe(pd.DataFrame(roadmap_rows), use_container_width=True, hide_index=True)

        # --- Sequential gate-by-gate review panel (stops after every gate) ---
        if seq.get("started"):
            if st.button("↺ Reset sequential Foundry process"):
                st.session_state[seq_key] = {"started": False, "results": {}, "current": None, "done": False,
                                              "queue": [], "pos": -1, "attempts": {}, "overrides": []}
                seq = st.session_state[seq_key]
        if seq.get("done"):
            st.success(f"🏁 Full Foundry process completed for **{pid}** — all queued gates processed "
                       f"({len(seq.get('results', {}))} file(s))."
                       + (f" Human overrides recorded: {len(seq.get('overrides', []))}." if seq.get("overrides") else ""))
            for ov in seq.get("overrides", []):
                st.warning(f"_override_: continued past **{ov['gate']}** (`{ov['file']}`) despite {ov['decision']} by human decision.")
        if seq.get("current"):
            cur = seq["current"]
            gate_cur, fname_cur = cur["gate"], cur["file"]
            report_cur = seq["results"].get(fname_cur) or {}
            summary_cur = report_cur.get("summary", {}) if isinstance(report_cur, dict) else {}
            cat = seq_decision_category(report_cur) if report_cur else "OTHER"
            decision_cur = str(summary_cur.get("final_decision", "UNKNOWN")).upper()
            st.markdown("---")
            st.subheader(f"🔍 Gate Review Stopped — **{gate_cur}** · `{fname_cur}`")
            if cat == "GREEN":
                css_class, icon = "verdict-green", "🟢"
            elif cat == "ORANGE":
                css_class, icon = "verdict-orange", "🟠"
            elif cat == "RED":
                css_class, icon = "verdict-red", "🔴"
            else:
                css_class, icon = "verdict-neutral", "⚪"
            st.markdown(f'<div class="verdict-box {css_class}">{icon} {gate_cur}: {decision_cur}</div>', unsafe_allow_html=True)
            if cur.get("error"):
                st.error(f"Processing error: {cur['error']}")
            if summary_cur.get("decision_source"):
                st.caption(f"Decision source: `{summary_cur['decision_source']}` (deterministic code; GATER rationale only)")

            _c1, _c2, _c3 = st.columns(3)
            _c1.metric("Participating agents", ", ".join(summary_cur.get("evaluated_agents", report_cur.get("evaluated_agents", []))) or "—")
            _c2.metric("Approved agents", ", ".join(summary_cur.get("approved_agents", [])) or "—")
            _c3.metric("Non-approving", len(summary_cur.get("rejected_agents", [])))

            if summary_cur.get("gater_rationale") and isinstance(summary_cur["gater_rationale"], dict):
                rat = summary_cur["gater_rationale"]
                if rat.get("rationale"):
                    st.markdown(f"**🗣️ GATER Rationale:** {rat['rationale']}")
                for kr in rat.get("key_risks") or []:
                    st.markdown(f"- ⚠️ Risk: {kr}")
                for qa_item in rat.get("qm7_actions") or []:
                    st.markdown(f"- 📋 QM7: {qa_item}")

            st.markdown("**🧮 Decision Basis / Facts (הפערים המפורטים):**")
            for b in (summary_cur.get("decision_basis") or [])[:12]:
                st.markdown(f"- {b}")
            _facts = summary_cur.get("deterministic_facts") or []
            if _facts:
                st.dataframe(pd.DataFrame(_facts), use_container_width=True, hide_index=True)

            _rejected = summary_cur.get("rejected_agents") or []
            if _rejected:
                st.markdown("**❌ Non-Approving Agents & Reasons (פירוט לפי סוכן):**")
                for item in _rejected:
                    with st.container(border=True):
                        st.markdown(f"**{item.get('agent', '?')}** — `{item.get('verdict', 'fail')}`")
                        for r in item.get("reasons", []):
                            st.markdown(f"- {r}")

            st.markdown("**▶️ Next Step (נדרש אישורך):**")
            _next = seq["queue"][seq["pos"] + 1] if seq.get("queue") and seq["pos"] + 1 < len(seq["queue"]) else None
            _next_label = f"next: {_next[0]} (`{_next[1].name}`)" if _next else "finish process"
            if cat == "GREEN":
                st.success("Green — the gate passed. You may approve continuation to the next gate.")
                if st.button(f"✅ Approve & Continue ({_next_label})", type="primary", key=f"seq_continue_{pid}_{fname_cur}"):
                    with st.spinner("Processing next gate..."):
                        seq_advance(seq)
            elif cat == "ORANGE":
                st.warning("Orange — continuation is BLOCKED until you either (a) upload corrected deliverables for this gate and re-process, "
                           "or (b) explicitly override with a conscious human decision.")
                _attempt = seq["attempts"].get(fname_cur, 0)
                fixed_file = st.file_uploader("Upload corrected deliverables file for this gate (.xlsx)",
                                              type=["xlsx", "xls"], key=f"corrected_{pid}_{fname_cur}_{_attempt}")
                if fixed_file is not None and st.button("🔄 Re-process corrected input", key=f"seq_reprocess_{pid}_{fname_cur}_{_attempt}"):
                    with tempfile.NamedTemporaryFile(delete=False, suffix=Path(fixed_file.name).suffix) as _tmp:
                        _tmp.write(fixed_file.getvalue())
                        _tmp_path = _tmp.name
                    with st.spinner(f"Re-processing corrected input for gate **{gate_cur}**..."):
                        try:
                            seq["results"][fname_cur] = run_gate_audit(_tmp_path, gate_name=gate_cur)
                        except Exception as _e:
                            st.error(f"Re-processing failed: {_e}")
                        seq["attempts"][fname_cur] = _attempt + 1
                _override_ok = st.checkbox("I consciously approve continuation despite the ORANGE status (human decision)",
                                           key=f"override_{pid}_{fname_cur}")
                if st.button(f"⚠️ Continue anyway — human override ({_next_label})", disabled=not _override_ok,
                             key=f"seq_override_{pid}_{fname_cur}"):
                    seq["overrides"].append({"gate": gate_cur, "file": fname_cur, "decision": decision_cur})
                    with st.spinner("Processing next gate..."):
                        seq_advance(seq)
            else:
                st.error("Red / blocked — you cannot continue to the next gate. Upload a corrected deliverables file for this gate and re-process it; "
                         "continuation unlocks only when the gate turns GREEN (human override is not available for RED).")
                _attempt = seq["attempts"].get(fname_cur, 0)
                fixed_file = st.file_uploader("Upload corrected deliverables file for this gate (.xlsx)",
                                              type=["xlsx", "xls"], key=f"corrected_{pid}_{fname_cur}_{_attempt}")
                if fixed_file is not None and st.button("🔄 Re-process corrected input", key=f"seq_reprocess_{pid}_{fname_cur}_{_attempt}"):
                    with tempfile.NamedTemporaryFile(delete=False, suffix=Path(fixed_file.name).suffix) as _tmp:
                        _tmp.write(fixed_file.getvalue())
                        _tmp_path = _tmp.name
                    with st.spinner(f"Re-processing corrected input for gate **{gate_cur}**..."):
                        try:
                            seq["results"][fname_cur] = run_gate_audit(_tmp_path, gate_name=gate_cur)
                        except Exception as _e:
                            st.error(f"Re-processing failed: {_e}")
                        seq["attempts"][fname_cur] = _attempt + 1

        st.markdown("### 📦 Deliverables & Evaluation per Gate (תוצרים)")
        for gate, label in gates:
            files = case_files_by_gate.get(gate, [])
            with st.expander(f"**{gate}** — {label}" + (f" · {len(files)} case file(s)" if files else " · no case file"), expanded=False):
                if not files:
                    st.info("No Excel case file for this gate in the project test suite.")
                    continue
                for cf in files:
                    st.markdown(f"#### `{cf.name}`")
                    delivs = deliverables_for_file(cf, gate)
                    if delivs:
                        st.dataframe(pd.DataFrame(delivs), use_container_width=True, hide_index=True)
                    else:
                        st.caption("No deliverable rows parsed for this gate.")
                    fres = foundry_results.get(cf.name) or {}
                    dres = det_results.get(cf.name) or {}
                    if "summary" in fres:
                        st.markdown(f"**Foundry decision:** {status_badge(fres['summary'].get('final_decision'))}")
                        for b in (fres["summary"].get("decision_basis") or [])[:8]:
                            st.markdown(f"- {b}")
                    if "decision" in dres:
                        st.markdown(f"**Deterministic decision:** {status_badge(dres['decision']['final_decision'])} "
                                    f"(blocking={dres['decision']['fact_counts']['blocking']}, "
                                    f"major={dres['decision']['fact_counts']['major']}, minor={dres['decision']['fact_counts']['minor']})")
                        facts_df = pd.DataFrame(dres["decision"]["deterministic_facts"])
                        if not facts_df.empty:
                            st.dataframe(facts_df, use_container_width=True, hide_index=True)
                    if not fres and not dres:
                        st.caption("Run ⚡ Deterministic Roadmap or 🚀 Full Foundry Process above to evaluate this gate.")

        # Reference only: ALL possible gates with explanations (not part of this project's roadmap)
        st.divider()
        st.markdown("### 📚 Reference — All Possible Gates (ייחוס בלבד, לא במפת הפרויקט בהכרח)")
        st.caption("רשימת כל השערים האפשריים במדריך NPI 5.04 (תהליך מרכזי + שערי BTP מפרק 8). הסימון ✓ מציין שערים שמופיעים במפת הפרויקט הנבחר.")
        relevant = {g for g, _ in gates}
        ref_rows = [{
            "Gate": g,
            "Stage": name,
            "Description": desc,
            "In This Project's Roadmap": "✓ yes" if g in relevant else "— no",
        } for g, name, desc in ALL_GATE_REFERENCE]
        st.dataframe(pd.DataFrame(ref_rows), use_container_width=True, hide_index=True)

# =============================================================================
# TAB 2: SINGLE-GATE AUDIT (any input, selectable agents)
# =============================================================================
with tab_audit:
    col_left, col_right = st.columns([1, 2], gap="large")

    with col_left:
        st.subheader("1. Audit Configuration")
        source_mode = st.radio("Input Source", options=["Project case file", "Upload Excel file"],
                               disabled=project is None)
        uploaded_file = None
        selected_case: Path | None = None
        case_gate_default = "DDRR"

        if source_mode == "Project case file" and project is not None:
            gate_case_files = [f for f in project["case_files"] if not f.name.startswith("6_")]
            if gate_case_files:
                selected_case = st.selectbox(
                    "Project case file",
                    options=gate_case_files,
                    format_func=lambda p: f"{p.name}  ({gate_of_case(p, project['expected']) or 'gate?'})",
                    key="case_file_picker",
                )
                case_gate_default = gate_of_case(selected_case, project["expected"]) or "DDRR"
            else:
                st.warning("No gate case files in this project.")
        else:
            uploaded_file = st.file_uploader("Upload NPI Project Excel File (.xlsx / .xls)", type=["xlsx", "xls"])

        gate_options = [g for g, _ in CENTRAL_GATES]
        default_idx = gate_options.index(case_gate_default) if case_gate_default in gate_options else 3
        target_gate = st.selectbox("Select Target Gate", options=gate_options, index=default_idx)

        filter_mode = st.radio(
            "Agent Execution Scope",
            options=["Automatic Gate-Aware Routing (NPI 5.04 Matrix)", "Custom Agent Selection (User-Filtered)"],
        )
        selected_agents = None
        if filter_mode == "Custom Agent Selection (User-Filtered)":
            selected_agents = st.multiselect(
                "Choose Discipline Agents to Run",
                options=DISCIPLINE_AGENTS,
                default=["SE", "ENG"],
            )

        has_input = (selected_case is not None) if source_mode == "Project case file" else (uploaded_file is not None)
        run_audit_btn = st.button("🚀 Run Gate Audit (Foundry agents + deterministic decision)",
                                  type="primary", use_container_width=True, disabled=not has_input)

    with col_right:
        if not has_input:
            st.info("👈 Choose a project case file (sidebar project) or upload an Excel workbook, then click **Run Gate Audit**.")
        else:
            if source_mode == "Project case file":
                input_path = str(selected_case)
                tmp_excel_path = input_path
            else:
                with tempfile.NamedTemporaryFile(delete=False, suffix=Path(uploaded_file.name).suffix) as tmp:
                    tmp.write(uploaded_file.getvalue())
                    tmp_excel_path = tmp.name

            with st.expander("📄 Preview Parsed Excel Contract & Deterministic Checks", expanded=not run_audit_btn):
                try:
                    preview_contract = parse_excel_to_npi_contract(tmp_excel_path, gate_name=target_gate)
                    m1, m2, m3 = st.columns(3)
                    m1.metric("Project ID", preview_contract["project_metadata"].get("Project_ID", "N/A"))
                    m2.metric("Sheets Found", len(preview_contract["available_sheets"]))
                    m3.metric("Total Deliverables Rows", len(preview_contract["deliverables"]))
                    det_checks = preview_contract.get("deterministic_checks", {})
                    if det_checks:
                        st.markdown("**Deterministic Facts (code-computed):**")
                        st.json(det_checks)
                except Exception as parse_err:
                    st.error(f"Failed to parse Excel file: {parse_err}")

            if run_audit_btn:
                if filter_mode == "Custom Agent Selection (User-Filtered)" and not selected_agents:
                    st.warning("Please select at least one discipline agent to run.")
                else:
                    with st.spinner(f"Running Foundry agents for gate **{target_gate}**... (decision computed deterministically in code)"):
                        try:
                            report = run_gate_audit(
                                tmp_excel_path,
                                gate_name=target_gate,
                                selected_agents=selected_agents,
                            )
                            st.session_state["last_audit_report"] = report
                        except Exception as audit_err:
                            st.error(f"Audit execution failed: {audit_err}")

            if "last_audit_report" in st.session_state:
                report = st.session_state["last_audit_report"]
                summary = report.get("summary", {})
                decision = str(summary.get("final_decision", "UNKNOWN")).upper()

                st.subheader("2. Final Gate Decision (deterministic, Code → LLM → Code)")
                if "GREEN" in decision:
                    css_class, icon = "verdict-green", "🟢"
                elif "ORANGE" in decision or "AMBER" in decision or "YELLOW" in decision:
                    css_class, icon = "verdict-orange", "🟠"
                elif "RED" in decision:
                    css_class, icon = "verdict-red", "🔴"
                else:
                    css_class, icon = "verdict-neutral", "⚪"

                st.markdown(f'<div class="verdict-box {css_class}">{icon} FINAL DECISION: {decision}</div>', unsafe_allow_html=True)
                if summary.get("decision_source"):
                    st.caption(f"Decision source: `{summary['decision_source']}` · GATER agent provides rationale only and cannot override this decision.")

                verdict_text = format_verdict_for_clipboard(report)
                render_copy_verdict_button(verdict_text)
                with st.expander("📝 View Copyable Text Summary"):
                    st.code(verdict_text, language="text")

                c1, c2, c3 = st.columns(3)
                c1.metric("Project", report.get("project_id", "N/A"))
                c2.metric("Gate", report.get("gate", "N/A"))
                c3.metric("Scope", summary.get("audit_scope", "N/A"))

                evaluated = summary.get("evaluated_agents", report.get("evaluated_agents", []))
                approved = summary.get("approved_agents", [])
                rejected = summary.get("rejected_agents", [])

                basis = summary.get("decision_basis") or []
                if basis:
                    with st.expander("🧮 Deterministic Decision Basis & Facts", expanded=True):
                        for b in basis:
                            st.markdown(f"- {b}")
                        facts = summary.get("deterministic_facts") or []
                        if facts:
                            st.dataframe(pd.DataFrame(facts), use_container_width=True, hide_index=True)

                st.markdown(f"**Evaluated Agents:** `{', '.join(evaluated) if evaluated else 'None'}`")
                st.markdown(f"**Approved Agents:** `{', '.join(approved) if approved else 'None'}`")

                if not rejected:
                    st.success("✅ All evaluated discipline agents passed with zero blocking issues!")
                else:
                    st.error("❌ Non-Approving Agents & Rejection Reasons:")
                    for item in rejected:
                        agent = item.get("agent", "UNKNOWN")
                        verdict = item.get("verdict", "fail")
                        reasons = item.get("reasons", [])
                        with st.container(border=True):
                            st.markdown(f"**{agent}** — Verdict: `{verdict}`")
                            for r in reasons:
                                st.markdown(f"- {r}")

                if summary.get("llm_only_fail_agents"):
                    st.warning(f"LLM-only failures (no deterministic fact — human review advised): {summary['llm_only_fail_agents']}")

                if summary.get("gater_rationale"):
                    with st.expander("🗣️ GATER Rationale (LLM narration; decision fixed by code)"):
                        st.json(summary["gater_rationale"])

                with st.expander("🔍 Inspect Parsed Discipline Outputs"):
                    st.json(report.get("parsed_discipline_outputs", {}))
                with st.expander("🔍 Inspect Raw Discipline Agent Outputs"):
                    st.json(report.get("discipline_outputs", {}))

                st.download_button(
                    label="⬇️ Download Full Audit Report (JSON)",
                    data=json.dumps(report, indent=2, ensure_ascii=False, default=str),
                    file_name=f"{report.get('project_id', 'NPI')}_{report.get('gate', 'GATE')}_Audit_Report.json",
                    mime="application/json",
                )

# =============================================================================
# TAB 3: TAILORING GENERATOR (Planning Mode)
# =============================================================================
with tab_tailoring:
    st.subheader("Generate Project-Specific NPI 5.04 Tailoring Plan")
    st.write("Configure your project parameters below. The Foundry `TAILORING` agent will determine applicable gates (Guide Table 2; BTP projects start from the Chapter 8 baseline and adapt it to scope/risk) and generate a ready-to-use Excel checklist.")

    with st.form("tailoring_form"):
        t_col1, t_col2 = st.columns(2)
        with t_col1:
            t_project_id = st.text_input("Project ID", value="PRJ-2026-NEW-01")
            t_lifecycle = st.selectbox(
                "Lifecycle / Project Type",
                options=["Full Development", "Software-Intensive Upgrade", "COTS Integration",
                         "Rapid Prototype", "Build-to-Print / Serial Production"],
            )
            t_budget = st.number_input("Estimated Budget (USD)", min_value=0, value=1200000, step=50000)
        with t_col2:
            t_sw_hours = st.number_input("Estimated Software Work Hours", min_value=0, value=2400, step=100)
            t_has_hw = st.selectbox("Includes Custom Hardware / Manufacturing?", options=["Yes", "No"])
            t_risk = st.selectbox("Overall Project Risk Level", options=["Low", "Medium", "High"], index=1)

        t_scope = st.text_input(
            "Project Scope & Engineering Context (discipline, delta-design, production context)",
            placeholder="e.g., Airborne radar signal processing upgrade on existing qualified hardware; no mechanical fabrication required.",
        )

        generate_plan_btn = st.form_submit_button("✨ Generate NPI Tailoring Plan", type="primary")

    if generate_plan_btn:
        profile = {
            "Project_ID": t_project_id.strip() or "PRJ-2026-NEW-01",
            "Lifecycle_Model": t_lifecycle,
            "Scope_Description": t_scope.strip() or "Standard engineering project per lifecycle model.",
            "Budget_USD": float(t_budget),
            "SW_Work_Hours": float(t_sw_hours),
            "Includes_Hardware_Manufacturing": t_has_hw,
            "Risk_Level": t_risk,
        }
        with st.spinner("Consulting Foundry TAILORING agent per IAI NPI 5.04..."):
            try:
                plan_json = invoke_tailoring_agent(profile)
                excel_path = export_tailoring_plan_to_excel(profile, plan_json)
                st.session_state["tailoring_result"] = {
                    "plan_json": plan_json,
                    "excel_path": str(excel_path),
                    "file_name": excel_path.name,
                }
            except Exception as e:
                st.error(f"Tailoring generation failed: {e}")

    if "tailoring_result" in st.session_state:
        res = st.session_state["tailoring_result"]
        plan_json = res["plan_json"]

        st.success("✅ Tailoring Plan Generated Successfully!")
        st.markdown(f"**Executive Tailoring Rationale:** {plan_json.get('tailoring_summary', '')}")
        if plan_json.get("conditional_triggers"):
            st.markdown(f"**Conditional Triggers:** `{plan_json['conditional_triggers']}`")
        if plan_json.get("waivers_requested"):
            st.markdown(f"**Waivers Requested:** `{plan_json['waivers_requested']}`")

        st.markdown("### Applicable Gates Plan")
        gates_df = pd.DataFrame(plan_json.get("applicable_gates", []))
        st.dataframe(gates_df, use_container_width=True)

        st.markdown("### Planned Deliverables Checklist")
        deliv_df = pd.DataFrame(plan_json.get("deliverables_plan", []))
        st.dataframe(deliv_df, use_container_width=True)

        with open(res["excel_path"], "rb") as f:
            excel_bytes = f.read()

        st.download_button(
            label=f"⬇️ Download Tailoring Plan Excel ({res['file_name']})",
            data=excel_bytes,
            file_name=res["file_name"],
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            type="primary",
        )
