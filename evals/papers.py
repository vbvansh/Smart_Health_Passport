"""Draws made-up medical papers, so we always know the right answers.

Papers are written as small web pages, photographed by a hidden browser, and then
roughened up (tilt, blur, shadow, grain) to look like quick phone photos.
"""

import io
import random
from html import escape

from PIL import Image, ImageEnhance, ImageFilter
from playwright.sync_api import sync_playwright

HAND = "'Ink Free','Segoe Print','Comic Sans MS',cursive"
STYLES = [
    {"font": "Arial,sans-serif", "ink": "#123a6b", "paper": "#fff"},
    {"font": "Georgia,serif", "ink": "#5b1f1f", "paper": "#fffdf6"},
    {"font": "'Trebuchet MS',sans-serif", "ink": "#0f5a4a", "paper": "#fbfffd"},
    {"font": "'Courier New',monospace", "ink": "#222", "paper": "#fff"},
]


def _page(body: str, style: dict, extra: str = "") -> str:
    return f"""<!doctype html><meta charset=utf-8><style>
    *{{box-sizing:border-box}} body{{margin:0;padding:44px 52px;width:820px;background:{style["paper"]};color:#1a1a1a;
    font:17px/1.45 {style["font"]}}} h1{{color:{style["ink"]};margin:0;font-size:29px}} .sub{{color:#555;font-size:14px}}
    .bar{{border-bottom:3px solid {style["ink"]};padding-bottom:12px;margin-bottom:16px;display:flex;justify-content:space-between}}
    .who{{display:grid;grid-template-columns:1fr 1fr;gap:4px 24px;margin-bottom:18px}} table{{width:100%;border-collapse:collapse}}
    th{{text-align:left;color:{style["ink"]};border-bottom:2px solid {style["ink"]};font-size:14px}} td,th{{padding:7px 6px;vertical-align:top}}
    td{{border-bottom:1px solid #ddd}} .hand{{font-family:{HAND};color:#1b2c7a;font-size:23px;line-height:1.6}}
    h3{{color:{style["ink"]};margin:18px 0 4px;font-size:16px}} .foot{{margin-top:36px;text-align:right}} {extra}</style>{body}
    <div style="margin-top:22px;font:11px Arial;color:#888;text-align:center">Sample paper for a software demo. Not a real patient.</div>"""


def _t(text: object) -> str:
    return escape(str(text)) if text not in (None, "") else ""


def prescription(p: dict, style: int = 0, handwritten: bool = False) -> str:
    look = STYLES[style % len(STYLES)]
    hand = "hand" if handwritten else ""
    lines = ""
    for n, m in enumerate(p["medicines"], 1):
        small = f"<br><span class=sub>{_t(m['generic'])}</span>" if m.get("generic") else ""
        parts = [m.get("dose"), m.get("frequency"), m.get("timing"), m.get("duration")]
        if handwritten:
            lines += f"<div class=hand>{n}) {_t(m['name'])} &nbsp; {' &nbsp; '.join(_t(x) for x in parts if x)}</div>"
        else:
            cells = "".join(f"<td>{_t(x)}</td>" for x in parts)
            lines += f"<tr><td>{n}<td><b>{_t(m['name'])}</b>{small}</td>{cells}</tr>"
    if not handwritten:
        lines = f"<table><tr><th><th>Medicine<th>Dose<th>How often<th>When<th>For</tr>{lines}</table>"
    date_line = f"<div class='{hand}'>Date: {_t(p['date'])}</div>" if p.get("date") else ""
    who = "".join(f"<div class='{hand}'>{k}: {_t(v)}</div>" for k, v in p.get("who", {}).items() if v)
    sections = "".join(f"<h3>{k}</h3><div class='{hand}'>{_t(v)}</div>" for k, v in p.get("sections", {}).items() if v)
    advice = f"<h3>Advice</h3><div class='{hand}'>{_t(p['advice'])}</div>" if p.get("advice") else ""
    return _page(
        f"<div class=bar><div><h1>{_t(p['facility'])}</h1><div class=sub>{_t(p.get('address'))}</div></div>"
        f"<div style='text-align:right'><b>{_t(p.get('doctor'))}</b><div class=sub>{_t(p.get('role'))}</div></div></div>"
        f"<div class=who>{who}{date_line}</div>{sections}<h3 style='font-size:26px'>&#8478;</h3>{lines}{advice}"
        f"<div class='foot hand'>{_t((p.get('doctor') or '').split()[-1] if p.get('doctor') else '')}</div>",
        look,
    )


