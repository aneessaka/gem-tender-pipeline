#!/usr/bin/env python3
"""End-to-end demo: extract (cached) -> screen 6 firms -> generate bundles."""
import datetime as dt
import json
from pathlib import Path

from app.docgen import generate_bundle
from app.rules import inr, screen

ROOT = Path(__file__).resolve().parent
REF = dt.date(2026, 9, 12)

spec = json.loads((ROOT / "data" / "tender_spec.json").read_text())
db = json.loads((ROOT / "data" / "firms.json").read_text())

# assets (client supplies these in production)
from app.assets_gen import build_all
build_all(db["firms"], ROOT / "assets" / "brand")

result = screen(spec, db, REF)

t = spec["tender"]
print("=" * 96)
print(f"TENDER  {t['tender_ref']}  |  {t['title']}")
print(f"        {t['buyer']}")
print(f"        Value {inr(t['estimated_value_inr'])} over {t['contract_period_months']} months "
      f"| {t['quantity']['value']} {t['quantity']['unit']}")
print(f"        Source: 26-page image scan, no text layer -> {spec['extraction_meta']['extraction_mode']}")
print("=" * 96)

for c in spec["qualification_criteria"]:
    if c.get("applicable") is False:
        continue
    val = (inr(c["threshold_inr"]) if c.get("threshold_inr")
           else inr(c["amount_inr"]) if c.get("amount_inr") else (c.get("rule") or "")[:58])
    print(f"  [{c['id']:<20}] {val:<28} clause {str(c.get('source_clause')):<10} "
          f"p{str(c.get('source_page')):<3} conf {c.get('confidence')}")

print("\n" + "=" * 96)
print("ELIGIBILITY SCORECARD")
print("=" * 96)
print(f"{'FIRM':<6}{'ENTITY':<34}{'VERDICT':<26}{'TURNOVER':<15}{'x BAR':<8}{'ORDERS':<7}EMD")
print("-" * 96)
for card in result["scorecards"]:
    m = card["metrics"]
    print(f"{card['firm_id']:<6}{card['legal_name'][:32]:<34}{card['verdict']:<26}"
          f"{inr(m['avg_turnover_inr']):<15}{m['turnover_ratio']:<8.2f}{m['qualifying_orders']:<7}"
          f"{'exempt' if card['emd_exempt'] else inr(card['emd_payable_inr'])}")

print("\nREASONING")
print("-" * 96)
for card in result["scorecards"]:
    print(f"\n{card['firm_id']} - {card['legal_name']}  ->  {card['verdict']}")
    for c in card["checks"]:
        mark = "PASS" if c["passed"] else "FAIL"
        if c["severity"] == "info" and c["passed"]:
            mark = "OK  "
        print(f"   [{mark}] {c['label']}")
        print(f"          need: {c['required']}")
        print(f"          have: {c['actual']}")
        print(f"          -> {c['reason']}")

ob = result["one_bid_rule"]
print("\n" + "=" * 96)
print(f"CLAUSE {ob['clause']} - ONE BID PER BIDDER")
print("=" * 96)
print(f"  {ob['text']}")
print(f"  Qualifying firms : {', '.join(ob['qualifying_firms'])}")
print(f"  Recommended      : {ob['recommended_bidder']} - {ob['recommended_reason']}")
print(f"  Entity links     : {ob['collisions'] or 'none detected across name/address/phone/email'}")
print(f"  NOTE: {ob['note']}")

print("\n" + "=" * 96)
print("DOCUMENT GENERATION")
print("=" * 96)
manifest = []
for firm in db["firms"]:
    card = next(c for c in result["scorecards"] if c["firm_id"] == firm["firm_id"])
    if card["verdict"] == "NOT_ELIGIBLE":
        print(f"  {firm['firm_id']}  SKIPPED  ({card['headline']})")
        continue
    out = generate_bundle(spec, firm, card, ROOT / "out" / firm["firm_id"])
    manifest.append(out)
    docs = ", ".join(f"{d['code']}" for d in out["documents"])
    print(f"  {firm['firm_id']}  {len(out['documents'])} files -> out/{firm['firm_id']}/  [{docs}]")

(ROOT / "out" / "screening_result.json").write_text(json.dumps(result, indent=2))
(ROOT / "out" / "generation_manifest.json").write_text(json.dumps(manifest, indent=2))
print("\nWrote out/screening_result.json and out/generation_manifest.json")
