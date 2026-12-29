"""
Single source of truth for IAI NPI Guide 800.01.02 (Version 5.04, ASSET-05.02-0229).

Verified directly against the 80-page official PDF:
  - Table 1 (p. 16) & Ch. 4-8: 5 active lifecycle models (Rapid Dev canceled in v5.00)
  - Table 2 (p. 19): 13 official Main Development Process gates (PDC -> CSR)
  - Table 3 (p. 30): Gater selection tier rules ($40M NRE / $5M BTP-MRO pre-prod)
  - Table 4 (pp. 39-40) & Tables 5-8 (pp. 47, 51-52, 56, 62-63): IPT F/AR matrices
  - §2.1.6.1 (p. 23) & Table 10 (p. 75): conditional scope triggers (SW/EL/MECH >=1,800h,
    SW $50K/$100K budget tiers, ILS, Aviation Certification)
  - §2.2 (p. 24): mandatory NPI process threshold (>= $5M)
  - §9.2 (p. 69): 5 official traffic-light gate statuses
  - v5.04 revision (p. 2): knowledge retention & IP protection integrated across phases
"""
from __future__ import annotations

DISCIPLINE_AGENTS: list[str] = ["SE", "PM", "PMO", "QA", "ENG", "CM"]

WORK_HOURS_THRESHOLD: float = 1800.0
STANDARD_PROCESS_BUDGET_USD: float = 5_000_000.0
SW_BUDGET_LOW_USD: float = 50_000.0
SW_BUDGET_HIGH_USD: float = 100_000.0
CORPORATE_GATER_NRE_USD: float = 40_000_000.0
DEMONSTRATOR_MIN_INVESTMENT_USD: float = 500_000.0
QUALITY_TABLE_LEAD_DAYS: int = 7  # Guide §3.3 / §3.4 (p. 27)

# Official 5 traffic-light statuses (Guide §9.2, p. 69).
OFFICIAL_GATE_STATUSES: dict[str, dict[str, str]] = {
    "YELLOW":      {"he": "צהוב",      "desc": "In Work (בעבודה)"},
    "LIGHT GREEN": {"he": "ירוק בהיר", "desc": "Declared complete by project — awaiting Gater review"},
    "DARK GREEN":  {"he": "ירוק כהה",  "desc": "Approved by Gater — cleared to proceed"},
    "ORANGE":      {"he": "כתום",      "desc": "Conditional / corrective actions tracked in QM7"},
    "RED":         {"he": "אדום",      "desc": "Not approved / risk to project — auto-escalate to Plant/Division Manager"},
}

# Official 13 Main Development Process gates (Guide 5.04 Table 2, p. 19).
# Note: "ST" is the canonical code across all datasets/code (Guide prints "S.T").
CORE_GATES: list[tuple[str, str, str]] = [
    ("PDC",  "Proposal Delivery Confirmation",      "אישור ההצעה — כניסה להתנעה (Initiation)"),
    ("ERR",  "Evaluation Readiness Review",         "מוכנות לאוולואציה — Tailoring, ‏PMP/SEMP, צוות IPT"),
    ("PDRR", "Preliminary Design Readiness Review", "מוכנות לתיכון מוקדם — ארכיטקטורה ראשונית, SRS/ICD ב־P"),
    ("DDRR", "Detailed Design Readiness Review",    "מוכנות לתיכון מפורט — SRS סופי, SDP, תקציבי הנדסה מאוזנים"),
    ("EMRR", "Engineering Model Readiness Review",  "מוכנות לשילובים ובניית דגם הנדסי (EM)"),
    ("FMRR", "Flight Model Readiness Review",       "מוכנות לשילובים ובניית דגם מבצעי/טיסה (FM)"),
    ("TRR",  "Tests Readiness Review",              "מוכנות לניסויים — STP, עקיבות דרישות־לניסוי, בטיחות, FRACAS"),
    ("DCR",  "Development Completion Review",       "סיום פיתוח — השלמת הכנות לייצור, תיק מוצר/ייצור"),
    ("PRR",  "Production Readiness Review",         "מוכנות לייצור ראש סידרה"),
    ("SPR",  "Serial Production Readiness",         "מוכנות לייצור המנה הסדרתית"),
    ("ST",   "Service Tag",                         "תג שמיש — מעבר להכנות למסירה ללקוח"),
    ("COD",  "Completion of Delivery",              "השלמת מסירה — מעבר לליווי בתקופת האחריות"),
    ("CSR",  "Customer Service Readiness",          "מוכנות לשירות לקוח / העברה לשירות לקוח"),
]

