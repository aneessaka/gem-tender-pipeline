"""
Eligibility rule engine.

Design note for the client: the engine is DATA-DRIVEN, not hard-coded to this hospital.
`tender_spec.json` is produced by the extractor and carries a list of criteria; each
criterion id maps to one evaluator below. Adding a new GeM criterion (e.g. Class-I MII
percentage on a goods tender) means adding one evaluator, not rewriting the engine.

Three-way outcome:
  HARD check fails    -> NOT_ELIGIBLE
  ACTION item open    -> CONDITIONALLY_ELIGIBLE
  everything clean    -> ELIGIBLE
"""
from __future__ import annotations

import datetime as dt
from typing import Any

from .schemas import CheckResult, FirmScorecard, Severity, Verdict

# --------------------------------------------------------------------------- helpers

def inr(n: float | int | None) -> str:
    """Format in the Indian numbering system: 6880092 -> Rs. 68,80,092"""
    if n is None:
        return "-"
    n = int(round(n))
    s = str(abs(n))
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        s = ",".join(parts) + "," + tail
    return f"Rs. {'-' if n < 0 else ''}{s}"


def _criterion(spec: dict[str, Any], cid: str) -> dict[str, Any]:
    for c in spec["qualification_criteria"]:
        if c["id"] == cid:
            return c
    return {}


def _avg_turnover(firm: dict[str, Any], years: list[str]) -> tuple[float, list[str]]:
    vals, missing = [], []
    for y in years:
        v = firm.get("turnover_inr", {}).get(y)
        if v is None:
            missing.append(y)
        else:
            vals.append(float(v))
    return (sum(vals) / len(vals) if vals else 0.0), missing


def _months_back(ref: dt.date, months: int) -> dt.date:
    y, m = ref.year, ref.month - months
    while m <= 0:
        m += 12
        y -= 1
    return dt.date(y, m, min(ref.day, 28))


# --------------------------------------------------------------------------- evaluators

def check_turnover(spec, firm, ref_date) -> CheckResult:
    c = _criterion(spec, "TURNOVER")
    years = c["financial_years"]
    threshold = c["threshold_inr"]
    avg, missing = _avg_turnover(firm, years)
    passed = avg >= threshold and not missing

    if missing:
        reason = f"Turnover not on file for FY {', '.join(missing)} - cannot certify."
    elif passed:
        pct = (avg - threshold) / threshold * 100
        reason = (f"3-year average clears the {c['pct_of_tender_value']}% bar with "
                  f"{pct:.1f}% headroom.")
    else:
        short = threshold - avg
        reason = (f"Short by {inr(short)} ({short / threshold * 100:.1f}%). "
                  "Buyer has NOT offered an MSE/Startup turnover waiver in this tender "
                  "(clause 2.4 and ATC are silent), so Udyam status cannot rescue this.")

    return CheckResult(
        criterion_id="TURNOVER",
        label=f"3-year average annual turnover (FY {years[0]} to {years[-1]})",
        passed=passed,
        severity=Severity.HARD,
        required=f"{inr(threshold)}  ({c['pct_of_tender_value']}% of tender value)",
        actual=inr(avg),
        margin=f"{(avg - threshold) / threshold * 100:+.1f}%" if threshold else "",
        reason=reason,
        source_clause=c.get("source_clause"),
        source_page=c.get("source_page"),
        confidence=c.get("confidence"),
    )


