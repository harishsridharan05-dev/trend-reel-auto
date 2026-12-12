"""Branded PDF call sheets for the office team (fpdf2).

Uses the bundled Poppins font (SIL Open Font License, ``assets/fonts``) so
₹ and Hindi characters render. Characters the font lacks (emoji) are dropped.
If the font files are missing it falls back to Helvetica with ASCII text.
"""
from __future__ import annotations

import re
from datetime import date
from functools import lru_cache
from pathlib import Path

from fpdf import FPDF, FontFace
from fpdf.enums import TableCellFillMode, XPos, YPos

import config
from agents.schemas import TeamScript, Trend
from core.brand import BrandBrain

FONT_DIR = config.ASSETS_DIR / "fonts"
FONTS = {"": "Poppins-Regular.ttf", "B": "Poppins-Bold.ttf", "I": "Poppins-SemiBold.ttf"}  # I = semibold

INK = (34, 30, 43)
MUTED = (110, 104, 122)
LIGHT_BG = (246, 243, 250)


def _rgb(hex_color: str, default: tuple[int, int, int]) -> tuple[int, int, int]:
    m = re.fullmatch(r"#?([0-9a-fA-F]{6})", hex_color.strip())
    return tuple(int(m.group(1)[i:i + 2], 16) for i in (0, 2, 4)) if m else default  # type: ignore[return-value]


def _tint(rgb: tuple[int, int, int], amount: float) -> tuple[int, int, int]:
    """Mix a colour with white (amount 0..1 of white)."""
    return tuple(round(c + (255 - c) * amount) for c in rgb)  # type: ignore[return-value]


@lru_cache(maxsize=1)
def _font_charset() -> frozenset[int] | None:
    path = FONT_DIR / FONTS[""]
    if not all((FONT_DIR / f).exists() for f in FONTS.values()):
        return None
    from fontTools.ttLib import TTFont
    return frozenset(TTFont(path).getBestCmap())


def pdf_text(text: str | None) -> str:
    """Drop characters the font cannot draw (emoji, variation selectors)."""
    s = (text or "").replace("‍", "").replace("️", "")
    charset = _font_charset()
    if charset is None:  # Helvetica fallback: latin-1 only
        s = s.replace("₹", "Rs.").replace("–", "-").replace("—", "-").replace("’", "'").replace("“", '"') \
             .replace("”", '"').replace("…", "...").replace("·", "-")
        return s.encode("latin-1", "ignore").decode("latin-1")
    return "".join(ch for ch in s if ord(ch) in charset or ch in "\n\t")


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "brief"