# Non-Table-2 gates retained for internal reviews / legacy test suites.
INTERNAL_AND_LEGACY_GATES: list[tuple[str, str, str]] = [
    ("SRR",  "System Requirements Review (legacy)",    "שער דרישות מערכת (תאימות לערכות בדיקה ישנות)"),
    ("CDRR", "Critical Design Readiness (internal)",   "מוכנות לתיכון קריטי (שער פנימי)"),
]

# Additional lifecycle-specific gates (Guide 5.04 Ch. 5-8, Diagrams 8-10, pp. 46, 50, 54, 60).
OTHER_LIFECYCLE_GATES: list[tuple[str, str, str]] = [
    ("PA",   "Proposal Approval",                      "אישור הצעה / תוכנית — כניסה להתנעה (BTP / MRO / Demonstrator)"),
    ("FSRR", "Feasibility Study Readiness Review",     "בדה\"ת: מוכנות לגיבוש דרישות ראשוני (עמ' 46)"),
    ("FSS",  "Feasibility Study Summary",              "בדה\"ת: סיכום בדיקת היתכנות ומעבר להגדרה (עמ' 46)"),
    ("PORR", "Planning & Organization Readiness",      "BTP / MRO: התארגנות לייצור/אחזקה — שלמות TDP, ספקים וכלים"),
    ("FPRR", "First Production Readiness Review",      "BTP / MRO: מוכנות לייצור/תחזוקה ראשון (מקביל ל־PRR)"),
    ("SPRR", "Serial Production Readiness Review",     "MRO: מוכנות לתחזוקת ראש סידרה (עמ' 50)"),
    ("DR",   "Demonstration Readiness Review",         "מדגים: מוכנות לבדיקות וניסויי הדגמה (עמ' 60)"),
    ("PCR",  "Project Closure Review",                 "מדגים: סיום וסיכום פרויקט מדגים (עמ' 60)"),
]

# Complete ordered gate list used for sorting, regex detection, and UI reference.
ALL_GATE_ENTRIES: list[tuple[str, str, str]] = [
    ("PDC",  "Proposal Delivery Confirmation",       CORE_GATES[0][2]),
    ("PA",   "Proposal Approval",                    OTHER_LIFECYCLE_GATES[0][2]),
    ("ERR",  "Evaluation Readiness Review",          CORE_GATES[1][2]),
    ("SRR",  "System Requirements Review (legacy)",  INTERNAL_AND_LEGACY_GATES[0][2]),
    ("FSRR", "Feasibility Study Readiness Review",   OTHER_LIFECYCLE_GATES[1][2]),
    ("FSS",  "Feasibility Study Summary",            OTHER_LIFECYCLE_GATES[2][2]),
    ("PDRR", "Preliminary Design Readiness Review",  CORE_GATES[2][2]),
    ("CDRR", "Critical Design Readiness (internal)", INTERNAL_AND_LEGACY_GATES[1][2]),
    ("DDRR", "Detailed Design Readiness Review",     CORE_GATES[3][2]),
    ("EMRR", "Engineering Model Readiness Review",   CORE_GATES[4][2]),
    ("FMRR", "Flight Model Readiness Review",        CORE_GATES[5][2]),
    ("DR",   "Demonstration Readiness Review",       OTHER_LIFECYCLE_GATES[6][2]),
    ("TRR",  "Tests Readiness Review",               CORE_GATES[6][2]),
    ("DCR",  "Development Completion Review",        CORE_GATES[7][2]),
    ("PORR", "Planning & Organization Readiness",    OTHER_LIFECYCLE_GATES[3][2]),
    ("FPRR", "First Production Readiness Review",    OTHER_LIFECYCLE_GATES[4][2]),
    ("PRR",  "Production Readiness Review",          CORE_GATES[8][2]),
    ("SPR",  "Serial Production Readiness",          CORE_GATES[9][2]),
    ("SPRR", "Serial Production Readiness Review",   OTHER_LIFECYCLE_GATES[5][2]),
    ("ST",   "Service Tag",                          CORE_GATES[10][2]),
    ("COD",  "Completion of Delivery",               CORE_GATES[11][2]),
    ("CSR",  "Customer Service Readiness",           CORE_GATES[12][2]),
    ("PCR",  "Project Closure Review",               OTHER_LIFECYCLE_GATES[7][2]),
]

