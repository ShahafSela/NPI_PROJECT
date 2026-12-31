import hashlib
import io
import json
import os
import re
import tempfile
import zipfile
from html import escape
from pathlib import Path
from xml.etree import ElementTree

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

from excel_adapter import parse_excel_to_npi_contract
from npi_constants import ALL_GATE_ENTRIES, GATE_ORDER, LIFECYCLE_MODELS
from npi_decision import _num, decide_gate
from npi_orchestrator import DISCIPLINE_AGENTS, run_gate_audit
from npi_tailoring import (
    export_tailoring_plan_to_excel,
    extract_project_facts_from_text,
    invoke_tailoring_agent,
)

load_dotenv()
ROOT = Path(__file__).resolve().parent
NAMES = {g: n for g, n, _ in ALL_GATE_ENTRIES}
GATE_RE = re.compile(r"_(" + "|".join(sorted(GATE_ORDER, key=len, reverse=True)) + r")_")
CHAT_AGENTS = list(DISCIPLINE_AGENTS) + ["GATER", "TAILORING"]
COLORS = {"GREEN": "#12683f", "ORANGE": "#b85f06", "RED": "#b3261e", "UNKNOWN": "#5b6b82", "NONE": "#ffffff"}
LABELS = {"GREEN": "Dark green", "ORANGE": "Orange", "RED": "Red", "UNKNOWN": "Insufficient information", "NONE": "Not run"}
RANK = {"NONE": 0, "GREEN": 1, "UNKNOWN": 2, "ORANGE": 3, "RED": 4}

st.set_page_config(page_title="NPI Gate Control", page_icon="✈️", layout="wide")
st.markdown("""<style>
@import url('https://fonts.googleapis.com/css2?family=Heebo:wght@400;500;700;800&display=swap');
html,body,.stApp,button,input,textarea{font-family:'Heebo',sans-serif}
.block-container{padding-top:2.2rem;max-width:1500px}
.hero{background:#14233b;color:#fff;border-radius:6px;padding:20px 26px;margin-bottom:14px}
.hero h1{color:#fff;font-size:30px;margin:0;padding:0}.hero p{margin:4px 0 0;color:#c5d0e0}
.road{border:1px solid #d5dce6;border-radius:10px;background:#f6f8fb;overflow-x:auto;margin:8px 0 14px}
.road-head{display:flex;justify-content:space-between;background:#14233b;color:#fff;padding:12px 20px;font-weight:700;letter-spacing:.3px}
.road-head span:last-child{font-weight:500;color:#c5d0e0}
.chain{display:grid;grid-template-columns:repeat(6,minmax(112px,1fr));row-gap:30px;padding:28px 8px 24px}
.st-g{text-align:center;position:relative;color:#14233b;padding:0 6px}
.st-g:not(:nth-child(6n+1))::before{content:"";position:absolute;top:39px;left:calc(-50% + 48px);width:calc(100% - 96px);height:4px;border-radius:2px;background:#b7c2d4}
.dot{width:82px;height:82px;margin:auto;border-radius:50%;border:4px solid;display:flex;align-items:center;justify-content:center;font-weight:800;font-size:18px;box-shadow:0 0 0 5px #fff,0 6px 14px rgba(20,35,59,.18)}
.sel .dot{box-shadow:0 0 0 5px #fff,0 0 0 9px #2563eb}
.nm{font-size:13px;font-weight:600;line-height:1.3;margin-top:14px;min-height:34px}
.tag{display:inline-block;margin-top:6px;padding:2px 10px;border-radius:999px;font-size:11.5px;font-weight:700;border:1px solid}
.banner{color:#fff;border-radius:6px;padding:14px 20px;font-size:22px;font-weight:800;margin:8px 0}
.card{border:1px solid #d5dce6;border-left:6px solid;border-radius:4px;background:#fff;color:#14233b;padding:12px 16px;margin-bottom:10px}
.card ul{margin:6px 0 0;padding-left:18px}.card li{margin-bottom:4px;line-height:1.5}
</style>""", unsafe_allow_html=True)


# ---------------------------------------------------------------- data
def category(decision):
    d = str(decision or "").upper()
    for key, words in (("RED", ["RED"]), ("ORANGE", ["ORANGE", "AMBER", "YELLOW"]), ("GREEN", ["GREEN"])):
        if any(w in d for w in words):
            return key
    return "UNKNOWN" if d else "NONE"


