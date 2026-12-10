# GeM Tender Eligibility Checker & Multi-Firm Document Generator

Two stages, one service.

**Stage 1** reads a GeM bid PDF — including a pure image scan with no text layer — and turns it
into structured qualification criteria, each with the clause number, page and a confidence score.

**Stage 2** screens every firm in the master database against those criteria and generates
letterhead-ready annexure PDFs for the firms that qualify.

## Run the demo

```bash
pip install -r requirements.txt
python run_demo.py
```

This extracts (from cache), screens 6 firms against the bundled 26-page tender, and writes
PDF bundles to `out/<firm_id>/`. With `GEMINI_API_KEY` set, the extraction step runs live
against the scanned PDF instead of using the cache.

## API

```bash
uvicorn app.main:app --reload
```

| Method | Route | Does |
|---|---|---|
| POST | `/extract` | upload a GeM tender PDF, get structured criteria |
| GET  | `/screen` | eligibility scorecard for every firm |
| GET  | `/screen/{firm_id}` | one firm's scorecard with full reasoning |
| POST | `/generate/{firm_id}` | annexure bundle for one qualifying firm |
| POST | `/generate-all` | bundles for every qualifying firm |
| GET  | `/download/{firm_id}/{file}` | fetch a generated PDF |

## Layout

```
app/extractor.py    pdftotext -> rasterise -> Gemini vision -> strict JSON
app/rules.py        one evaluator per criterion id; 3-way verdict; cross-firm clause-3 check
app/docgen.py       Jinja2 -> WeasyPrint -> pikepdf metadata normalisation
app/assets_gen.py   stand-in letterhead / seal / signature PNGs for the demo
templates/          Annexure I, II, VII, IX, X
data/tender_spec.json   extracted criteria for the bundled sample tender
data/firms.json     master firm database (mirrors the production Supabase schema)
```

## Adding a criterion

`tender_spec.json` drives the engine. To support a new GeM rule — Class-I MII local content on a
goods tender, say — add the criterion to the extraction schema and one evaluator function to
`app/rules.py`, then append it to `EVALUATORS`. Nothing else changes.

## A note on the sample tender

The bundled NIT (Nursing Orderlies, Dr. N.C. Joshi Memorial Hospital, GNCTD) is a 26-page Adobe
Scan capture with **zero** embedded text, which is why the extractor rasterises and uses a vision
model rather than a text parser. Two things in it are easy to get wrong and are handled explicitly:

1. **The MSE turnover waiver is not offered.** GeM makes turnover/experience relaxation optional
   for the buyer, and clause 2.4 of this tender is silent on it. The turnover bar is therefore hard
   for every firm regardless of Udyam status. The EMD exemption *is* offered (clause 8.5) but only
   for Udyam certificates carrying NIC group Division-78.
2. **Clause 3 permits one bid per bidder.** For a bid team running several entities this is the
   single most expensive clause in the document, so the screener surfaces it and recommends which
   one entity to field. See `rules.detect_bid_collisions`.

## Document properties

`docgen.normalize_metadata` clears everything inherited from the renderer and templates, then
writes each firm's own name, signatory and company into `/Info` and the XMP packet. It does not
fabricate Producer strings or back-date timestamps — the docstring explains why, and the clause-3
screener covers the underlying concern instead.