GATE_LABELS: dict[str, str] = {code: name for code, name, _ in ALL_GATE_ENTRIES}
GATE_ORDER: list[str] = [code for code, _, _ in ALL_GATE_ENTRIES]

# All 5 active official NPI 5.04 lifecycle models (Table 1, p. 16).
# Rapid Development was officially canceled in v5.00 (p. 2, p. 44).
LIFECYCLE_MODELS: dict[str, dict] = {
    "Standard Development & Production": {
        "gates": [g for g, _, _ in CORE_GATES],
        "approver": "Plant Manager (מנהל מפעל)",
        "mandatory_threshold": "Development scope >= $5M (§2.2, p. 24)",
        "guide_ref": "NPI 5.04 Table 2 (p. 19), Table 4 (pp. 39-40)",
        "focus": "Full development through delivery & warranty; integrates knowledge retention & IP protection (v5.04).",
    },
    "Feasibility": {
        "gates": ["ERR", "FSRR", "FSS"],
        "approver": "Division Manager (מנהל חטיבה)",
        "mandatory_threshold": "Project scope >= $5M (§2.2, p. 24)",
        "guide_ref": "NPI 5.04 Ch. 5 / Diagram 8 (p. 46), Table 5 (p. 47)",
        "focus": "Technical/business feasibility study (TRL <= 5, new market); exit kit feeds full development Evaluation/PDRR.",
    },
    "MRO": {
        "gates": ["PA", "ERR", "PORR", "FPRR", "SPRR"],
        "approver": "Plant Manager (מנהל מפעל)",
        "mandatory_threshold": "Production/maintenance infrastructure >= $5M (§2.2, p. 24)",
        "guide_ref": "NPI 5.04 Ch. 6 / Diagram 10 (p. 50), Table 6 (pp. 51-52)",
        "focus": "Maintenance/repair/overhaul organization against OEM/customer literature; MFG & MFG-Eng lead at FPRR.",
    },
    "Build-to-Print (BTP)": {
        "gates": ["PA", "ERR", "PORR", "FPRR", "SPR", "ST", "COD", "CSR"],
        "approver": "Plant Manager (מנהל מפעל)",
        "mandatory_threshold": "Production infrastructure >= $5M (§2.2, p. 24)",
        "guide_ref": "NPI 5.04 Ch. 7 / Diagram 9 (p. 54), Table 7 (p. 56)",
        "focus": "Customer-released TDP production; no new design gates (PDRR/DDRR/EMRR/FMRR/DCR waived; TRR merged into PORR/FPRR). MFG/MFG-Eng/CM/QA/PMO lead; SE/ENG AR unless delta-design triggers fire.",
    },
    "Demonstrator": {
        "gates": ["PA", "ERR", "PDRR", "DDRR", "DR", "PCR"],
        "approver": "Company Management — R&D/Investments (p. 16, p. 60)",
        "mandatory_threshold": "Project scope >= $5M (§2.2, p. 24); Demonstrator entry >= $0.5M (p. 60)",
        "guide_ref": "NPI 5.04 Ch. 8 / Diagram 10 (p. 60), Table 8 (pp. 62-63)",
        "focus": "One-off technology/capability demonstrator; merges detailed design & build; requires compatibility/gap report vs. final product; preserves safety & certification rules.",
    },
}