class CallSheetPDF(FPDF):
    def __init__(self, brand: BrandBrain):
        super().__init__(format="A4")
        self.brand = brand
        colors = brand.brand_colors + ["#5B2D90", "#FFFFFF", "#FF3269"]
        self.primary = _rgb(colors[0], (91, 45, 144))
        self.accent = _rgb(colors[2] if len(brand.brand_colors) > 2 else colors[-1], (255, 50, 105))
        if _font_charset() is not None:
            for style, file in FONTS.items():
                self.add_font("Poppins", style, str(FONT_DIR / file))
            self.family = "Poppins"
        else:
            self.family = "Helvetica"
        self.set_margins(14, 14, 14)
        self.set_auto_page_break(True, margin=18)
        self.alias_nb_pages()

    # fpdf hooks
    def footer(self) -> None:
        self.set_y(-13)
        self.set_font(self.family, "", 7.5)
        self.set_text_color(*MUTED)
        self.cell(0, 5, pdf_text(f"{self.brand.disclaimer}  ·  internal brief  ·  generated {date.today():%d %b %Y}"))
        self.cell(0, 5, f"{self.page_no()}/{{nb}}", align="R")

    # helpers
    def font(self, size: float, style: str = "", color: tuple[int, int, int] = INK) -> None:
        self.set_font(self.family, style, size)
        self.set_text_color(*color)

    def para(self, text: str, size: float = 9.5, style: str = "", color=INK, h: float = 5) -> None:
        self.font(size, style, color)
        self.multi_cell(0, h, pdf_text(text), new_x=XPos.LMARGIN, new_y=YPos.NEXT, align="L")

    def section(self, title: str) -> None:
        if self.get_y() > self.h - 40:
            self.add_page()
        self.ln(3)
        self.set_fill_color(*self.accent)
        self.rect(self.l_margin, self.get_y() + 1.2, 1.4, 4.2, style="F")
        self.set_x(self.l_margin + 3.5)
        self.font(10.5, "B", self.primary)
        self.cell(0, 6.5, pdf_text(title.upper()), new_x=XPos.LMARGIN, new_y=YPos.NEXT, align="L")
        self.ln(0.5)

    def bullets(self, items: list[str], marker: str = "•", color=INK) -> None:
        for it in items:
            self.font(9.5, "", color)
            self.set_x(self.l_margin + 2)
            self.cell(5, 5, pdf_text(marker))
            self.multi_cell(0, 5, pdf_text(it), new_x=XPos.LMARGIN, new_y=YPos.NEXT, align="L")

    def box(self, label: str, lines: list[tuple[str, str, float]], fill: tuple[int, int, int],
            edge: tuple[int, int, int]) -> None:
        """A tinted box with a label and (text, style, size) lines."""
        x, w = self.l_margin, self.epw
        y0 = self.get_y()
        # measure first, then draw background and text
        self.font(8, "I")
        h = 6
        for text, style, size in lines:
            self.font(size, style)
            h += len(self.multi_cell(w - 8, size * 0.5, pdf_text(text), dry_run=True, output="LINES", align="L")) * size * 0.5
        h += 3
        if y0 + h > self.h - 18:
            self.add_page()
            y0 = self.get_y()
        self.set_fill_color(*fill)
        self.rect(x, y0, w, h, style="F")
        self.set_fill_color(*edge)
        self.rect(x, y0, 1.4, h, style="F")
        self.set_xy(x + 5, y0 + 2)
        self.font(8, "I", edge)
        self.cell(0, 4, pdf_text(label.upper()), new_x=XPos.LMARGIN, new_y=YPos.NEXT, align="L")
        for text, style, size in lines:
            self.set_x(x + 5)
            self.font(size, style)
            self.multi_cell(w - 8, size * 0.5, pdf_text(text), new_x=XPos.LMARGIN, new_y=YPos.NEXT, align="L")
        self.set_y(y0 + h + 2)


