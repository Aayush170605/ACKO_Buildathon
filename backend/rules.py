"""Payout calculation (Part A rules) — plain Python, no LLM. Shared by preview + Level 2 triage."""

from dataclasses import dataclass

DEDUCTIBLE = 1000

# part_type -> depreciation rate (metal depends on car age)
DEPRECIATION = {
    "plastic": 0.50,  # plastic, rubber
    "rubber": 0.50,
    "fibreglass": 0.30,
    "glass": 0.00,
    "paint": 0.25,
    "labour": 0.00,
}

# car age (full months) -> metal depreciation
METAL_DEPRECIATION = [
    (6, 0.00),
    (12, 0.05),
    (24, 0.10),
    (36, 0.15),
    (48, 0.25),
    (60, 0.35),
]
METAL_DEPRECIATION_OVER_60 = 0.40


def months_between(start: str, end: str) -> int:
    """Full months from start date to end date; a month counts only when the day is reached."""
    sy, sm, sd = map(int, start.split("-"))
    ey, em, ed = map(int, end.split("-"))
    months = (ey - sy) * 12 + (em - sm)
    if ed < sd:
        months -= 1
    return max(months, 0)


def metal_depreciation(first_registration_date: str, incident_date: str) -> float:
    age = months_between(first_registration_date, incident_date)
    for max_months, rate in METAL_DEPRECIATION:
        if age <= max_months:
            return rate
    return METAL_DEPRECIATION_OVER_60


@dataclass
class LineBreakdown:
    item: str
    part_type: str
    amount_inr: int
    dep_rate: float
    payable_inr: int
    why: str  # plain-words explanation for the "why?" link


@dataclass
class PayoutResult:
    lines: list[LineBreakdown]
    deductible: int
    gross_inr: int
    payable_inr: int
    idv_inr: int
    capped: bool  # hit the IDV cap
    zero_dep_applied: bool
    why_summary: str


def calculate_payout(
    estimate: list[dict],
    idv_inr: int,
    first_registration_date: str,
    incident_date: str,
    zero_dep_applies: bool = False,
) -> PayoutResult:
    """Estimate -> payable. Theft handled separately (IDV - deductible)."""
    lines: list[LineBreakdown] = []
    total = 0
    gross = 0
    for line in estimate:
        amount = int(line.get("amount_inr", 0))
        part = line.get("part_type", "").lower()
        gross += amount
        if zero_dep_applies:
            rate = 0.0
            why = "The zero-dep add-on applies, so nothing comes off for wear. It covers the first 2 approved claims of each policy year."
        elif part == "metal":
            rate = metal_depreciation(first_registration_date, incident_date)
            age = months_between(first_registration_date, incident_date)
            off = f"{round(rate * 100)}% comes off" if rate else "nothing comes off yet"
            why = f"Metal loses value as the car gets older. On the day it happened this car was {age} full months old, so {off}."
        elif part in DEPRECIATION:
            rate = DEPRECIATION[part]
            why = f"{part.capitalize()} always loses {round(rate * 100)}% for wear, whatever the car's age." if rate else f"Nothing comes off {part}."
        else:
            rate = 0.0
            why = "We don't know this kind of part, so nothing came off. A surveyor checks it."
        pct = round(rate * 100)
        payable = (amount * (100 - pct) + 50) // 100  # integer maths, .5 rounds up
        total += payable
        lines.append(LineBreakdown(line.get("item", ""), part, amount, rate, payable, why))
    payable_total = max(0, min(total - DEDUCTIBLE, idv_inr))
    capped = total - DEDUCTIBLE > idv_inr
    summary = (
        f"Sum after depreciation {inr(total)} − deductible {inr(DEDUCTIBLE)}"
        + (f", capped at IDV {inr(idv_inr)}" if capped else "")
        + f" = {inr(payable_total)}"
    )
    return PayoutResult(lines, DEDUCTIBLE, gross, payable_total, idv_inr, capped, zero_dep_applies, summary)


def inr(n: int) -> str:
    """₹ with Indian digit grouping: 1599000 -> ₹15,99,000."""
    n = int(n)
    sign, n = ("-" if n < 0 else ""), abs(n)
    s = str(n)
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        groups: list[str] = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        s = ",".join(([head] if head else []) + groups) + "," + tail
    return f"{sign}₹{s}"


# ---------- B1: documents required by claim type ----------