# Gate x discipline involvement matrix ('F' = Full/Mandatory, 'AR' = As Required).
# Aligned with Guide 5.04 Table 4 (pp. 39-40) and Tables 5-8 (pp. 47, 51-52, 56, 62-63).
# Note: in review mode, get_relevant_agents() automatically activates any 'AR'
# discipline that has deliverables for that gate in the workbook (or ENG when
# SW/EL/MECH >= 1,800 hrs), keeping Table 4 fidelity AND full workbook coverage.
GATE_DISCIPLINE_MATRIX: dict[str, dict[str, str]] = {
    # --- Main Development Process (Table 4, pp. 39-40) ---
    "PDC":  {"PM": "F", "PMO": "F",  "SE": "AR", "QA": "F",  "ENG": "F",  "CM": "AR"},
    "ERR":  {"PM": "F", "PMO": "F",  "SE": "F",  "QA": "F",  "ENG": "F",  "CM": "AR"},
    "PDRR": {"PM": "F", "PMO": "AR", "SE": "F",  "QA": "F",  "ENG": "F",  "CM": "AR"},
    "DDRR": {"PM": "F", "PMO": "AR", "SE": "F",  "QA": "F",  "ENG": "F",  "CM": "F"},
    "EMRR": {"PM": "F", "PMO": "AR", "SE": "F",  "QA": "F",  "ENG": "F",  "CM": "F"},
    "FMRR": {"PM": "F", "PMO": "AR", "SE": "F",  "QA": "F",  "ENG": "F",  "CM": "AR"},
    "TRR":  {"PM": "F", "PMO": "AR", "SE": "F",  "QA": "F",  "ENG": "F",  "CM": "AR"},
    "DCR":  {"PM": "F", "PMO": "AR", "SE": "F",  "QA": "F",  "ENG": "F",  "CM": "AR"},
    "PRR":  {"PM": "F", "PMO": "F",  "SE": "F",  "QA": "F",  "ENG": "F",  "CM": "F"},
    "SPR":  {"PM": "F", "PMO": "AR", "SE": "AR", "QA": "F",  "ENG": "AR", "CM": "AR"},
    "ST":   {"PM": "F", "PMO": "AR", "SE": "AR", "QA": "F",  "ENG": "AR", "CM": "AR"},
    "COD":  {"PM": "F", "PMO": "AR", "SE": "AR", "QA": "F",  "ENG": "AR", "CM": "AR"},
    "CSR":  {"PM": "F", "PMO": "AR", "SE": "AR", "QA": "F",  "ENG": "AR", "CM": "AR"},
    # --- Internal / Legacy Compatibility ---
    "SRR":  {"PM": "F", "PMO": "F",  "SE": "F",  "QA": "F",  "ENG": "AR", "CM": "AR"},
    "CDRR": {"PM": "F", "PMO": "F",  "SE": "F",  "QA": "F",  "ENG": "F",  "CM": "F"},
    # --- Feasibility (Table 5, p. 47) ---
    "FSRR": {"PM": "F", "PMO": "AR", "SE": "F",  "QA": "AR", "ENG": "F",  "CM": "AR"},
    "FSS":  {"PM": "F", "PMO": "AR", "SE": "F",  "QA": "AR", "ENG": "F",  "CM": "AR"},
    # --- MRO / BTP / Demonstrator (Tables 6-8, pp. 51-52, 56, 62-63) ---
    # Note: at PORR/FPRR, CM/QA/PMO are kept 'F' for BTP/MRO gate-audit readiness
    # per the BTP Reference Baseline; MFG/MFG-Eng are modeled outside the 6 core agents.
    "PA":   {"PM": "F", "PMO": "AR", "SE": "AR", "QA": "AR", "ENG": "AR", "CM": "AR"},
    "PORR": {"PM": "F", "PMO": "F",  "SE": "AR", "QA": "F",  "ENG": "AR", "CM": "F"},
    "FPRR": {"PM": "F", "PMO": "F",  "SE": "AR", "QA": "F",  "ENG": "AR", "CM": "F"},
    "SPRR": {"PM": "F", "PMO": "AR", "SE": "AR", "QA": "F",  "ENG": "AR", "CM": "AR"},
    "DR":   {"PM": "F", "PMO": "AR", "SE": "F",  "QA": "F",  "ENG": "F",  "CM": "AR"},
    "PCR":  {"PM": "F", "PMO": "AR", "SE": "F",  "QA": "AR", "ENG": "AR", "CM": "AR"},
}

