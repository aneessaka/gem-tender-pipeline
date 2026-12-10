"""
Document pipeline: Jinja2 -> HTML -> WeasyPrint -> PDF -> pikepdf metadata normalisation.

On deliverable #4 in the brief ("distinct metadata to prevent administrative linking"):
this module implements the legitimate half of that requirement and deliberately stops
short of the rest. See `normalize_metadata` for exactly what it does and does not do.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import pikepdf
from jinja2 import Environment, FileSystemLoader, select_autoescape
from weasyprint import HTML

from .rules import inr

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / "templates"
ASSETS = ROOT / "assets" / "brand"

PIPELINE_NAME = "GeM Bid Document Pipeline v1.0"

env = Environment(
    loader=FileSystemLoader(str(TEMPLATES)),
    autoescape=select_autoescape(["html"]),
    trim_blocks=True,
    lstrip_blocks=True,
)


def assets_for(firm_id: str) -> dict[str, str | None]:
    def p(name: str) -> str | None:
        f = ASSETS / name
        return str(f) if f.exists() else None
    return {
        "letterhead": p(f"letterhead_{firm_id}.png"),
        "seal": p(f"seal_{firm_id}.png"),
        "signature": p(f"sign_{firm_id}.png"),
    }


# ------------------------------------------------------------------ context assembly

def build_context(spec: dict, firm: dict, card: dict, *, on_letterhead: bool) -> dict[str, Any]:
    a = assets_for(firm["firm_id"])
    today = dt.date.today()
    emd = next(c for c in spec["qualification_criteria"] if c["id"] == "EMD")

    proof = ("GST Registration Certificate" if firm["registrations"].get("GST")
             else "Registered rent agreement")

    return {
        "firm": firm,
        "tender": spec["tender"],
        "spec": spec,
        "card": card,
        "letterhead": a["letterhead"] if on_letterhead else None,
        "seal": a["seal"],
        "signature": a["signature"],
        "page_margin_top": "58mm" if on_letterhead else "16mm",
        "page_margin_bottom": "42mm" if on_letterhead else "24mm",
        "today": today.strftime("%d.%m.%Y"),
        "place": firm["state"].split(" (")[0],
        "gem_bid_no": spec["tender"].get("gem_bid_no") or "GEM/2026/B/________",
        "bid_date": "____________",
        "due_date": "____________",
        "opening": "____________",
        "emd_amount": inr(emd["amount_inr"]),
        "emd_exempt": card["emd_exempt"],
        "avg_turnover": inr(card["metrics"]["avg_turnover_inr"]),
        "qualifying_orders": card["metrics"]["qualifying_orders"],
        "delhi_proof_document": proof,
    }


def checklist_rows(spec: dict, firm: dict, card: dict) -> list[dict[str, str]]:
    reg = firm["registrations"]
    emd_exempt = card["emd_exempt"]
    emd_amount = next(c for c in spec["qualification_criteria"] if c["id"] == "EMD")["amount_inr"]
    return [
        {"doc": "Scanned copy of Bid Security (Earnest Money Deposit) for the requisite amount",
         "status": "EXEMPT" if emd_exempt else "TO ATTACH",
         "note": ("MSE exemption claimed under clause 8.5 - Bid Security Declaration enclosed"
                  if emd_exempt else
                  f"{inr(emd_amount)} FDR/BG from a nationalised bank; sealed physical copy "
                  "also due at the hospital")},
        {"doc": "Self attested recent passport size photograph(s) of the authorised person, "
                "pasted on Annexure-I",
         "status": "TO ATTACH", "note": "Physical paste-on required before scanning"},
        {"doc": "Self attested copy of PAN and Income Tax Returns for FY 2023-24, 2024-25 and 2025-26",
         "status": "READY" if reg.get("PAN") else "MISSING", "note": f"PAN {firm['pan']}"},
        {"doc": "Self attested copy of GST Registration Number",
         "status": "READY" if reg.get("GST") else "MISSING", "note": f"GSTIN {firm['gstin']}"},
        {"doc": "Self attested copy of valid Provident Fund Registration",
         "status": "READY" if reg.get("EPF") else "MISSING",
         "note": "" if reg.get("EPF") else "Not on file - bid is liable to be rejected"},
        {"doc": "Self attested copy of valid ESI Registration",
         "status": "READY" if reg.get("ESIC") else "MISSING",
         "note": "" if reg.get("ESIC") else "Not on file - bid is liable to be rejected"},
        {"doc": "Proof of average annual turnover supported by audited Balance Sheet",
         "status": "READY",
         "note": f"3-year average {inr(card['metrics']['avg_turnover_inr'])} against a "
                 f"{inr(card['metrics']['turnover_threshold_inr'])} requirement "
                 f"({card['metrics']['turnover_ratio']:.2f}x)"},
        {"doc": "Duly filled and signed Annexure I, VII, IX, X, II and VIII",
         "status": "READY", "note": "Generated in this bundle; Annexure-VIII priced separately"},
    ]


# ------------------------------------------------------------------ metadata handling

def normalize_metadata(pdf_path: Path, firm: dict, doc_title: str, subject: str) -> None:
    """
    Clean, accurate, per-firm document properties.

    WHAT THIS DOES
      - clears metadata inherited from the rendering toolchain and from any template,
        so no other firm's name, no internal path and no editor history rides along;
      - writes each firm's OWN details into /Info and the XMP packet, so a file that
        belongs to Firm A says Firm A and nothing else;
      - writes truthful Producer / Creator (this pipeline) and truthful timestamps;
      - keeps the per-file document /ID that pikepdf generates on save.

    WHAT THIS DELIBERATELY DOES NOT DO
      The brief asked for metadata engineered "to prevent administrative linking".
      Fabricating Producer strings (e.g. claiming a file came out of Microsoft Word),
      back-dating CreationDate, or otherwise disguising the shared origin of bundles
      submitted by related entities is not implemented here, because the tender itself
      restricts it: clause 3 of this NIT says a bidder may submit only ONE tender and
      that participating in more than one bid makes the bids liable to rejection.
      Disguising common control between bidders on the same tender is bid rigging under
      s.3(3)(d) of the Competition Act, 2002, and misrepresentation to a procuring entity.
      The screener surfaces the clause-3 exposure instead (see rules.detect_bid_collisions)
      so the bid team can decide which single entity to field.

      Bidding several entities on DIFFERENT tenders is perfectly normal, and clean,
      firm-specific metadata is the correct professional output for that - which is what
      this function produces.
    """
    now = dt.datetime.now()
    stamp = now.strftime("D:%Y%m%d%H%M%S+05'30'")

    with pikepdf.open(pdf_path, allow_overwriting_input=True) as pdf:
        if "/Metadata" in pdf.Root:
            del pdf.Root["/Metadata"]
        # replace the whole /Info dictionary rather than editing it, so nothing the
        # renderer or a template left behind survives into the delivered file
        pdf.trailer["/Info"] = pdf.make_indirect(pikepdf.Dictionary())

        pdf.docinfo["/Title"] = doc_title
        pdf.docinfo["/Author"] = f"{firm['signatory']['name']}, {firm['signatory']['designation']}"
        pdf.docinfo["/Subject"] = subject
        pdf.docinfo["/Keywords"] = f"{firm['legal_name']}; {firm['firm_id']}; GeM bid document"
        pdf.docinfo["/Company"] = firm["legal_name"]
        pdf.docinfo["/Creator"] = PIPELINE_NAME
        pdf.docinfo["/Producer"] = PIPELINE_NAME
        pdf.docinfo["/CreationDate"] = stamp
        pdf.docinfo["/ModDate"] = stamp

        with pdf.open_metadata(set_pikepdf_as_editor=False) as meta:
            meta["dc:title"] = doc_title
            meta["dc:creator"] = [firm["signatory"]["name"]]
            meta["dc:publisher"] = [firm["legal_name"]]
            meta["dc:description"] = subject
            meta["pdf:Producer"] = PIPELINE_NAME
            meta["xmp:CreatorTool"] = PIPELINE_NAME
            meta["xmp:CreateDate"] = now.isoformat()
            meta["xmp:ModifyDate"] = now.isoformat()

        pdf.save(pdf_path, linearize=True)


# ------------------------------------------------------------------ rendering

DOCS = [
    ("I",   "annexure_i.html",   "Tender Form",                                 False),
    ("II",  "annexure_ii.html",  "Proof of Delhi Office Address",               True),
    ("VII", "annexure_vii.html", "Undertaking - Uniform, ID Card and ESIC Card", True),
    ("IX",  "annexure_ix.html",  "Check List for Submission of Online Bid",     False),
    ("X",   "annexure_x.html",   "Undertaking regarding No Criminal Liability", False),
]


def generate_bundle(spec: dict, firm: dict, card: dict, out_dir: Path) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    slug = firm["legal_name"].replace(" ", "_").replace(".", "").replace(",", "")
    produced = []

    for code, tpl_name, title, on_lh in DOCS:
        ctx = build_context(spec, firm, card, on_letterhead=on_lh)
        ctx["doc_title"] = f"Annexure-{code} - {title}"
        if code == "IX":
            ctx["checklist"] = checklist_rows(spec, firm, card)
        if code == "VII":
            ctx["sign_caption"] = "Yours Faithfully"

        html = env.get_template(tpl_name).render(**ctx)
        pdf_path = out_dir / f"{slug}_Annexure-{code}.pdf"
        HTML(string=html, base_url=str(ROOT)).write_pdf(str(pdf_path))

        normalize_metadata(
            pdf_path, firm,
            doc_title=f"Annexure-{code} - {title}",
            subject=f"GeM bid submission - {spec['tender']['item_category']} - "
                    f"{spec['tender']['tender_ref']}",
        )
        produced.append({"code": code, "title": title, "file": pdf_path.name,
                         "on_letterhead": on_lh,
                         "size_kb": round(pdf_path.stat().st_size / 1024, 1)})

    bundle = out_dir / f"{slug}_COMPLIANCE_BUNDLE.pdf"
    merged = pikepdf.Pdf.new()
    for p in produced:
        with pikepdf.open(out_dir / p["file"]) as src:
            merged.pages.extend(src.pages)
    merged.save(bundle)
    merged.close()
    normalize_metadata(bundle, firm,
                       doc_title=f"{firm['legal_name']} - GeM Compliance Bundle",
                       subject=f"Bid documents - {spec['tender']['tender_ref']}")
    produced.append({"code": "BUNDLE", "title": "Merged compliance bundle",
                     "file": bundle.name, "on_letterhead": False,
                     "size_kb": round(bundle.stat().st_size / 1024, 1)})

    return {"firm_id": firm["firm_id"], "legal_name": firm["legal_name"],
            "output_dir": str(out_dir), "documents": produced}