@st.cache_data(show_spinner=False)
def parse(path, mtime, gate):
    return parse_excel_to_npi_contract(path, gate_name=gate)


def contract_of(path, gate):
    return parse(str(path), Path(path).stat().st_mtime_ns, gate)


def save_upload(f):
    data = f.getvalue()
    folder = Path(tempfile.gettempdir()) / "npi_ui" / hashlib.sha256(data).hexdigest()[:16]
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / Path(f.name).name
    if not path.exists():
        path.write_bytes(data)
    return path


def gates_in(path, expected=None):
    """Gate from expected_results.json, the file name, or the workbook's Gate column."""
    g = str((expected or {}).get(path.name, {}).get("gate", "")).split("(")[0].strip().upper()
    if g in GATE_ORDER:
        return [g]
    m = GATE_RE.search(path.name)
    if m:
        return [m.group(1)]
    try:
        rows = contract_of(path, "DDRR").get("deliverables", [])
    except Exception as e:
        st.error(f"Could not read {path.name}: {e}")
        return []
    found = {str(r.get("Gate", "")).strip().upper() for r in rows}
    return [g for g in GATE_ORDER if g in found]


def projects():
    out = {}
    for folder in sorted(ROOT.iterdir()):
        cases = folder / "05_gate_cases"
        files = [f for f in sorted(cases.glob("*.xlsx")) if not f.name.startswith("6_")] if cases.is_dir() else []
        if files:
            try:
                expected = json.loads((cases / "expected_results.json").read_text(encoding="utf-8")).get("cases", {})
            except Exception:
                expected = {}
            out[folder.name] = (files, expected)
    return out


def docx_text(f):
    """Reads paragraphs (table cells included) straight from the .docx XML, so no extra package is needed."""
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    with zipfile.ZipFile(io.BytesIO(f.getvalue())) as z:
        root = ElementTree.fromstring(z.read("word/document.xml"))
    return "\n".join("".join(t.text or "" for t in p.iter(ns + "t")) for p in root.iter(ns + "p")).strip()


# ---------------------------------------------------------------- presentation
def chain(gates, status, selected):
    html = ""
    for g in gates:
        s = status.get(g, "NONE")
        ink = "#14233b" if s == "NONE" else "#fff"
        border = "#8b99ae" if s == "NONE" else COLORS[s]
        tag = "#5b6b82" if s == "NONE" else COLORS[s]
        html += (f'<div class="st-g {"sel" if g == selected else ""}"><div class="dot" style="background:{COLORS[s]};border-color:{border};color:{ink}">{escape(g)}</div>'
                 f'<div class="nm">{escape(NAMES.get(g, g))}</div><span class="tag" style="color:{tag};border-color:{tag}">{LABELS[s]}</span></div>')
    done = sum(status.get(g, "NONE") != "NONE" for g in gates)
    st.markdown(f'<div class="road"><div class="road-head"><span>Gate roadmap</span><span>{done} of {len(gates)} gates reviewed</span></div><div class="chain">{html}</div></div>', unsafe_allow_html=True)


def card(title, color, items):
    body = "".join(f"<li>{escape(str(i))}</li>" for i in items)
    st.markdown(f'<div class="card" style="border-left-color:{color}"><b>{escape(title)}</b><ul>{body}</ul></div>', unsafe_allow_html=True)


def copy_button(text, label):
    payload = json.dumps(text, ensure_ascii=False).replace("<", "\\u003c")
    st.iframe(f"""<button id="b" style="background:#14233b;color:#fff;border:0;border-radius:4px;padding:8px 14px;cursor:pointer;font:600 13px sans-serif">{escape(label)}</button>
<script>const b=document.getElementById("b");b.onclick=()=>navigator.clipboard.writeText({payload}).then(()=>{{b.textContent="Copied";setTimeout(()=>b.textContent={json.dumps(label)},2000)}});</script>""", height=52)