# Exact Table 10 (p. 75) & §2.1.6.1 (p. 23) deliverable lists.
TABLE10_DELIVERABLES: dict[str, dict[str, list[str]]] = {
    "software_ge_1800h": {
        "mandatory_project_level": ["SDP", "SRS", "STP", "STR", "VDD"],
        "non_mandatory_project_level": ["SDD", "STD"],
    },
    "electronics_ge_1800h": {
        "mandatory_project_level": ["Unit/Box/Card Specs", "Electrical ICD", "ATP", "ATR"],
        "non_mandatory_project_level": ["HDP"],
    },
    "ils_in_contract": {
        "mandatory_project_level": ["ILS Management Policy", "ILSP", "MAC", "LORA", "LCC"],
        "non_mandatory_project_level": ["LSA/MEA"],
    },
    "aviation_certification": {
        "mandatory_project_level": [
            "Regulatory Standards Review Report",
            "Certification Application",
            "Certification Plan",
            "Certification Configuration Report",
            "Technical Presentation to Authorities",
            "Authority Compliance Checklist",
        ],
        "non_mandatory_project_level": ["Exceptions Presentation"],
    },
}


def _to_float(value) -> float | None:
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


def _to_bool(value) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    s = str(value).strip().lower()
    if s in ("yes", "true", "1", "y", "required"):
        return True
    if s in ("no", "false", "0", "n", "not required", "n/a"):
        return False
    return None


def _lookup(metadata: dict, candidates: list[str]):
    lowered = {str(k).strip().lower(): v for k, v in (metadata or {}).items()}
    for cand in candidates:
        if cand.lower() in lowered:
            return lowered[cand.lower()]
    for cand in candidates:
        for k_low, val in lowered.items():
            if cand.lower() in k_low:
                return val
    return None


def recommend_lifecycle_model_hint(inputs: dict, scope_text: str = "") -> dict:
    """Deterministic NPI 5.04 lifecycle baseline hint (Code -> LLM -> Code).

    Disambiguates Demonstrator vs. Feasibility below $5M and detects BTP/MRO/Standard
    without overriding user choice — returned as {"suggested_model", "reason"}.
    """
    text = f"{scope_text or ''} {_lookup(inputs, ['Scope_Description']) or ''}".lower()
    budget = _to_float(_lookup(inputs, ["Budget_USD", "Approved_Budget_Baseline_USD", "NRE_USD"])) or 0.0
    hw_mfg = _to_bool(_lookup(inputs, ["Includes_Hardware_Manufacturing", "Hardware_Manufacturing"]))

    has_customer_tdp = any(
        k in text for k in (
            "build-to-print", "built to print", "btp", "customer-owned tdp",
            "customer-owned", "customer released tdp", "existing tdp",
            "no design changes", "no design change", "drawings provided",
            "type certificate", "ship sets", "ship-sets",
        )
    )
    has_serial_prod = any(
        k in text for k in (
            "serial production", "batch production", "production commitment",
            "production contract", "ship sets", "ship-sets", "mass production",
        )
    )
    no_prod_commitment = any(
        k in text for k in (
            "no production commitment", "no serial production", "one-off",
            "no product program", "decision on a product program",
            "not planned for serial",
        )
    )
    is_mro = any(k in text for k in ("mro", "maintenance, repair", "overhaul", "repair and overhaul"))
    has_physical_proto = bool(hw_mfg) or any(
        k in text for k in (
            "prototype", "demonstrator", "demo pod", "flight test",
            "flight demonstration", "wind tunnel", "physical pod",
            "build one ", "design and build", "test aircraft",
        )
    )
    is_paper_study = any(
        k in text for k in (
            "feasibility study", "paper study", "analytical study",
            "trade study only", "concept evaluation only", "no hardware",
        )
    )

    if is_mro and not has_physical_proto:
        return {
            "suggested_model": "MRO",
            "reason": "Scope describes maintenance/repair/overhaul organization against existing literature (Ch. 6).",
        }

    if has_customer_tdp and (has_serial_prod or "no design" in text):
        return {
            "suggested_model": "Build-to-Print (BTP)",
            "reason": "Customer-owned TDP/drawings with no design changes for production (Ch. 7).",
        }

    if has_physical_proto and budget >= DEMONSTRATOR_MIN_INVESTMENT_USD and (budget < STANDARD_PROCESS_BUDGET_USD or no_prod_commitment) and (no_prod_commitment or not has_serial_prod):
        return {
            "suggested_model": "Demonstrator",
            "reason": (
                f"Physical prototype/flight or tunnel demonstration with budget "
                f"${budget:,.0f} (>= $500K, < $5M or no serial production commitment) — "
                "Guide Ch. 8 / p. 60 specifies Demonstrator, not Feasibility."
            ),
        }

    if budget >= STANDARD_PROCESS_BUDGET_USD or (has_serial_prod and not has_customer_tdp):
        return {
            "suggested_model": "Standard Development & Production",
            "reason": f"Budget ${budget:,.0f} >= $5M standard NPI threshold (§2.2) or full R&D with serial production.",
        }

    if is_paper_study or not has_physical_proto:
        return {
            "suggested_model": "Feasibility",
            "reason": "Purely analytical/concept study without building a flight-testable or full one-off physical prototype (Ch. 5).",
        }

    return {
        "suggested_model": "Demonstrator" if budget >= DEMONSTRATOR_MIN_INVESTMENT_USD else "Feasibility",
        "reason": f"Fallback based on physical prototype flag and budget ${budget:,.0f} vs. $500K Demonstrator threshold (p. 60).",
    }


