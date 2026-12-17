"""The rules engine (backend/rules.py) at its limits. Expected values are worked out by hand from the brief."""

import pytest

from backend import rules

POLICY = {
    "start_date": "2026-01-01",
    "end_date": "2026-12-31",
    "idv_inr": 400_000,
    "ncb_percent": 20,
    "base_od_premium_inr": 10_000,
    "zero_dep_addon": False,
}
CLAIM = {"claim_id": "T-1", "claim_type": "accident", "incident_date": "2026-06-15", "reported_at": "2026-06-15T10:00:00"}


def line(part, amount):
    return {"item": part, "part_type": part, "amount_inr": amount}


# ---------- car age and depreciation ----------


@pytest.mark.parametrize(
    "start, end, months",
    [
        ("2026-01-15", "2026-07-14", 5),  # the 15th isn't reached yet
        ("2026-01-15", "2026-07-15", 6),
        ("2026-01-31", "2026-02-28", 0),  # a month counts only when the day is reached
        ("2026-05-01", "2026-04-01", 0),  # never negative
    ],
)
def test_full_months(start, end, months):
    assert rules.months_between(start, end) == months


@pytest.mark.parametrize(
    "months, rate",
    [
        (0, 0.00),
        (6, 0.00),
        (7, 0.05),
        (12, 0.05),
        (13, 0.10),
        (24, 0.10),
        (25, 0.15),
        (36, 0.15),
        (37, 0.25),
        (48, 0.25),
        (49, 0.35),
        (60, 0.35),
        (61, 0.40),
        (200, 0.40),
    ],
)
def test_metal_rate_on_both_sides_of_every_limit(months, rate):
    year, month = divmod(months, 12)
    assert rules.metal_depreciation("2000-01-10", f"{2000 + year}-{month + 1:02d}-10") == rate


@pytest.mark.parametrize(
    "part, payable",
    [
        ("plastic", 5000),
        ("rubber", 5000),
        ("fibreglass", 7000),
        ("glass", 10000),
        ("paint", 7500),
        ("labour", 10000),
    ],
)
def test_fixed_rates(part, payable):
    r = rules.calculate_payout([line(part, 10_000)], 400_000, "2020-01-01", "2026-01-01")
    assert r.lines[0].payable_inr == payable
    assert r.payable_inr == payable - 1000


def test_half_a_rupee_rounds_up():
    r = rules.calculate_payout([line("plastic", 1001), line("plastic", 1003)], 400_000, "2020-01-01", "2026-01-01")
    assert [x.payable_inr for x in r.lines] == [501, 502]


def test_an_unknown_part_is_paid_in_full_and_marked_for_a_person():
    r = rules.calculate_payout([line("carpet", 2000)], 400_000, "2020-01-01", "2026-01-01")
    assert r.payable_inr == 1000
    assert "A surveyor checks it" in r.lines[0].why


# ---------- payout limits ----------


def test_deductible_never_makes_the_payout_negative():
    assert rules.calculate_payout([line("glass", 999)], 400_000, "2020-01-01", "2026-01-01").payable_inr == 0
    assert rules.calculate_payout([], 400_000, "2020-01-01", "2026-01-01").payable_inr == 0


def test_payout_stops_at_the_insured_value():
    at_limit = rules.calculate_payout([line("glass", 401_000)], 400_000, "2020-01-01", "2026-01-01")
    over = rules.calculate_payout([line("glass", 401_001)], 400_000, "2020-01-01", "2026-01-01")
    assert (at_limit.payable_inr, at_limit.capped) == (400_000, False)
    assert (over.payable_inr, over.capped) == (400_000, True)
    assert "capped at IDV" in over.why_summary


def test_zero_dep_removes_every_deduction():
    r = rules.calculate_payout([line("plastic", 10_000), line("metal", 10_000)], 400_000, "2000-01-01", "2026-01-01", zero_dep_applies=True)
    assert r.payable_inr == 19_000
    assert r.zero_dep_applied