DOCS_BY_TYPE = {
    "accident": ["RC", "DRIVING_LICENCE", "REPAIR_ESTIMATE", "PHOTOS"],
    "theft": ["RC", "DRIVING_LICENCE", "FIR", "BOTH_KEYS"],
    "flood": ["RC", "PHOTOS", "REPAIR_ESTIMATE"],
    "glass": ["RC", "PHOTOS", "REPAIR_ESTIMATE"],
    "fire": ["RC", "PHOTOS", "REPAIR_ESTIMATE"],
}


def missing_documents(claim_type: str, submitted: list[str]) -> list[str]:
    """Required docs for this claim type that the customer hasn't ticked."""
    required = DOCS_BY_TYPE.get(claim_type, [])
    have = set(submitted)
    return [d for d in required if d not in have]


# what a customer calls each document
DOC_NAMES = {
    "RC": "registration certificate (RC)",
    "DRIVING_LICENCE": "driving licence",
    "REPAIR_ESTIMATE": "garage's repair estimate",
    "PHOTOS": "photos of the damage",
    "FIR": "police FIR",
    "BOTH_KEYS": "both car keys",
}


def name_documents(codes: list[str]) -> str:
    """["RC", "FIR"] -> "registration certificate (RC) and police FIR", for messages to customers."""
    names = [DOC_NAMES.get(c, c) for c in codes]
    return " and ".join([", ".join(names[:-1]), names[-1]]) if len(names) > 1 else "".join(names)


# ---------- M-9: NCB ----------


def ncb_at_stake(policy: dict) -> int:
    """NCB discount the customer would lose at renewal if this claim is paid."""
    return round(policy["ncb_percent"] * policy["base_od_premium_inr"] / 100)


# ---------- B2: flags, computed on every new claim ----------


def days_between(d1: str, d2: str) -> int:
    from datetime import date

    y1, m1, dd1 = map(int, d1.split("-"))
    y2, m2, dd2 = map(int, d2.split("-"))
    return (date(y2, m2, dd2) - date(y1, m1, dd1)).days


def compute_flags(
    policy: dict,
    claim: dict,
    siblings: list[dict],  # other claims on the same policy
    payout_inr: int,
    gross_inr: int,
    approved_count_this_year: int,
) -> list[str]:
    flags: list[str] = []

    # EARLY_CLAIM: incident less than 15 days after policy start_date
    if days_between(policy["start_date"], claim["incident_date"]) < 15:
        flags.append("EARLY_CLAIM")

    # LATE_INTIMATION: reported_at date more than 7 days after incident_date
    if days_between(claim["incident_date"], claim["reported_at"][:10]) > 7:
        flags.append("LATE_INTIMATION")

    # DUPLICATE_SUSPECTED: another claim on same policy (not REJECTED/AUTO_CLOSED)
    # with an incident date within 3 days of this one
    for other in siblings:
        if other["status"] in ("REJECTED", "AUTO_CLOSED"):
            continue
        if abs(days_between(other["incident_date"], claim["incident_date"])) <= 3:
            flags.append("DUPLICATE_SUSPECTED")
            break

    # TOTAL_LOSS_CANDIDATE: not theft, gross estimate (before depreciation) > 75% of IDV
    if claim["claim_type"] != "theft" and gross_inr > 0.75 * policy["idv_inr"]:
        flags.append("TOTAL_LOSS_CANDIDATE")

    # HIGH_VALUE: estimated payout more than ₹1,00,000
    if payout_inr > 100000:
        flags.append("HIGH_VALUE")

    # ZERO_DEP_EXHAUSTED: policy has zero-dep but 2 approved claims already this policy year
    if policy["zero_dep_addon"] and approved_count_this_year >= 2:
        flags.append("ZERO_DEP_EXHAUSTED")

    return flags


# ---------- M-6: exclusions ----------

EXCLUSION_CAUSES = {"mechanical_breakdown", "electrical_breakdown", "wear_tear"}


def exclusion_applies(declarations: dict) -> str | None:
    """Returns the exclusion reason if any M-6 exclusion applies, else None."""
    if not declarations.get("driver_had_valid_licence", True):
        return "driver had no valid licence"
    if declarations.get("alcohol_involved"):
        return "alcohol or drugs were involved"
    if declarations.get("commercial_use"):
        return "private car used commercially"
    if declarations.get("cause") in EXCLUSION_CAUSES:
        return f"cause was {declarations['cause'].replace('_', ' ')}"
    return None


# ---------- B3: triage, first match wins ----------