def render_call_sheet(script: TeamScript, brand: BrandBrain, trend: Trend | None = None,
                      out_dir: Path | None = None) -> Path:
    """Render ``script`` to ``outputs/scripts/<date>_<concept>_<title>.pdf`` and return the path."""
    out_dir = Path(out_dir or config.SCRIPTS_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    pdf = CallSheetPDF(brand)
    pdf.set_title(pdf_text(f"Team shoot brief: {script.title}"))
    pdf.set_author(pdf_text(f"TrendReel Agent ({brand.disclaimer})"))
    pdf.add_page()

    # header band
    pdf.set_fill_color(*pdf.primary)
    pdf.rect(0, 0, pdf.w, 38, style="F")
    pdf.set_fill_color(*pdf.accent)
    pdf.rect(0, 38, pdf.w, 1.6, style="F")
    pdf.set_xy(14, 8)
    pdf.font(8.5, "I", _tint(pdf.primary, 0.7))
    pdf.cell(0, 5, pdf_text(f"🎬 TEAM SHOOT BRIEF  ·  {script.concept_id.upper()}"))
    pdf.set_xy(14, 8)
    pdf.cell(0, 5, pdf_text(brand.company), align="R")
    pdf.set_xy(14, 14)
    pdf.font(17, "B", (255, 255, 255))
    pdf.multi_cell(pdf.epw - 10, 8, pdf_text(script.title), new_x=XPos.LMARGIN, new_y=YPos.NEXT, max_line_height=8, align="L")
    pdf.set_xy(14, 31)
    pdf.font(7.5, "", _tint(pdf.primary, 0.6))
    pdf.cell(0, 4, pdf_text(brand.disclaimer))
    pdf.set_y(44)

    # meta chips
    chips = [("Length", f"{script.duration_s}s"), ("Location", script.location_in_office),
             ("Post", script.best_post_time or "-")]
    if trend:
        chips.insert(0, ("Trend", trend.name))
    col_w = pdf.epw / len(chips)
    y = pdf.get_y()
    tallest = 0.0
    for i, (k, v) in enumerate(chips):
        pdf.set_xy(pdf.l_margin + i * col_w, y)
        pdf.font(7.5, "I", MUTED)
        pdf.cell(col_w - 3, 4, pdf_text(k.upper()), new_x=XPos.LEFT, new_y=YPos.NEXT)
        pdf.font(9, "B")
        pdf.multi_cell(col_w - 4, 4.6, pdf_text(v), new_x=XPos.LEFT, new_y=YPos.NEXT, align="L")
        tallest = max(tallest, pdf.get_y() - y)
    pdf.set_y(y + tallest + 2)
    pdf.para(script.one_line_pitch, size=10.5, style="I", h=5.5)
    pdf.ln(2)

    if script.fallback_reason:
        pdf.box("Why this is a team shoot", [(script.fallback_reason, "", 9)], (255, 244, 229), (214, 125, 0))

    pdf.box("Hook · first 2 seconds", [(script.hook.first_2s, "", 9.5),
                                       (f"On screen: “{script.hook.on_screen_text}”", "B", 11)],
            _tint(pdf.accent, 0.9), pdf.accent)

    # cast (reset the fill colour: fpdf2 tables fill un-styled rows with the current one)
    pdf.section("Cast")
    pdf.set_fill_color(255, 255, 255)
    with pdf.table(col_widths=(22, 45, 113), line_height=5, padding=(1.2, 2), text_align="LEFT",
                   borders_layout="HORIZONTAL_LINES", first_row_as_headings=False) as t:
        pdf.font(9.5)
        for m in script.cast:
            row = t.row()
            row.cell(pdf_text(m.name), style=FontFace(emphasis="BOLD", color=pdf.primary))
            row.cell(pdf_text(m.role), style=FontFace(emphasis="ITALICS", color=INK))
            row.cell(pdf_text(m.why), style=FontFace(color=MUTED, size_pt=9))

    # shot list
    pdf.section("Shot list")
    pdf.set_fill_color(255, 255, 255)
    pdf.font(8.5)
    heading = FontFace(emphasis="BOLD", color=(255, 255, 255), fill_color=pdf.primary)
    with pdf.table(col_widths=(21, 26, 18, 57, 58), line_height=4.4, padding=(1.4, 1.6), text_align="LEFT",
                   headings_style=heading, borders_layout="NONE", cell_fill_color=LIGHT_BG,
                   cell_fill_mode=TableCellFillMode.ROWS) as t:
        hdr = t.row()
        for h in ("Time", "Shot", "Who", "Action", "Line / [on-screen text]"):
            hdr.cell(h)
        for s in script.shot_list:
            row = t.row()
            for v in (s.timestamp, s.shot, s.who, s.action, s.dialogue_or_text):
                row.cell(pdf_text(v))

    pdf.section("Props")
    pdf.bullets(script.props)

    pdf.section("Audio")
    pdf.para(script.audio_suggestion)

    pdf.section("Posting copy")
    copy_lines = [(script.caption or "-", "", 10)]
    if script.hashtags:
        copy_lines.append((" ".join(script.hashtags), "I", 9))
    if script.cta:
        copy_lines.append((f"CTA: {script.cta}", "B", 9.5))
    if script.offer:
        copy_lines.append((f"Offer (demo only): {script.offer}", "", 9))
    pdf.box("Caption", copy_lines, LIGHT_BG, pdf.primary)

    pdf.section("Don't do")
    pdf.bullets(script.dont_do, marker="×", color=(160, 30, 60))

    if script.ai_alternative:
        pdf.section("AI alternative")
        pdf.para(f"If the team can't shoot this, a modified AI version could work: {script.ai_alternative}",
                 color=MUTED)

    if script.safety_flags:
        pdf.box("Check before posting", [(f, "", 9) for f in script.safety_flags], (255, 235, 238), (200, 30, 60))

    path = out_dir / f"{date.today().isoformat()}_{script.concept_id}_{_slug(script.title)}.pdf"
    pdf.output(str(path))
    return path
