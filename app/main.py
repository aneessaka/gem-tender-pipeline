"""FastAPI surface. Run:  uvicorn app.main:app --reload"""
from __future__ import annotations

import datetime as dt
import json
import shutil
import tempfile
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse

from .docgen import generate_bundle
from .extractor import load_or_extract
from .rules import screen, score_firm

ROOT = Path(__file__).resolve().parent.parent
DATA, OUT = ROOT / "data", ROOT / "out"

app = FastAPI(title="GeM Tender Eligibility & Document Pipeline", version="1.0")


def _firms() -> dict:
    return json.loads((DATA / "firms.json").read_text())


def _spec(name: str = "tender_spec.json") -> dict:
    p = DATA / name
    if not p.exists():
        raise HTTPException(404, f"{name} not found - run /extract first")
    return json.loads(p.read_text())


@app.get("/health")
def health():
    return {"ok": True, "firms": len(_firms()["firms"])}


@app.post("/extract")
async def extract(file: UploadFile = File(...)):
    """Upload a GeM tender PDF -> structured criteria."""
    tmp = Path(tempfile.mkdtemp()) / (file.filename or "tender.pdf")
    with tmp.open("wb") as fh:
        shutil.copyfileobj(file.file, fh)
    spec = load_or_extract(tmp, DATA / "tender_spec.json")
    return JSONResponse(spec)


@app.get("/screen")
def screen_all(on: str | None = None):
    """Stage 1 output: eligibility scorecard for every firm."""
    ref = dt.date.fromisoformat(on) if on else dt.date.today()
    return JSONResponse(screen(_spec(), _firms(), ref))


@app.get("/screen/{firm_id}")
def screen_one(firm_id: str, on: str | None = None):
    firm = next((f for f in _firms()["firms"] if f["firm_id"] == firm_id), None)
    if not firm:
        raise HTTPException(404, "unknown firm")
    ref = dt.date.fromisoformat(on) if on else dt.date.today()
    return JSONResponse(score_firm(_spec(), firm, ref).to_dict())


@app.post("/generate/{firm_id}")
def generate(firm_id: str):
    """Stage 2 output: letterhead-ready annexures for one qualifying firm."""
    spec, db = _spec(), _firms()
    firm = next((f for f in db["firms"] if f["firm_id"] == firm_id), None)
    if not firm:
        raise HTTPException(404, "unknown firm")
    card = score_firm(spec, firm).to_dict()
    if card["verdict"] == "NOT_ELIGIBLE":
        raise HTTPException(409, {"error": "firm is not eligible for this tender",
                                  "blockers": card["blockers"]})
    return JSONResponse(generate_bundle(spec, firm, card, OUT / firm_id))


@app.post("/generate-all")
def generate_all():
    """Generate bundles for every qualifying firm in one pass."""
    spec, db = _spec(), _firms()
    results = []
    for firm in db["firms"]:
        card = score_firm(spec, firm).to_dict()
        if card["verdict"] == "NOT_ELIGIBLE":
            results.append({"firm_id": firm["firm_id"], "skipped": card["headline"]})
            continue
        results.append(generate_bundle(spec, firm, card, OUT / firm["firm_id"]))
    return JSONResponse({"generated": results})


@app.get("/download/{firm_id}/{filename}")
def download(firm_id: str, filename: str):
    path = (OUT / firm_id / filename).resolve()
    if not path.is_file() or OUT.resolve() not in path.parents:
        raise HTTPException(404, "not found")
    return FileResponse(path, media_type="application/pdf", filename=filename)
