"""
Stage 1: GeM tender PDF -> structured tender_spec.json

The sample tender is a pure image scan (Adobe Scan for Android, zero text layer), so a
text parser returns nothing. Strategy:

  1. pdftotext first. If a real text layer exists, use it - it is exact and free.
  2. Otherwise rasterise each page at 200 DPI and send the images to Gemini with a
     strict JSON schema. Buyer-added ATC text is usually a photographed annexure, which
     is exactly the case a vision model handles and a classical OCR engine mangles.
  3. Every extracted field carries a confidence and the page it came from, so the UI can
     show "turnover 40%, clause 2.4, page 2, 0.96" and a human can spot-check in seconds.

Cost note for a 26-page scan on gemini-2.5-flash: roughly USD 0.01-0.02 per tender.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any

EXTRACTION_PROMPT = """You are extracting qualification criteria from an Indian GeM
(Government e-Marketplace) tender / NIT document. The pages may be scanned images,
including buyer-added ATC (Additional Terms & Conditions) pages.

Return ONLY valid JSON matching this schema:

{
  "tender": {"tender_ref": str|null, "gem_bid_no": str|null, "buyer": str,
             "title": str, "item_category": str|null,
             "estimated_value_inr": number|null, "contract_period_months": number|null,
             "quantity": {"value": number|null, "unit": str|null},
             "bid_validity_days": number|null},
  "qualification_criteria": [
     {"id": "TURNOVER"|"EXPERIENCE"|"EMD"|"LOCAL_OFFICE"|"STATUTORY"|"BLACKLISTING"
            |"CLASS_I_MII"|"ONE_BID_PER_BIDDER",
      "label": str, "source_clause": str|null, "source_page": number|null,
      "rule": str|null, "threshold_inr": number|null, "pct_of_tender_value": number|null,
      "financial_years": [str]|null, "amount_inr": number|null,
      "mse_relaxation_offered_by_buyer": boolean,
      "mse_relaxation_note": str|null,
      "applicable": boolean, "confidence": number}
  ],
  "required_annexures": [{"code": str, "title": str,
                          "medium": "plain"|"letterhead"|"stamp_paper",
                          "stamp_paper": str|null}],
  "checklist_upload": [str],
  "notes": [str]
}

Hard rules:
- Only report an MSE/Startup relaxation as offered when the document actually grants it.
  GeM makes turnover and experience relaxation OPTIONAL for the buyer. If the tender is
  silent, set mse_relaxation_offered_by_buyer=false and say so in mse_relaxation_note.
  This distinction decides eligibility, so never assume the relaxation applies.
- Record EMD exemption conditions verbatim (e.g. a required NIC code/division).
- Flag ONE_BID_PER_BIDDER whenever the document restricts a bidder to a single bid.
- Convert Indian figures correctly: "1,72,00,230" is 17200230, "Rs. 25 lakh" is 2500000.
- Never invent a threshold. Unknown -> null, and lower the confidence.
- Quote the clause number and page for every criterion you emit.
"""


def has_text_layer(pdf_path: Path) -> bool:
    try:
        out = subprocess.run(["pdftotext", "-l", "5", str(pdf_path), "-"],
                             capture_output=True, text=True, timeout=60)
        return len(out.stdout.strip()) > 200
    except Exception:
        return False


def rasterise(pdf_path: Path, dpi: int = 200) -> list[Path]:
    import pypdfium2 as pdfium
    tmp = Path(tempfile.mkdtemp(prefix="gem_pages_"))
    doc = pdfium.PdfDocument(str(pdf_path))
    pages = []
    for i in range(len(doc)):
        img = doc[i].render(scale=dpi / 72).to_pil()
        p = tmp / f"page_{i + 1:03d}.png"
        img.save(p, optimize=True)
        pages.append(p)
    return pages


def extract_with_gemini(pdf_path: Path, model: str = "gemini-2.5-flash") -> dict[str, Any]:
    """Requires GEMINI_API_KEY. Batches pages so a long tender stays inside one request."""
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    parts: list[Any] = [EXTRACTION_PROMPT]

    if has_text_layer(pdf_path):
        text = subprocess.run(["pdftotext", "-layout", str(pdf_path), "-"],
                              capture_output=True, text=True).stdout
        parts.append("TENDER TEXT LAYER:\n" + text[:400_000])
        mode = "text_layer"
    else:
        for p in rasterise(pdf_path):
            parts.append(types.Part.from_bytes(data=p.read_bytes(), mime_type="image/png"))
        mode = "vision_llm_ocr"

    resp = client.models.generate_content(
        model=model,
        contents=parts,
        config=types.GenerateContentConfig(
            temperature=0,
            response_mime_type="application/json",
        ),
    )
    data = json.loads(resp.text)
    data.setdefault("extraction_meta", {})
    data["extraction_meta"].update({
        "source_file": pdf_path.name,
        "extraction_mode": mode,
        "model": model,
        "text_layer_present": mode == "text_layer",
    })
    return data


def load_or_extract(pdf_path: Path, cache: Path) -> dict[str, Any]:
    """Demo entry point: use the cached extraction unless a key is present."""
    if cache.exists() and not os.environ.get("GEMINI_API_KEY"):
        return json.loads(cache.read_text())
    data = extract_with_gemini(pdf_path)
    cache.write_text(json.dumps(data, indent=2))
    return data