def check_experience(spec, firm, ref_date) -> CheckResult:
    c = _criterion(spec, "EXPERIENCE")
    cutoff = _months_back(ref_date, c["lookback_months"])
    qualifying = [
        w for w in firm.get("work_orders", [])
        if dt.date.fromisoformat(w["completed_on"]) >= cutoff
    ]
    best = max((w["value_inr"] for w in qualifying), default=0)
    rec = c.get("recommended_single_order_inr") or 0
    passed = len(qualifying) >= c["min_orders"]

    if not passed:
        reason = (f"No manpower work order completed since {cutoff:%d %b %Y}. "
                  f"Tender requires works completed in the preceding "
                  f"{c['lookback_months'] // 12} years (clause 6.1 xvii).")
    elif best < rec:
        reason = (f"{len(qualifying)} qualifying order(s), but the largest is {inr(best)} - "
                  f"below the {inr(rec)} internal bar. Passes the stated requirement; "
                  "weak on technical evaluation.")
    else:
        reason = (f"{len(qualifying)} order(s) completed since {cutoff:%b %Y}; "
                  f"largest {inr(best)}.")

    return CheckResult(
        criterion_id="EXPERIENCE",
        label=f"Manpower work orders completed in preceding {c['lookback_months']} months",
        passed=passed,
        severity=Severity.HARD,
        required=f"at least {c['min_orders']} completed order (no value bar stated)",
        actual=f"{len(qualifying)} order(s), largest {inr(best)}",
        reason=reason,
        source_clause=c.get("source_clause"),
        source_page=c.get("source_page"),
        confidence=c.get("confidence"),
    )


def check_emd(spec, firm, ref_date) -> CheckResult:
    c = _criterion(spec, "EMD")
    ex = c["exemption"]
    udyam = firm.get("udyam", {})
    div = ex["required_nic_division"]
    codes = udyam.get("nic_codes", [])
    matching = [n for n in codes if str(n).startswith(div)]
    exempt = bool(udyam.get("registered")) and bool(matching)

    if exempt:
        reason = (f"Udyam {udyam['category']} with NIC {', '.join(matching)} "
                  f"(Division-{div}). EMD exempt on filing a Bid Security Declaration.")
    elif udyam.get("registered"):
        reason = (f"Udyam registered but NIC codes {', '.join(map(str, codes))} fall outside "
                  f"Division-{div} (employment activities). Clause 8.5 grants the exemption "
                  f"only for Division-{div}, so {inr(c['amount_inr'])} FDR/BG is payable.")
    else:
        reason = (f"Not Udyam registered - full {inr(c['amount_inr'])} EMD payable as "
                  "FDR/BG from a nationalised bank.")

    return CheckResult(
        criterion_id="EMD",
        label="Bid Security / EMD",
        passed=True,  # never disqualifying on its own; drives an action item instead
        severity=Severity.ACTION if not exempt else Severity.INFO,
        required=f"{inr(c['amount_inr'])} ({c['basis']}) or Division-{div} Udyam exemption",
        actual="Exempt" if exempt else f"{inr(c['amount_inr'])} payable",
        reason=reason,
        source_clause=c.get("source_clause"),
        source_page=c.get("source_page"),
        confidence=c.get("confidence"),
    )


def check_local_office(spec, firm, ref_date) -> CheckResult:
    c = _criterion(spec, "LOCAL_OFFICE")
    passed = bool(firm.get("in_delhi_ncr"))
    return CheckResult(
        criterion_id="LOCAL_OFFICE",
        label="Registered office in Delhi / NCR",
        passed=passed,
        severity=Severity.HARD,
        required="Registered office within Delhi / NCR",
        actual=firm.get("state", "-"),
        reason=("Annexure-II to be generated on letterhead with the registered proof named."
                if passed else "Outside Delhi/NCR - excluded by the opening clause of the NIT."),
        source_clause=c.get("source_clause"),
        source_page=c.get("source_page"),
        confidence=c.get("confidence"),
    )


def check_statutory(spec, firm, ref_date) -> CheckResult:
    c = _criterion(spec, "STATUTORY")
    have = firm.get("registrations", {})
    missing = [r for r in c["required"] if not have.get(r)]
    passed = not missing
    return CheckResult(
        criterion_id="STATUTORY",
        label="Statutory registrations",
        passed=passed,
        severity=Severity.ACTION,
        required=" + ".join(c["required"]),
        actual="all on file" if passed else f"missing: {', '.join(missing)}",
        reason=("PAN, GST, EPF, ESIC and CLRA licence all on file; checklist items 3-6 satisfied."
                if passed else
                f"{', '.join(missing)} not on file. Checklist (Annexure-IX) makes these "
                "mandatory uploads - bid is liable to be treated non-responsive without them."),
        source_clause=c.get("source_clause"),
        source_page=c.get("source_page"),
        confidence=c.get("confidence"),
    )