@pytest.mark.parametrize(
    "n, text", [(0, "₹0"), (999, "₹999"), (1000, "₹1,000"), (100_000, "₹1,00,000"), (1_599_000, "₹15,99,000"), (-2500, "-₹2,500")]
)
def test_indian_number_format(n, text):
    assert rules.inr(n) == text


# ---------- documents ----------


@pytest.mark.parametrize(
    "claim_type, docs",
    [
        ("accident", ["RC", "DRIVING_LICENCE", "REPAIR_ESTIMATE", "PHOTOS"]),
        ("theft", ["RC", "DRIVING_LICENCE", "FIR", "BOTH_KEYS"]),
        ("flood", ["RC", "PHOTOS", "REPAIR_ESTIMATE"]),
        ("glass", ["RC", "PHOTOS", "REPAIR_ESTIMATE"]),
        ("fire", ["RC", "PHOTOS", "REPAIR_ESTIMATE"]),
    ],
)
def test_documents_per_claim_type(claim_type, docs):
    assert rules.missing_documents(claim_type, []) == docs
    assert rules.missing_documents(claim_type, docs) == []
    assert rules.missing_documents(claim_type, docs[1:]) == docs[:1]


# ---------- flags ----------


def flags(payout=5000, gross=6000, approved=0, siblings=(), policy=None, **claim):
    return rules.compute_flags({**POLICY, **(policy or {})}, {**CLAIM, **claim}, list(siblings), payout, gross, approved)


def test_no_flags_on_an_ordinary_claim():
    assert flags() == []


@pytest.mark.parametrize("incident, early", [("2026-01-15", True), ("2026-01-16", False)])  # day 14 and day 15
def test_early_claim(incident, early):
    assert ("EARLY_CLAIM" in flags(incident_date=incident, reported_at=incident)) is early


@pytest.mark.parametrize("reported, late", [("2026-06-22T23:59:00", False), ("2026-06-23T00:01:00", True)])  # 7 and 8 days
def test_late_intimation(reported, late):
    assert ("LATE_INTIMATION" in flags(reported_at=reported)) is late


@pytest.mark.parametrize(
    "other, status, duplicate",
    [
        ("2026-06-18", "APPROVED", True),
        ("2026-06-12", "NEW", True),
        ("2026-06-19", "APPROVED", False),
        ("2026-06-15", "REJECTED", False),
        ("2026-06-15", "AUTO_CLOSED", False),
    ],
)
def test_duplicate_suspected(other, status, duplicate):
    assert ("DUPLICATE_SUSPECTED" in flags(siblings=[{"incident_date": other, "status": status}])) is duplicate


def test_total_loss_is_more_than_75_percent_of_the_insured_value():
    assert "TOTAL_LOSS_CANDIDATE" not in flags(gross=300_000)
    assert "TOTAL_LOSS_CANDIDATE" in flags(gross=300_001)
    assert "TOTAL_LOSS_CANDIDATE" not in flags(gross=300_001, claim_type="theft")


def test_high_value_is_more_than_one_lakh():
    assert "HIGH_VALUE" not in flags(payout=100_000)
    assert "HIGH_VALUE" in flags(payout=100_001)


def test_zero_dep_is_used_up_after_two_approved_claims():
    zero_dep = {"zero_dep_addon": True}
    assert "ZERO_DEP_EXHAUSTED" not in flags(approved=1, policy=zero_dep)
    assert "ZERO_DEP_EXHAUSTED" in flags(approved=2, policy=zero_dep)
    assert "ZERO_DEP_EXHAUSTED" not in flags(approved=2)


# ---------- exclusions and triage ----------


