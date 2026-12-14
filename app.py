import io
import json
import tempfile
from pathlib import Path
import pandas as pd
import streamlit as st


from excel_adapter import parse_excel_to_npi_contract
from npi_orchestrator import DISCIPLINE_AGENTS, run_gate_audit
from npi_tailoring import invoke_tailoring_agent, export_tailoring_plan_to_excel

def format_verdict_for_clipboard(report: dict) -> str:
    """Formats the full Gater verdict into clean, paste-ready plain text."""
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
        f"Evaluated Agents: {', '.join(evaluated) if evaluated else 'None'}",
        f"Approved Agents: {', '.join(approved) if approved else 'None'}",
    ]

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

    lines.append("=================================================================")
    return "\n".join(lines)


def render_copy_verdict_button(text_to_copy: str):
    """Renders a native browser one-click Copy-to-Clipboard button in Streamlit."""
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

st.set_page_config(
    page_title="IAI NPI 5.04 AI Gate & Tailoring System",
    page_icon="✈️",
    layout="wide",
)

# Custom CSS for Traffic-Light Badges & Clean Cards
st.markdown(
    """
    <style>
    .verdict-box {
        padding: 20px;
        border-radius: 12px;
        text-align: center;
        font-size: 26px;
        font-weight: 800;
        letter-spacing: 1px;
        margin-bottom: 16px;
    }
    .verdict-green { background-color: #0b5328; color: #ffffff; border: 2px solid #198754; }
    .verdict-orange { background-color: #b45309; color: #ffffff; border: 2px solid #f59e0b; }
    .verdict-red { background-color: #991b1b; color: #ffffff; border: 2px solid #ef4444; }
    .verdict-neutral { background-color: #334155; color: #ffffff; border: 2px solid #64748b; }
    </style>
    """,
    unsafe_allow_html=True,
)

st.title("✈️ IAI NPI 5.04 — Multi-Agent Gate Audit & Tailoring Platform")
st.caption("Automated Gate Readiness Review & Project Tailoring powered by Microsoft Foundry Agents (NPI Guide 800.01.02 v5.04)")

tab_audit, tab_tailoring = st.tabs([
    "🚦 Gate Readiness Audit (Review Mode)",
    "🛠️ NPI Tailoring Generator (Planning Mode)",
])