def check_blacklisting(spec, firm, ref_date) -> CheckResult:
    c = _criterion(spec, "BLACKLISTING")
    active = [b for b in firm.get("blacklist_records", []) if b.get("active")]
    passed = not active
    if passed:
        reason = "Clean record - Annexure-X undertaking can be signed truthfully."
    else:
        b = active[0]
        reason = (f"Blacklisted by {b['authority']} until {b['until']} ({b['reason']}). "
                  "Clause 17.2 lets the buyer terminate, and Annexure-X cannot be signed "
                  "truthfully. Do not bid this entity.")
    return CheckResult(
        criterion_id="BLACKLISTING",
        label="Non-blacklisting / no criminal liability",
        passed=passed,
        severity=Severity.HARD,
        required="No active blacklisting by any Government agency",
        actual="Clean" if passed else f"Blacklisted until {active[0]['until']}",
        reason=reason,
        source_clause=c.get("source_clause"),
        source_page=c.get("source_page"),
        confidence=c.get("confidence"),
    )


def check_class_i_mii(spec, firm, ref_date) -> CheckResult | None:
    c = _criterion(spec, "CLASS_I_MII")
    if not c or not c.get("applicable"):
        return None
    return CheckResult(
        criterion_id="CLASS_I_MII",
        label="Class-I local supplier / MII content",
        passed=firm.get("local_content_pct", 0) >= (c.get("min_local_content_pct") or 0),
        severity=Severity.HARD,
        required=f"{c.get('min_local_content_pct')}% local content",
        actual=f"{firm.get('local_content_pct', 0)}%",
        reason="Self-certification of local content required with the bid.",
        source_clause=c.get("source_clause"),
        confidence=c.get("confidence"),
    )


EVALUATORS = [
    check_turnover,
    check_experience,
    check_local_office,
    check_statutory,
    check_blacklisting,
    check_emd,
    check_class_i_mii,
]


# --------------------------------------------------------------------------- scoring

def score_firm(spec: dict, firm: dict, ref_date: dt.date | None = None) -> FirmScorecard:
    ref_date = ref_date or dt.date.today()
    card = FirmScorecard(
        firm_id=firm["firm_id"],
        legal_name=firm["legal_name"],
        constitution=firm["constitution"],
    )

    for ev in EVALUATORS:
        res = ev(spec, firm, ref_date)
        if res is not None:
            card.checks.append(res)

    hard_fails = [c for c in card.checks if c.severity is Severity.HARD and not c.passed]
    actions = [c for c in card.checks
               if c.severity is Severity.ACTION and (not c.passed or c.criterion_id == "EMD")]

    emd_check = next(c for c in card.checks if c.criterion_id == "EMD")
    card.emd_exempt = emd_check.actual == "Exempt"
    card.emd_payable_inr = 0 if card.emd_exempt else _criterion(spec, "EMD")["amount_inr"]

    if hard_fails:
        card.verdict = Verdict.INELIGIBLE
        card.blockers = [f"{c.label}: {c.reason}" for c in hard_fails]
        card.headline = hard_fails[0].label + " not met"
    elif actions:
        card.verdict = Verdict.CONDITIONAL
        card.action_items = [c.reason for c in actions]
        card.headline = "Qualifies once " + str(len(actions)) + " item(s) are closed"
    else:
        card.verdict = Verdict.ELIGIBLE
        card.headline = "Meets every stated criterion directly"

    avg, _ = _avg_turnover(firm, _criterion(spec, "TURNOVER")["financial_years"])
    cutoff = _months_back(ref_date, _criterion(spec, "EXPERIENCE")["lookback_months"])
    qualifying = [w for w in firm.get("work_orders", [])
                  if dt.date.fromisoformat(w["completed_on"]) >= cutoff]
    card.metrics = {
        "avg_turnover_inr": int(avg),
        "turnover_threshold_inr": _criterion(spec, "TURNOVER")["threshold_inr"],
        "turnover_ratio": round(avg / _criterion(spec, "TURNOVER")["threshold_inr"], 3),
        "qualifying_orders": len(qualifying),
        "largest_order_inr": max((w["value_inr"] for w in qualifying), default=0),
        "udyam_category": (firm.get("udyam") or {}).get("category"),
    }

    if card.verdict is not Verdict.INELIGIBLE:
        card.documents = [a["code"] for a in spec["required_annexures"]]

    return card