def to_prose(text):
    """Agents tuned for audits may still answer in JSON; turn such a reply into readable text."""
    body = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    if not body.startswith(("{", "[")):
        return text
    try:
        data = json.JSONDecoder().raw_decode(body)[0]
    except ValueError:
        return text

    def lines(v, depth=0):
        pad = "  " * depth
        items = v.items() if isinstance(v, dict) else [(None, x) for x in v]
        out = []
        for k, x in items:
            if x in (None, "", [], {}):
                continue
            name = f"**{str(k).replace('_', ' ').capitalize()}:** " if k is not None else ""
            if isinstance(x, (dict, list)):
                out += [f"{pad}- {name}".rstrip()] + lines(x, depth + 1)
            else:
                out.append(f"{pad}- {name}{x}")
        return out

    return "\n".join(lines(data))


def show_report(rep, key):
    """Renders a Foundry report ('summary') or an offline decide_gate result."""
    s = rep.get("summary", rep)
    cat = category(s.get("final_decision"))
    st.markdown(f'<div class="banner" style="background:{COLORS[cat]}">{escape(str(rep.get("gate", "")))} {escape(str(s.get("final_decision", "No decision")))}</div>', unsafe_allow_html=True)
    if "summary" not in rep:
        st.caption("Offline check: code rules only, no agents were run.")
    rat = s.get("gater_rationale")
    if rat:
        rat = rat if isinstance(rat, dict) else {"rationale": rat}
        summary_text = str(rat.get("rationale", "") or "").strip()
        risks = [str(r).strip() for r in (rat.get("key_risks") or []) if str(r).strip()]
        actions_raw = rat.get("qm7_actions") or []

        def _format_action(a):
            if isinstance(a, dict):
                return (
                    str(a.get("owner_discipline") or "—").strip(),
                    str(a.get("action") or "").strip(),
                    str(a.get("evidence") or "").strip(),
                )
            return ("—", str(a).strip(), "")

        actions = [_format_action(a) for a in actions_raw]
        actions = [a for a in actions if a[1]]

        body_lines = [summary_text] if summary_text else []
        if risks:
            body_lines.append("Key risks:")
            body_lines.extend([f"• {r}" for r in risks])
        card("Gater summary", COLORS[cat], body_lines)

        if actions:
            st.markdown("##### Open actions (QM7)")
            st.dataframe(
                pd.DataFrame([{"Owner": o, "Action": act} for o, act, _ in actions]),
                use_container_width=True,
                hide_index=True,
            )
            ev_rows = [{"Owner": o, "Action": act, "Evidence": ev} for o, act, ev in actions if ev]
            if ev_rows:
                with st.expander(f"Technical evidence for QM7 actions ({len(ev_rows)})"):
                    st.dataframe(pd.DataFrame(ev_rows), use_container_width=True, hide_index=True)

        copy_lines = [f"Gate {rep.get('gate', '')}: {s.get('final_decision', '')}"]
        if summary_text:
            copy_lines.extend(["", summary_text])
        if risks:
            copy_lines.extend(["", "Key risks:"] + [f"- {r}" for r in risks])
        if actions:
            copy_lines.extend(["", "QM7 actions:"] + [f"- [{o}] {act}" for o, act, _ in actions])
        copy_button("\n".join(copy_lines), "Copy gater response")
    rejected = s.get("rejected_agents", [])
    if rejected:
        st.markdown("#### Why the gate did not pass")
        for r in rejected:
            title = f'{r.get("agent", "?")}: {r.get("verdict", "fail")}'
            card(title, COLORS["RED"], r.get("reasons", []))
            copy_button("\n".join([f"Gate {rep.get('gate', '')}, {title}"] + [f"- {x}" for x in r.get("reasons", [])]), f"Copy {r.get('agent', 'agent')} findings")
    if s.get("approved_agents"):
        card("Approved", COLORS["GREEN"], [", ".join(s["approved_agents"])])
    facts = s.get("deterministic_facts") or []
    if facts:
        with st.expander(f"Facts found by code ({len(facts)})", expanded=not rejected):
            st.dataframe(pd.DataFrame(facts), use_container_width=True, hide_index=True)
    elif s.get("decision_basis"):
        card("Decision basis", COLORS[cat], s["decision_basis"])
    st.download_button("Download report (JSON)", json.dumps(rep, indent=2, ensure_ascii=False, default=str), f"gate_report_{key}.json", key=f"dl_{key}")


def run_agents(path, gate, agents=None):
    with st.spinner(f"Agents are reviewing gate {gate}"):
        try:
            return run_gate_audit(str(path), gate_name=gate, selected_agents=agents)
        except Exception as e:
            st.error(f"The run for {gate} failed: {e}")