def lab_report(p: dict, style: int = 0) -> str:
    look = STYLES[style % len(STYLES)]
    rows, panel = "", None
    for r in p["results"]:
        if r.get("panel") != panel and r.get("panel"):
            panel = r["panel"]
            rows += f"<tr><td colspan=4 style='background:#f1f3f5'><b>{_t(panel)}</b></td></tr>"
        mark = {"high": " H", "low": " L"}.get(r.get("flag"), "")
        weight = "font-weight:bold" if mark else ""
        rows += (
            f"<tr><td>{_t(r['name'])}</td><td style='{weight}'>{_t(r['value'])}{mark}</td>"
            f"<td>{_t(r.get('unit'))}</td><td>{_t(r.get('range'))}</td></tr>"
        )
    who = "".join(f"<div>{k}: <b>{_t(v)}</b></div>" for k, v in p.get("who", {}).items() if v)
    return _page(
        f"<div class=bar><div><h1>{_t(p['facility'])}</h1><div class=sub>{_t(p.get('address'))}</div></div>"
        f"<div class=sub style='text-align:right'>LABORATORY REPORT<br>{_t(p.get('number'))}</div></div><div class=who>{who}</div>"
        f"<table><tr><th>Test<th>Result<th>Unit<th>Reference range</tr>{rows}</table>"
        f"<p class=sub>{_t(p.get('note') or 'Please discuss these results with your doctor.')}</p>",
        look,
    )


def letter(p: dict, style: int = 0) -> str:
    look = STYLES[style % len(STYLES)]
    who = "".join(f"<div>{k}: <b>{_t(v)}</b></div>" for k, v in p.get("who", {}).items() if v)
    parts = ""
    for title, content in p["sections"].items():
        if isinstance(content, list):
            content_html = "<ul style='margin:4px 0'>" + "".join(f"<li>{_t(c)}</li>" for c in content) + "</ul>"
        else:
            content_html = f"<div>{_t(content)}</div>"
        parts += f"<h3>{_t(title)}</h3>{content_html}"
    return _page(
        f"<div class=bar><div><h1>{_t(p['facility'])}</h1><div class=sub>{_t(p.get('address'))}</div></div>"
        f"<div><b>{_t(p['title'])}</b></div></div><div class=who>{who}</div>{parts}"
        f"<div class=foot><b>{_t(p.get('doctor'))}</b></div>",
        look,
    )


def label(p: dict, colour: str = "#c2410c") -> str:
    """A pharmacy label or medicine box, photographed close up."""
    lines = "".join(f"<div>{_t(line)}</div>" for line in p["lines"])
    return _page(
        f"<div style='background:#fff;border-radius:10px;overflow:hidden;box-shadow:0 10px 30px #0005'>"
        f"<div style='background:{colour};color:#fff;padding:14px 22px;font-size:20px'><b>{_t(p['top'])}</b></div>"
        f"<div style='padding:20px 24px;font-size:20px;line-height:1.55'><div style='font-size:34px;font-weight:800'>{_t(p['name'])}</div>"
        f"{lines}</div></div>",
        STYLES[0] | {"paper": "linear-gradient(120deg,#b98a5a,#8a6239)"},
    )


def like_a_phone_photo(picture: Image.Image, seed: int, strength: float = 1.0) -> Image.Image:
    """Tilt, soften, shade unevenly and add grain. The same seed gives the same photo."""
    rng = random.Random(seed)
    picture = picture.convert("RGB")
    desk = tuple(rng.randint(70, 150) for _ in range(3))
    edge = int(28 + 30 * strength)
    framed = Image.new("RGB", (picture.width + 2 * edge, picture.height + 2 * edge), desk)
    framed.paste(picture, (edge, edge))
    framed = framed.rotate(rng.uniform(-2.4, 2.4) * strength, Image.Resampling.BICUBIC, expand=True, fillcolor=desk)
    framed = framed.filter(ImageFilter.GaussianBlur(0.5 + 0.35 * strength * rng.random()))
    shade = Image.linear_gradient("L").rotate(rng.choice([0, 90, 180, 270])).resize(framed.size)
    shade = shade.point(lambda v: 255 - int(v * 0.32 * strength))
    framed = Image.composite(framed, ImageEnhance.Brightness(framed).enhance(0.62), shade)
    grain = Image.effect_noise(framed.size, 22 * strength).convert("RGB")
    return Image.blend(framed, grain, 0.07 * strength)


class Studio:
    """Keeps one hidden browser open while many papers are drawn."""

    def __enter__(self) -> "Studio":
        self._playwright = sync_playwright().start()
        self._browser = self._playwright.chromium.launch()
        self._page = self._browser.new_page(viewport={"width": 820, "height": 600}, device_scale_factor=1.7)
        return self

    def __exit__(self, *_) -> None:
        self._browser.close()
        self._playwright.stop()

    def picture(self, html: str) -> Image.Image:
        self._page.set_content(html)
        return Image.open(io.BytesIO(self._page.locator("body").screenshot()))

    def photo(self, html: str, seed: int, strength: float = 1.0) -> bytes:
        buffer = io.BytesIO()
        like_a_phone_photo(self.picture(html), seed, strength).save(buffer, "JPEG", quality=82)
        return buffer.getvalue()

    def pdf(self, html: str) -> bytes:
        self._page.set_content(html)
        return self._page.pdf(format="A4", print_background=True, scale=0.92)