def recommend_gater_tier(metadata: dict) -> str:
    """Apply Guide 5.04 Table 3 (p. 30) Gater selection tier rule."""
    lifecycle = str(_lookup(metadata, ["Lifecycle_Model", "Project_Type"]) or "").lower()
    nre = _to_float(_lookup(metadata, ["NRE_USD", "NRE_Budget_USD", "Budget_USD", "Approved_Budget_Baseline_USD"])) or 0.0
    is_btp_or_mro = any(k in lifecycle for k in ("btp", "build-to-print", "built to print", "mro", "serial"))
    is_dev_or_demo = any(k in lifecycle for k in ("standard", "full", "development", "demonstrator", "demo")) or not is_btp_or_mro
    if is_btp_or_mro and nre >= STANDARD_PROCESS_BUDGET_USD:
        return "Corporate_Approved_List (Table 3: BTP/MRO pre-production >= $5M)"
    if is_dev_or_demo and nre > CORPORATE_GATER_NRE_USD:
        return "Corporate_Approved_List (Table 3: Dev/Demonstrator NRE > $40M)"
    return "Plant_Or_Division (Table 3)"


def evaluate_table10_triggers(metadata: dict) -> dict:
    """Evaluate NPI 5.04 §2.1.6.1 (p. 23), §2.2 (p. 24), Table 3 (p. 30) & Table 10 (p. 75)."""
    sw_hrs = _to_float(_lookup(metadata, ["SW_Work_Hours", "Software_Work_Hours"])) or 0.0
    sw_budget = _to_float(_lookup(metadata, ["SW_Budget_USD", "Software_Budget_USD"])) or 0.0
    el_hrs = _to_float(_lookup(metadata, ["Electronics_Work_Hours", "EL_Work_Hours", "Hardware_Work_Hours"])) or 0.0
    mech_hrs = _to_float(_lookup(metadata, ["Mechanical_Work_Hours", "MECH_Work_Hours", "Mech_Work_Hours"])) or 0.0
    budget = _to_float(_lookup(metadata, ["Budget_USD", "Approved_Budget_Baseline_USD"])) or 0.0

    hw_mfg = _to_bool(_lookup(metadata, ["Includes_Hardware_Manufacturing", "Hardware_Manufacturing"]))
    ils = _to_bool(_lookup(metadata, ["ILS_In_Contract", "ILS_Required"]))
    certif = _to_bool(_lookup(metadata, ["Aviation_Licensing_Required", "Aviation_Certification", "CERTIF_Required"]))

    if sw_budget > SW_BUDGET_HIGH_USD:
        sw_budget_tier = ">$100K (SDP, SRS, STP, STD, STR mandatory)"
    elif sw_budget >= SW_BUDGET_LOW_USD:
        sw_budget_tier = "$50K-$100K (SDP, SRS mandatory)"
    elif sw_budget > 0:
        sw_budget_tier = "<$50K (no mandatory SW docs)"
    else:
        sw_budget_tier = "not_specified"

    return {
        "sw_work_hours": sw_hrs,
        "sw_budget_usd": sw_budget,
        "sw_budget_tier": sw_budget_tier,
        "electronics_work_hours": el_hrs,
        "mechanical_work_hours": mech_hrs,
        "budget_usd": budget,
        "sw_ge_1800_hrs": sw_hrs >= WORK_HOURS_THRESHOLD,
        "electronics_ge_1800_hrs": el_hrs >= WORK_HOURS_THRESHOLD,
        "mechanical_ge_1800_hrs": mech_hrs >= WORK_HOURS_THRESHOLD,
        "hardware_manufacturing": bool(hw_mfg) if hw_mfg is not None else False,
        "ils_required": bool(ils) if ils is not None else False,
        "aviation_certification": bool(certif) if certif is not None else False,
        "standard_npi_mandatory": budget >= STANDARD_PROCESS_BUDGET_USD,
        "gater_tier": recommend_gater_tier(metadata),
    }