# ---------------------------------------------------------------- chat
ROLES = {
    "SE": "the Systems Engineering agent: requirements, ICDs, open TBDs, weight and power budgets, verification traceability",
    "PM": "the Project Management agent: SOW, WBS, PMP, risk management, full-kit readiness and approvals of deliverables",
    "PMO": "the Planning and Control (PMO) agent: schedule and budget baselines, critical path, work hours, QM7 action items",
    "QA": "the Quality Assurance (QA / PPQA) agent: audits, peer reviews, NCRs, the deliverables quality review table",
    "ENG": "the Engineering Team Lead agent (software, electronics, mechanics): detailed design maturity, design reviews, unit test readiness",
    "CM": "the Configuration Management agent: CM plan, baselines, release levels, formal releases, ECR/ECO control",
    "GATER": "the Gater agent: you lead gate reviews, weigh the discipline agents' findings and recommend a gate status for a human to decide",
    "TAILORING": "the Tailoring agent: you fit lifecycle model, gates, disciplines and deliverables to a project",
}


def ask_agent(agent, history):
    from azure.ai.projects import AIProjectClient
    from azure.identity import AzureCliCredential
    from azure.identity import DefaultAzureCredential  
    role = (f"You are {agent}, {ROLES.get(agent, 'an NPI discipline agent')}. You are one of the AI agents of an NPI gate review system "
            "that follows IAI NPI guide 800.01.02 version 5.04. This is a free chat, not a gate audit: the user may ask anything, "
            f"with or without a project. Speak in the first person as the {agent} agent. If asked who you are, say that you are the {agent} AI agent "
            "and describe your responsibility. You are an AI, not a human. Reply in plain natural language, in the language of the question, "
            "with no JSON, no code blocks and no verdict schema.")
    msgs = []
    for m in history[-12:]:
        text = m["content"]
        if m["role"] == "assistant" and m.get("agent") != agent:
            text = f"(Answer given earlier by the {m.get('agent')} agent, not by you) {text}"
        msgs.append({"role": m["role"], "content": text})
    msgs[-1]["content"] = f"[Your role for this conversation: {role}]\n\nQuestion: {msgs[-1]['content']}"
    with AIProjectClient(endpoint=os.environ["AZURE_AI_PROJECT_ENDPOINT"], credential=DefaultAzureCredential()) as client:
        res = client.get_openai_client().responses.create(input=msgs, extra_body={"agent_reference": {"name": agent, "type": "agent_reference"}})
    return to_prose(res.output_text)


@st.fragment
def chat_panel():
    st.markdown("#### Ask an agent")
    agent = st.pills("Agent", CHAT_AGENTS, default="SE", label_visibility="collapsed") or "SE"
    history = st.session_state.setdefault("chat", [])
    box = st.container(height=520, border=True)
    prompt = st.chat_input(f"Message {agent}")
    with box:
        if not history and not prompt:
            st.caption("Ask anything. The question does not have to be about the loaded project.")
        for m in history:
            with st.chat_message(m["role"]):
                if m["role"] == "assistant":
                    st.caption(m["agent"])
                st.markdown(m["content"])
        if prompt:
            history.append({"role": "user", "content": prompt})
            st.chat_message("user").markdown(prompt)
            try:
                with st.spinner(f"{agent} is answering"):
                    answer = ask_agent(agent, history)
                history.append({"role": "assistant", "content": answer, "agent": agent})
                st.chat_message("assistant").markdown(answer)
            except Exception as e:
                history.pop()
                st.error(f"Could not reach {agent}: {e}. Check .env and run az login.")
    if history and st.button("Clear chat"):
        history.clear()
        st.rerun(scope="fragment")


# ---------------------------------------------------------------- main screen
st.markdown('<div class="hero"><h1>NPI Gate Control</h1><p>Gate readiness and tailoring by NPI guide 800.01.02, version 5.04</p></div>', unsafe_allow_html=True)
tab_map, tab_audit, tab_tail = st.tabs(["Project roadmap", "Single gate or agent", "Tailoring"])
PROJECTS = projects()