def triage(
    policy: dict,
    claim: dict,
    declarations: dict,
    payout_inr: int,
    flags: list[str],
    missing: list[str],
    garage_network: bool,
) -> tuple[str, str]:
    """Returns (status, engine_reason). Caller handles payout 0 + NCB_ADVISORY side effects."""
    ncb = ncb_at_stake(policy)

    # R1: policy not active on the incident date (M-7)
    if not (policy["start_date"] <= claim["incident_date"] <= policy["end_date"]):
        return "REJECT_RECOMMENDED", (
            f"R1: policy not active on {claim['incident_date']} (cover {policy['start_date']} → {policy['end_date']}) → reject recommended, payout ₹0"
        )
    # R2: any exclusion applies (M-6)
    why = exclusion_applies(declarations)
    if why:
        return "REJECT_RECOMMENDED", f"R2: exclusion — {why} → reject recommended, payout ₹0"
    # R3: any required document missing
    if missing:
        return "DOCS_PENDING", (f"R3: missing {', '.join(missing)} (needed for {claim['claim_type']} claims) → docs pending")
    # R4: theft, total-loss candidate, or high value
    if claim["claim_type"] == "theft" or "TOTAL_LOSS_CANDIDATE" in flags or "HIGH_VALUE" in flags:
        why = (
            "theft"
            if claim["claim_type"] == "theft"
            else "gross estimate over 75% of IDV (total-loss candidate)"
            if "TOTAL_LOSS_CANDIDATE" in flags
            else f"payout {inr(payout_inr)} > ₹1,00,000"
        )
        return "SENIOR_REVIEW", f"R4: {why} → senior review · payout {inr(payout_inr)}"
    # R5: early claim, late intimation or duplicate suspected
    r5 = {
        "EARLY_CLAIM": "early claim (< 15 days after policy start)",
        "LATE_INTIMATION": "late intimation (reported > 7 days after incident)",
        "DUPLICATE_SUSPECTED": "possible duplicate (another claim within 3 days)",
    }
    hits = [r5[f] for f in r5 if f in flags]
    if hits:
        return "MANUAL_REVIEW", f"R5: {', '.join(hits)} → manual review · payout {inr(payout_inr)}"
    # R6: NCB at stake > 0 and payout < NCB at stake — the customer decides
    if ncb > 0 and payout_inr < ncb:
        return "CUSTOMER_CONFIRMATION_PENDING", (f"R6: payout {inr(payout_inr)} < {inr(ncb)} no-claim bonus at stake → customer decides")
    return after_customer_ok(payout_inr, garage_network)


def after_customer_ok(payout_inr: int, garage_network: bool) -> tuple[str, str]:
    """R7/R8. Also used when a customer chooses to go ahead after the R6 NCB advisory."""
    # R7: payout ≤ ₹25,000 and network garage
    if payout_inr <= 25000 and garage_network:
        return "FAST_TRACK_APPROVED", f"R7: payout {inr(payout_inr)} ≤ ₹25,000, network garage → fast track"
    # R8: anything else
    why = "payout over ₹25,000" if payout_inr > 25000 else "non-network garage"
    return "MANUAL_REVIEW", f"R8: {why} (payout {inr(payout_inr)}) → manual review"


# ---------- B4: notifications ----------


def build_notifications(claim: dict, status: str, missing: list[str], payout_inr: int, ncb: int) -> list[dict]:
    """(template, to_role, message) rows for the outbox. Rejections are never written here."""
    out = [{"template": "ACK", "to_role": "customer", "message": f"Claim {claim['claim_id']} received. We're on it."}]
    if status == "DOCS_PENDING":
        out.append(
            {
                "template": "DOCS_MISSING",
                "to_role": "customer",
                "message": f"Please send us your {name_documents(missing)}, so we can move your claim ahead.",
            }
        )
    if status == "FAST_TRACK_APPROVED":
        out.append(
            {
                "template": "APPROVED",
                "to_role": "customer",
                "message": f"Good news: your claim is approved for {inr(payout_inr)}. The cashless repair can start.",
            }
        )
    if status == "CUSTOMER_CONFIRMATION_PENDING":
        out.append(
            {
                "template": "NCB_ADVISORY",
                "to_role": "customer",
                "message": (
                    f"Claiming {inr(payout_inr)} would cost you {inr(ncb)} in no-claim bonus at renewal. "
                    f"Many people pay small repairs themselves. It's your call: continue or withdraw."
                ),
            }
        )
    return out