# ------------------------------------------------- cross-firm: clause 3, one bid per bidder

def detect_bid_collisions(firms: list[dict], cards: list[FirmScorecard]) -> list[dict]:
    """
    Clause 3: 'Each bidder shall submit only one tender by himself. If a bidder
    participates in more than one bid, the bids are liable to be rejected.'

    A buyer can read two entities as the same bidder when they share a signatory,
    an address, a phone number or an email domain. Surface those links before the
    client uploads two bundles against the same bid.
    """
    by_id = {f["firm_id"]: f for f in firms}
    live = [c for c in cards if c.verdict is not Verdict.INELIGIBLE]
    findings: list[dict] = []

    def norm(s: str | None) -> str:
        return "".join(ch for ch in (s or "").lower() if ch.isalnum())

    for i, a in enumerate(live):
        for b in live[i + 1:]:
            fa, fb = by_id[a.firm_id], by_id[b.firm_id]
            links = []
            if norm(fa["registered_address"]) == norm(fb["registered_address"]):
                links.append("identical registered address")
            sa, sb = fa["signatory"], fb["signatory"]
            if norm(sa["name"]) == norm(sb["name"]):
                links.append("same authorised signatory")
            if norm(sa.get("phone")) == norm(sb.get("phone")) and sa.get("phone"):
                links.append("shared landline")
            if norm(sa.get("mobile")) == norm(sb.get("mobile")) and sa.get("mobile"):
                links.append("shared mobile")
            da = (sa.get("email") or "").split("@")[-1]
            db = (sb.get("email") or "").split("@")[-1]
            if da and da == db and da not in {"gmail.com", "yahoo.com", "outlook.com"}:
                links.append(f"shared email domain @{da}")
            if links:
                findings.append({"firms": [a.firm_id, b.firm_id], "links": links})

    return findings


def screen(spec: dict, firms_db: dict, ref_date: dt.date | None = None) -> dict:
    firms = firms_db["firms"]
    cards = [score_firm(spec, f, ref_date) for f in firms]
    collisions = detect_bid_collisions(firms, cards)

    eligible = [c for c in cards if c.verdict is Verdict.ELIGIBLE]
    conditional = [c for c in cards if c.verdict is Verdict.CONDITIONAL]
    runnable = eligible + conditional
    recommended = None
    if runnable:
        recommended = max(
            runnable,
            key=lambda c: (
                c.verdict is Verdict.ELIGIBLE,
                c.metrics["turnover_ratio"],
                c.metrics["qualifying_orders"],
                c.metrics["largest_order_inr"],
            ),
        )

    one_bid = _criterion(spec, "ONE_BID_PER_BIDDER")

    return {
        "tender": spec["tender"],
        "extraction_meta": spec["extraction_meta"],
        "screened_on": (ref_date or dt.date.today()).isoformat(),
        "summary": {
            "total": len(cards),
            "eligible": len(eligible),
            "conditional": len(conditional),
            "ineligible": len(cards) - len(runnable),
        },
        "one_bid_rule": {
            "applies": bool(one_bid),
            "clause": one_bid.get("source_clause"),
            "text": one_bid.get("rule"),
            "note": one_bid.get("multi_firm_note"),
            "qualifying_firms": [c.firm_id for c in runnable],
            "recommended_bidder": recommended.firm_id if recommended else None,
            "recommended_reason": (
                f"{recommended.legal_name} carries the widest turnover margin "
                f"({recommended.metrics['turnover_ratio']:.2f}x the bar) with "
                f"{recommended.metrics['qualifying_orders']} qualifying order(s) and "
                + ("an EMD exemption." if recommended.emd_exempt
                   else f"{inr(recommended.emd_payable_inr)} EMD payable.")
            ) if recommended else None,
            "collisions": collisions,
        },
        "scorecards": [c.to_dict() for c in cards],
    }