def is_conditional_trigger_met(
    trigger_rule: str | None,
    triggers: dict,
    artifact_name: str = "",
) -> tuple[bool, str]:
    """Determine whether a Mandatory_Conditional deliverable is triggered under Table 10.

    Returns (triggered, reason). Inspects Trigger_Rule (and Artifact_Name fallback)
    for SW/Electronics/Mechanical >=1,800 hrs, Hardware, ILS, and Aviation/CERTIF.
    If no specific trigger keyword is present, falls back to SW >= 1,800 hrs for
    backward compatibility with legacy workbooks.
    """
    rule_low = str(trigger_rule or "").strip().lower()
    hint = rule_low if rule_low else str(artifact_name or "").lower()

    if "ils" in hint or "logistic" in hint:
        return triggers["ils_required"], "ILS_In_Contract"
    if any(k in hint for k in ("aviation", "certif", "licens", "airworth")):
        return triggers["aviation_certification"], "Aviation_Licensing_Required"
    if any(k in hint for k in ("electron", "hardware dev", "hdp", "pcb", "fpga", "asic")):
        return triggers["electronics_ge_1800_hrs"], "Electronics_Work_Hours>=1800"
    if any(k in hint for k in ("mechan", "mech", "structural", "cad")):
        return triggers["mechanical_ge_1800_hrs"], "Mechanical_Work_Hours>=1800"
    if any(k in hint for k in ("manufactur", "production")):
        return triggers["hardware_manufacturing"], "Includes_Hardware_Manufacturing"
    if any(k in hint for k in ("sw ", "sw_", "software", "sdp", "sdd", "std", "str", "vdd")):
        return triggers["sw_ge_1800_hrs"], "SW_Work_Hours>=1800"

    return triggers["sw_ge_1800_hrs"], "SW_Work_Hours>=1800"


def build_lifecycle_baselines_summary() -> str:
    """Concise multi-lifecycle reference anchor text for the TAILORING agent prompt."""
    lines = [
        "OFFICIAL NPI 5.04 LIFECYCLE REFERENCE BASELINES (anchors — adapt to Scope_Description & Risk_Level, justify every deviation):"
    ]
    for model, info in LIFECYCLE_MODELS.items():
        gates_str = " -> ".join(info["gates"])
        lines.append(
            f"- {model} ({info['guide_ref']}; Approver: {info['approver']}; Mandatory: {info['mandatory_threshold']}): "
            f"{gates_str}. {info['focus']}"
        )
    lines.append(
        "- Note: Rapid Development process was officially canceled in v5.00 (p. 2, p. 44); "
        "use Demonstrator or tailored Standard Development instead."
    )
    lines.append(
        "- v5.04 addition (p. 2): integrate knowledge retention & IP protection (שימור ידע וקניין רוחני) "
        "at Proposal, Evaluation, and Detailed Design gates."
    )
    return "\n".join(lines)
