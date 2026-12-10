"""
Generates stand-in brand assets so the demo exercises the real production path:
  - letterhead_<firm>.png   full-page A4 background at 150 DPI
  - seal_<firm>.png         transparent circular rubber stamp
  - sign_<firm>.png         transparent ink signature

In production these three PNGs are uploaded once per firm and stored in Supabase
Storage; docgen.py reads them by firm_id and never knows they were synthetic here.
"""
from __future__ import annotations

import math
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

DPI = 150
A4 = (int(8.27 * DPI), int(11.69 * DPI))  # 1240 x 1754


def _font(size: int, bold: bool = False, italic: bool = False):
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif%s.ttf" % ("-Bold" if bold else ""),
        "/usr/share/fonts/truetype/dejavu/DejaVuSans%s.ttf" % ("-Bold" if bold else ""),
    ]
    for c in candidates:
        if Path(c).exists():
            return ImageFont.truetype(c, size)
    return ImageFont.load_default()


def _hex(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def make_letterhead(firm: dict, out: Path) -> Path:
    brand = firm["brand"]
    col, accent = _hex(brand["letterhead_color"]), _hex(brand["accent"])
    img = Image.new("RGB", A4, "white")
    d = ImageDraw.Draw(img)

    # header band
    d.rectangle([0, 0, A4[0], 18], fill=col)

    # monogram
    initials = "".join(w[0] for w in firm["legal_name"].split()[:2]).upper()
    d.ellipse([70, 70, 190, 190], fill=col)
    f = _font(48, bold=True)
    bb = d.textbbox((0, 0), initials, font=f)
    d.text((130 - (bb[2] - bb[0]) / 2, 130 - (bb[3] - bb[1]) / 2 - 6), initials,
           font=f, fill="white")

    d.text((215, 78), firm["legal_name"], font=_font(37, bold=True), fill=accent)
    d.text((217, 126), brand["tagline"], font=_font(19), fill=col)
    d.text((217, 152), f"{firm['constitution']}  |  GSTIN {firm['gstin']}  |  PAN {firm['pan']}",
           font=_font(16), fill=(90, 90, 90))

    d.line([70, 205, A4[0] - 70, 205], fill=col, width=3)
    d.line([70, 212, A4[0] - 70, 212], fill=accent, width=1)

    # watermark
    wm = Image.new("RGBA", A4, (255, 255, 255, 0))
    wd = ImageDraw.Draw(wm)
    wf = _font(150, bold=True)
    bb = wd.textbbox((0, 0), initials, font=wf)
    wd.text(((A4[0] - (bb[2] - bb[0])) / 2, (A4[1] - (bb[3] - bb[1])) / 2),
            initials, font=wf, fill=col + (16,))
    img = Image.alpha_composite(img.convert("RGBA"), wm).convert("RGB")

    # footer
    d = ImageDraw.Draw(img)
    d.line([70, A4[1] - 112, A4[0] - 70, A4[1] - 112], fill=col, width=2)
    d.text((70, A4[1] - 100), firm["registered_address"], font=_font(16), fill=(70, 70, 70))
    d.text((70, A4[1] - 76),
           f"Tel {firm['signatory']['phone']}   Mob {firm['signatory']['mobile']}   "
           f"{firm['signatory']['email']}", font=_font(16), fill=(70, 70, 70))
    d.rectangle([0, A4[1] - 16, A4[0], A4[1]], fill=accent)

    img.save(out, dpi=(DPI, DPI))
    return out


def make_seal(firm: dict, out: Path) -> Path:
    size = 420
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    ink = _hex(firm["brand"]["accent"]) + (205,)
    c, r = size / 2, size / 2 - 14
    d.ellipse([c - r, c - r, c + r, c + r], outline=ink, width=7)
    d.ellipse([c - r + 20, c - r + 20, c + r - 20, c + r - 20], outline=ink, width=3)

    name = firm["legal_name"].upper()
    f = _font(25, bold=True)
    span = math.radians(250)
    start = math.radians(-215)
    for i, ch in enumerate(name):
        a = start + span * (i / max(len(name) - 1, 1))
        layer = Image.new("RGBA", (56, 56), (0, 0, 0, 0))
        ImageDraw.Draw(layer).text((28, 28), ch, font=f, fill=ink, anchor="mm")
        layer = layer.rotate(-math.degrees(a) - 90, resample=Image.BICUBIC)
        rr = r - 36
        img.alpha_composite(layer, (int(c + rr * math.cos(a) - 28),
                                    int(c + rr * math.sin(a) - 28)))

    d.text((c, c - 34), firm["constitution"].upper(), font=_font(20, bold=True),
           fill=ink, anchor="mm")
    d.line([c - 66, c - 6, c + 66, c - 6], fill=ink, width=2)
    d.text((c, c + 20), "AUTHORISED", font=_font(19, bold=True), fill=ink, anchor="mm")
    d.text((c, c + 48), "SIGNATORY", font=_font(19, bold=True), fill=ink, anchor="mm")

    img.save(out)
    return out


def make_signature(firm: dict, out: Path) -> Path:
    w, h = 620, 210
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    ink = (18, 32, 120, 235)
    rnd = random.Random(firm["firm_id"])

    pts = []
    x = 55.0
    for i in range(150):
        t = i / 149
        y = (h / 2 + 34 * math.sin(t * 11 + rnd.random() * 0.4)
             - 42 * math.sin(t * 3.1) + rnd.uniform(-2.5, 2.5))
        pts.append((x, y))
        x += (w - 120) / 149
    for i in range(len(pts) - 1):
        d.line([pts[i], pts[i + 1]], fill=ink, width=rnd.choice([4, 5, 5, 6]))

    # initial flourish
    d.arc([35, 40, 150, 165], start=40, end=330, fill=ink, width=6)
    d.line([(70, h - 44), (w - 90, h - 52)], fill=ink, width=3)
    img.save(out)
    return out


def build_all(firms: list[dict], out_dir: Path) -> dict[str, dict[str, str]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    index: dict[str, dict[str, str]] = {}
    for f in firms:
        fid = f["firm_id"]
        index[fid] = {
            "letterhead": str(make_letterhead(f, out_dir / f"letterhead_{fid}.png")),
            "seal": str(make_seal(f, out_dir / f"seal_{fid}.png")),
            "signature": str(make_signature(f, out_dir / f"sign_{fid}.png")),
        }
    return index