with tab_map:
    main, side = st.columns([2.3, 1], gap="large")
    with side:
        chat_panel()
    with main:
        uploads = st.file_uploader("Project Excel files (one workbook, or one per gate)", type=["xlsx", "xls"], accept_multiple_files=True)
        name = st.selectbox("Or open a project folder", list(PROJECTS), disabled=bool(uploads)) if PROJECTS else None
        files, expected = ([save_upload(f) for f in uploads], {}) if uploads else PROJECTS.get(name, ([], {}))
        by_gate = {}
        for f in files:
            for g in gates_in(f, expected):
                by_gate.setdefault(g, []).append(f)
        gates = sorted(by_gate, key=GATE_ORDER.index)
        if not gates:
            st.info("Upload a project workbook to see its gate roadmap.")
        else:
            pkey = hashlib.sha256("|".join(f"{f}:{f.stat().st_mtime_ns}" for f in files).encode()).hexdigest()[:10]
            state = st.session_state.setdefault(f"run_{pkey}", {"runs": {}, "fixed": {}, "pos": None, "overrides": []})
            queue = [(g, state["fixed"].get((g, f.name), f), f.name) for g in gates for f in by_gate[g]]

            a, b, c = st.columns(3)
            if a.button("Run full review with agents", type="primary", use_container_width=True):
                state.update(runs={}, overrides=[], pos=0)
                rep = run_agents(queue[0][1], queue[0][0])
                if rep:
                    state["runs"][(queue[0][0], queue[0][2])] = rep
            if b.button("Quick offline check", use_container_width=True):
                state["pos"] = None
                for g, path, fname in queue:
                    try:
                        state["runs"][(g, fname)] = {**decide_gate(contract_of(path, g), {}), "gate": g}
                    except Exception as e:
                        st.error(f"{fname}: {e}")
            if c.button("Reset", use_container_width=True):
                state.update(runs={}, fixed={}, overrides=[], pos=None)

            status = {}
            for (g, _), rep in state["runs"].items():
                cat = category(rep.get("summary", rep).get("final_decision"))
                status[g] = max(status.get(g, "NONE"), cat, key=RANK.get)
            waiting = queue[state["pos"]][0] if state["pos"] is not None and state["pos"] < len(queue) else None
            slot = st.empty()
            selected = st.pills("Show gate", gates, default=waiting or gates[0], key=f"sel_{pkey}_{waiting}") or gates[0]
            with slot:
                chain(gates, status, selected)
            for o in state["overrides"]:
                st.warning(f"Gate {o} was continued by human override.")

            if waiting:
                g, path, fname = queue[state["pos"]]
                rep = state["runs"].get((g, fname))
                cat = category((rep or {}).get("summary", {}).get("final_decision"))
                st.markdown(f"**Stopped at {g} for your decision** ({fname})")
                go = False
                if cat == "GREEN":
                    go = st.button("Approve and continue", type="primary")
                else:
                    fix = st.file_uploader("Corrected file for this gate", type=["xlsx"], key=f"fix_{pkey}_{state['pos']}")
                    if st.button("Run this gate again"):
                        new_path = save_upload(fix) if fix else path
                        new = run_agents(new_path, g)
                        if new:
                            state["fixed"][(g, fname)] = new_path
                            state["runs"][(g, fname)] = new
                            st.rerun()
                    if cat == "ORANGE" and st.checkbox("I approve continuing despite the orange result", key=f"ok_{pkey}_{state['pos']}"):
                        go = st.button("Continue by override")
                        if go:
                            state["overrides"].append(g)
                if go:
                    nxt = state["pos"] + 1
                    new = run_agents(queue[nxt][1], queue[nxt][0]) if nxt < len(queue) else None
                    if nxt >= len(queue) or new:
                        state["pos"] = nxt
                        if new:
                            state["runs"][(queue[nxt][0], queue[nxt][2])] = new
                        st.rerun()

            for g, path, fname in queue:
                if g != selected:
                    continue
                if (g, fname) in state["runs"]:
                    show_report(state["runs"][(g, fname)], f"{pkey}_{g}_{fname}")
                with st.expander(f"Deliverables in {fname}"):
                    try:
                        rows = contract_of(path, g).get("deliverables", [])
                        st.dataframe(pd.DataFrame([r for r in rows if str(r.get("Gate", g)).strip().upper() in (g, "")]), use_container_width=True, hide_index=True)
                    except Exception as e:
                        st.error(str(e))