@pytest.mark.parametrize(
    "declaration, excluded",
    [
        ({}, False),
        ({"cause": "collision"}, False),
        ({"driver_had_valid_licence": False}, True),
        ({"alcohol_involved": True}, True),
        ({"commercial_use": True}, True),
        ({"cause": "mechanical_breakdown"}, True),
        ({"cause": "electrical_breakdown"}, True),
        ({"cause": "wear_tear"}, True),
    ],
)
def test_exclusions(declaration, excluded):
    assert bool(rules.exclusion_applies(declaration)) is excluded


def triage(payout=10_000, flags=(), missing=(), network=True, declarations=None, **claim):
    status, reason = rules.triage(POLICY, {**CLAIM, **claim}, declarations or {}, payout, list(flags), list(missing), network)
    return status, reason.split(":")[0]


@pytest.mark.parametrize("incident, inside", [("2025-12-31", False), ("2026-01-01", True), ("2026-12-31", True), ("2027-01-01", False)])
def test_r1_cover_includes_its_first_and_last_day(incident, inside):
    assert (triage(incident_date=incident)[1] != "R1") is inside


def test_each_rule_gives_its_own_result():
    assert triage(declarations={"alcohol_involved": True}) == ("REJECT_RECOMMENDED", "R2")
    assert triage(missing=["RC"]) == ("DOCS_PENDING", "R3")
    assert triage(claim_type="theft") == ("SENIOR_REVIEW", "R4")
    assert triage(flags=["TOTAL_LOSS_CANDIDATE"]) == ("SENIOR_REVIEW", "R4")
    assert triage(flags=["HIGH_VALUE"]) == ("SENIOR_REVIEW", "R4")
    for flag in ("EARLY_CLAIM", "LATE_INTIMATION", "DUPLICATE_SUSPECTED"):
        assert triage(flags=[flag]) == ("MANUAL_REVIEW", "R5")
    assert triage(flags=["ZERO_DEP_EXHAUSTED"]) == ("FAST_TRACK_APPROVED", "R7")  # this flag alone doesn't stop a claim


def test_r6_the_customer_decides_only_below_the_bonus_at_stake():
    assert triage(payout=1999) == ("CUSTOMER_CONFIRMATION_PENDING", "R6")  # the bonus at stake is 20% of 10,000
    assert triage(payout=2000) == ("FAST_TRACK_APPROVED", "R7")


def test_r7_and_r8_limits():
    assert triage(payout=25_000) == ("FAST_TRACK_APPROVED", "R7")
    assert triage(payout=25_001) == ("MANUAL_REVIEW", "R8")
    assert triage(payout=25_000, network=False) == ("MANUAL_REVIEW", "R8")


def test_first_match_wins():
    """Give a claim every problem at once, then remove them one by one."""
    everything = {
        "incident_date": "2027-02-01",
        "declarations": {"alcohol_involved": True},
        "missing": ["RC"],
        "flags": ["HIGH_VALUE", "EARLY_CLAIM"],
        "payout": 100,
        "network": False,
    }
    order = []
    for fix in (
        {},
        {"incident_date": "2026-06-15"},
        {"declarations": {}},
        {"missing": []},
        {"flags": ["EARLY_CLAIM"]},
        {"flags": []},
        {"payout": 5000},
        {"network": True},
    ):
        everything.update(fix)
        order.append(triage(**everything)[1])
    assert order == ["R1", "R2", "R3", "R4", "R5", "R6", "R8", "R7"]


# ---------- messages ----------


@pytest.mark.parametrize(
    "status, templates",
    [
        ("DOCS_PENDING", ["ACK", "DOCS_MISSING"]),
        ("FAST_TRACK_APPROVED", ["ACK", "APPROVED"]),
        ("CUSTOMER_CONFIRMATION_PENDING", ["ACK", "NCB_ADVISORY"]),
        ("MANUAL_REVIEW", ["ACK"]),
        ("REJECT_RECOMMENDED", ["ACK"]),
    ],
)
def test_messages_and_no_automatic_rejection(status, templates):
    assert [n["template"] for n in rules.build_notifications(CLAIM, status, ["RC"], 5000, 2000)] == templates