# ==============================================================================
# TAB 1: GATE READINESS AUDIT (REVIEW MODE)
# ==============================================================================
with tab_audit:
    col_left, col_right = st.columns([1, 2], gap="large")

    with col_left:
        st.subheader("1. Audit Configuration")
        uploaded_file = st.file_uploader(
            "Upload NPI Project Excel File (.xlsx / .xls)",
            type=["xlsx", "xls"],
        )

        target_gate = st.selectbox(
            "Select Target Gate",
            options=["SRR", "PDRR", "CDRR", "DDRR", "TRR", "PRR"],
            index=3,  # Default: DDRR
        )

        filter_mode = st.radio(
            "Agent Execution Scope",
            options=[
                "Automatic Gate-Aware Routing (NPI 5.04 Matrix)",
                "Custom Agent Selection (User-Filtered)",
            ],
        )

        selected_agents = None
        if filter_mode == "Custom Agent Selection (User-Filtered)":
            selected_agents = st.multiselect(
                "Choose Discipline Agents to Run",
                options=DISCIPLINE_AGENTS,
                default=["SE", "ENG"],
            )

        run_audit_btn = st.button(
            "🚀 Run Gate Audit",
            type="primary",
            use_container_width=True,
            disabled=(uploaded_file is None),
        )

    with col_right:
        if uploaded_file is None:
            st.info("👈 Upload an NPI Excel workbook on the left and click **Run Gate Audit** to start.")
        else:
            # Save uploaded file temporarily for parsing & orchestration
            with tempfile.NamedTemporaryFile(delete=False, suffix=Path(uploaded_file.name).suffix) as tmp:
                tmp.write(uploaded_file.getvalue())
                tmp_excel_path = tmp.name

            # Preview parsed Excel contract before running agents
            with st.expander("📄 Preview Parsed Excel Contract & Deterministic Checks", expanded=not run_audit_btn):
                try:
                    preview_contract = parse_excel_to_npi_contract(tmp_excel_path, gate_name=target_gate)
                    m1, m2, m3 = st.columns(3)
                    m1.metric("Project ID", preview_contract["project_metadata"].get("Project_ID", "N/A"))
                    m2.metric("Sheets Found", len(preview_contract["available_sheets"]))
                    m3.metric("Total Deliverables Rows", len(preview_contract["deliverables"]))

                    det_checks = preview_contract.get("se_engineering_data", {}).get("deterministic_checks", {})
                    if det_checks:
                        st.markdown("**SE Deterministic Pre-Checks:**")
                        st.json(det_checks)
                except Exception as parse_err:
                    st.error(f"Failed to parse Excel file: {parse_err}")

            if run_audit_btn:
                if filter_mode == "Custom Agent Selection (User-Filtered)" and not selected_agents:
                    st.warning("Please select at least one discipline agent to run.")
                else:
                    with st.spinner(f"Running Foundry agents for gate **{target_gate}**... (throttled for TPM safety)"):
                        try:
                            report = run_gate_audit(
                                tmp_excel_path,
                                gate_name=target_gate,
                                selected_agents=selected_agents,
                            )
                            st.session_state["last_audit_report"] = report
                        except Exception as audit_err:
                            st.error(f"Audit execution failed: {audit_err}")

            # Display Audit Results if available
            if "last_audit_report" in st.session_state:
                report = st.session_state["last_audit_report"]
                summary = report.get("summary", {})
                decision = str(summary.get("final_decision", "UNKNOWN")).upper()

                st.subheader("2. Gater Final Verdict")
                if "GREEN" in decision:
                    css_class = "verdict-green"
                    icon = "🟢"
                elif "ORANGE" in decision or "YELLOW" in decision:
                    css_class = "verdict-orange"
                    icon = "🟠"
                elif "RED" in decision:
                    css_class = "verdict-red"
                    icon = "🔴"
                else:
                    css_class = "verdict-neutral"
                    icon = "⚪"

                st.markdown(
                    f'<div class="verdict-box {css_class}">{icon} FINAL DECISION: {decision}</div>',
                    unsafe_allow_html=True,
                )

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

                with st.expander("🔍 Inspect Raw Discipline Agent Outputs"):
                    st.json(report.get("discipline_outputs", {}))

                st.download_button(
                    label="⬇️ Download Full Audit Report (JSON)",
                    data=json.dumps(report, indent=2, ensure_ascii=False),
                    file_name=f"{report.get('project_id', 'NPI')}_{report.get('gate', 'GATE')}_Audit_Report.json",
                    mime="application/json",
                )


# ==============================================================================
# TAB 2: NPI TAILORING GENERATOR (PLANNING MODE)
# ==============================================================================
with tab_tailoring:
    st.subheader("Generate Project-Specific NPI 5.04 Tailoring Plan")
    st.write("Configure your project parameters below. The Foundry `TAILORING` agent will determine applicable gates and generate a ready-to-use Excel checklist.")

    with st.form("tailoring_form"):
        t_col1, t_col2 = st.columns(2)
        with t_col1:
            t_project_id = st.text_input("Project ID", value="PRJ-2026-NEW-01")
            t_lifecycle = st.selectbox(
                "Lifecycle / Project Type",
                options=[
                    "Full Development",
                    "Software-Intensive Upgrade",
                    "COTS Integration",
                    "Rapid Prototype",
                    "Build-to-Print / Serial Production",
                ],
            )
            t_budget = st.number_input("Estimated Budget (USD)", min_value=0, value=1200000, step=50000)

        with t_col2:
            t_sw_hours = st.number_input("Estimated Software Work Hours", min_value=0, value=2400, step=100)
            t_has_hw = st.selectbox("Includes Custom Hardware / Manufacturing?", options=["Yes", "No"])
            t_risk = st.selectbox("Overall Project Risk Level", options=["Low", "Medium", "High"], index=1)

        t_scope = st.text_area(
            "Project Scope & Engineering Context (Optional — helps the agent make accurate gate tailoring decisions)",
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