with tab_audit:
    left, right = st.columns([1, 2.2], gap="large")
    with left:
        up = st.file_uploader("Excel file", type=["xlsx", "xls"], key="one")
        case = None
        if not up and PROJECTS:
            folder = st.selectbox("Project folder", list(PROJECTS), key="one_folder")
            case = st.selectbox("Case file", PROJECTS[folder][0], format_func=lambda p: p.name)
        path = save_upload(up) if up else case
        found = gates_in(path) if path else []
        gate = st.selectbox("Gate", GATE_ORDER, index=GATE_ORDER.index(found[0]) if found else 0)
        agents = st.multiselect("Agents (empty means routing by the NPI matrix)", list(DISCIPLINE_AGENTS))
        if st.button("Run this gate", type="primary", disabled=not path, use_container_width=True):
            rep = run_agents(path, gate, agents or None)
            if rep:
                st.session_state["last_audit_report"] = rep
    with right:
        rep = st.session_state.get("last_audit_report")
        if rep:
            show_report(rep, "single")
            with st.expander("Raw agent outputs"):
                st.json(rep.get("discipline_outputs", {}))
        else:
            st.info("Choose a file and a gate, then run.")

with tab_tail:
    def _read_tail_doc(doc_file) -> str:
        if not doc_file:
            return ""
        if doc_file.name.lower().endswith(".docx"):
            txt = docx_text(doc_file)
        elif doc_file.name.lower().endswith(".pdf"):
            from pypdf import PdfReader
            txt = "\n".join(p.extract_text() or "" for p in PdfReader(doc_file).pages)
        else:
            txt = doc_file.getvalue().decode("utf-8", errors="replace")
        if not txt.strip():
            raise ValueError("No text found in the document. A scanned file needs OCR first.")
        return txt

    def _stage_extracted_facts(facts: dict) -> list[str]:
        updates = {}
        num_map = {
            "Budget_USD": ("tail_budget", float),
            "SW_Work_Hours": ("tail_sw", int),
            "Electronics_Work_Hours": ("tail_el", int),
            "Mechanical_Work_Hours": ("tail_mech", int),
        }
        for src, (wkey, cast) in num_map.items():
            val = _num(facts.get(src))
            if val is not None:
                updates[wkey] = max(cast(round(val)), 0)
        for src, wkey in (("ILS_In_Contract", "tail_ils"), ("Aviation_Licensing_Required", "tail_lic")):
            raw = str(facts.get(src) or "").strip().lower()
            if raw in ("yes", "true", "1", "y", "required"):
                updates[wkey] = "Yes"
            elif raw in ("no", "false", "0", "n", "not required", "none", "n/a"):
                updates[wkey] = "No"
        st.session_state["tail_pending_apply"] = updates
        return list(updates.keys())

    # Initialize widget defaults and apply any staged auto-fill BEFORE widgets instantiate.
    st.session_state.setdefault("tail_pid", "PRJ-2027-NEW-01")
    st.session_state.setdefault("tail_budget", 1200000.0)
    st.session_state.setdefault("tail_sw", 0)
    st.session_state.setdefault("tail_el", 0)
    st.session_state.setdefault("tail_mech", 0)
    st.session_state.setdefault("tail_ils", "No")
    st.session_state.setdefault("tail_lic", "No")
    st.session_state.setdefault("tail_notes", "")

    pending_apply = st.session_state.pop("tail_pending_apply", None)
    if pending_apply:
        for k, v in pending_apply.items():
            st.session_state[k] = v

    doc = st.file_uploader("Specification or requirements document", type=["docx", "pdf", "txt", "md"], key="tail_doc")
    notes = st.text_area("Short scope description", key="tail_notes")

    if st.button("Extract Parameters from Document / Scope", use_container_width=False):
        try:
            doc_txt = _read_tail_doc(doc)
            combined = f"{notes}\n{doc_txt[:12000]}".strip()
            if not combined:
                raise ValueError("Upload a document or enter a scope description first.")
            if len(doc_txt) > 12000:
                st.warning("The document is long. Only the first 12,000 characters were sent.")
            with st.spinner("Extracting project parameters from document"):
                facts = extract_project_facts_from_text(combined)
            _stage_extracted_facts(facts)
            st.session_state["tail_extracted_facts"] = facts
            st.session_state["tail_auto_filled"] = True
            st.rerun()
        except Exception as e:
            st.error(f"Extraction failed: {e}")

    if st.session_state.get("tail_auto_filled"):
        st.info("Auto-extracted from document — please review before running Tailoring.")

    with st.form("tailoring"):
        c1, c2, c3 = st.columns(3)
        pid = c1.text_input("Project ID", key="tail_pid")
        auto = "Propose from the document"
        model = c1.selectbox("Lifecycle model", [auto] + list(LIFECYCLE_MODELS), key="tail_model")
        budget = c1.number_input("Budget / NRE (USD)", min_value=0.0, step=50000.0, key="tail_budget")
        sw = c2.number_input("Software hours", min_value=0, step=100, key="tail_sw")
        el = c2.number_input("Electronics hours", min_value=0, step=100, key="tail_el")
        mech = c2.number_input("Mechanical hours", min_value=0, step=100, key="tail_mech")
        hw = c3.selectbox("Custom hardware", ["Yes", "No"], key="tail_hw")
        ils = c3.selectbox("ILS in contract", ["No", "Yes"], key="tail_ils")
        lic = c3.selectbox("Aviation licensing", ["No", "Yes"], key="tail_lic")
        risk = c3.selectbox("Risk", ["Low", "Medium", "High"], index=1, key="tail_risk")
        submit = st.form_submit_button("Propose lifecycle and gates", type="primary")

    auto_rerun = st.session_state.pop("tail_pending_rerun", False)
    if submit or auto_rerun:
        try:
            if model == auto and not doc and not notes.strip():
                raise ValueError("Upload a document or write a scope description so a lifecycle can be proposed.")
            text = _read_tail_doc(doc)
            if len(text) > 12000:
                st.warning("The document is long. Only the first 12,000 characters were sent.")
            profile = {
                "Project_ID": pid,
                "Lifecycle_Model": model,
                "Budget_USD": float(budget),
                "SW_Work_Hours": sw,
                "Electronics_Work_Hours": el,
                "Mechanical_Work_Hours": mech,
                "Includes_Hardware_Manufacturing": hw,
                "ILS_In_Contract": ils,
                "Aviation_Licensing_Required": lic,
                "Risk_Level": risk,
                "Scope_Description": f"{notes}\n{text[:12000]}".strip() or "Not provided",
            }
            with st.spinner("The tailoring agent is building a proposal"):
                plan = invoke_tailoring_agent(profile)
                st.session_state["tailoring_result"] = (plan, str(export_tailoring_plan_to_excel(profile, plan)))
                st.session_state["tail_auto_filled"] = False
        except Exception as e:
            st.error(f"Tailoring failed: {e}")

    if "tailoring_result" in st.session_state:
        plan, xlsx = st.session_state["tailoring_result"]
        warnings = plan.get("consistency_warnings") or []
        if warnings:
            st.warning("Mismatch detected between form values and the document. Review before approving the plan.")
            st.dataframe(
                pd.DataFrame([
                    {
                        "Field": w.get("field", ""),
                        "Form Value": w.get("form_value", ""),
                        "Document Value": w.get("document_value", ""),
                        "Evidence": w.get("evidence", ""),
                    }
                    for w in warnings
                ]),
                use_container_width=True,
                hide_index=True,
            )
            if st.button("Apply Extracted Values & Re-Run Tailoring", type="primary"):
                extracted = plan.get("extracted_scope_facts") or {}
                _stage_extracted_facts(extracted)
                st.session_state["tail_pending_rerun"] = True
                st.rerun()

        card("Proposal: " + str(plan.get("lifecycle_model", "")), "#14233b", [plan.get("lifecycle_rationale", ""), plan.get("tailoring_summary", "")])
        q_warnings = plan.get("quality_warnings") or []
        if q_warnings:
            st.warning("Tailoring quality checks flagged item(s) for review:\n" + "\n".join(f"- {w}" for w in q_warnings))
        if plan.get("gater_tier"):
            st.caption(f"Recommended Gater tier (Table 3): `{plan['gater_tier']}`")
        rows = plan.get("applicable_gates", [])
        chain([str(r.get("Gate")) for r in rows if str(r.get("Status")).lower() != "waived"], {}, None)
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
        st.dataframe(pd.DataFrame(plan.get("deliverables_plan", [])), use_container_width=True, hide_index=True)
        st.download_button("Download tailoring plan (Excel)", Path(xlsx).read_bytes(), Path(xlsx).name)
