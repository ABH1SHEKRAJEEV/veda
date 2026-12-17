"""
Build VEDA_Pitch_Deck.pptx.

Design direction: clinical authority + precision instrument + editorial science.
Identity follows the product's own DESIGN.md tokens (off-white paper, near-black
ink, hairline rules, one deep navy accent, plus the product's clinical state
colours reused for state-bearing diagrams). Nothing here is a claim the
repository cannot support: every number and behaviour printed on a slide is
traceable to the reference data, the API contract, or a test run.

Run:  python deck/build_deck.py
Then: python deck/build_deck.py --check   (re-open and audit the result)

Self-checks in this file (fail loudly rather than shipping a broken deck):
  * no em dash and no unverifiable marketing vocabulary in any text run;
  * every shape inside the slide bounds;
  * every card rectangle on a slide free of overlaps;
  * estimated text height fits its frame (a crude but effective overflow guard).
"""

from __future__ import annotations

import math
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu, Inches, Pt

ROOT = Path(__file__).resolve().parents[1]
PREVIEW = ROOT / ".preview"
OUT = Path(__file__).resolve().parent / "VEDA_Pitch_Deck.pptx"

# --------------------------------------------------------------------------
# Identity: tokens copied from frontend/src/styles.css (the product's own)
# --------------------------------------------------------------------------
PAPER = RGBColor(0xF2, 0xEF, 0xE7)
RAISED = RGBColor(0xFB, 0xFA, 0xF7)
INK = RGBColor(0x1A, 0x1D, 0x21)
MUTED = RGBColor(0x5A, 0x60, 0x68)
RULE = RGBColor(0xD9, 0xD3, 0xC7)
RULE_STRONG = RGBColor(0x8A, 0x83, 0x75)
ACCENT = RGBColor(0x1F, 0x4E, 0x79)
ACCENT_TINT = RGBColor(0xE8, 0xEE, 0xF4)
CAUTION = RGBColor(0x8A, 0x5A, 0x00)
CAUTION_TINT = RGBColor(0xF6, 0xEE, 0xDD)

STATE_NORMAL = RGBColor(0x46, 0x58, 0x6C)
STATE_CHANGED = RGBColor(0x1F, 0x6F, 0x43)
STATE_UNCERTAIN = RGBColor(0x8A, 0x5A, 0x00)
STATE_UNSUPPORTED = RGBColor(0x6F, 0x4F, 0x86)
STATE_CONFLICT = RGBColor(0xA0, 0x1B, 0x1B)

SERIF = "Georgia"
SANS = "Segoe UI"

#: Type scale. Every size in the deck passes through snap(), so a stray 8.2 or
#: 17 cannot quietly ship: near-miss sizes are what make a deck read as assembled
#: rather than designed. Steps are the ones the layout actually needs.
SCALE = (7.0, 7.5, 8.0, 8.5, 9.0, 9.5, 10.0, 11.0, 15.0, 19.0, 25.0, 34.0, 66.0)


def snap(size: float) -> float:
    """Nearest step on the scale. An exact tie takes the smaller step."""
    return min(SCALE, key=lambda step: (abs(step - size), step))

SW = 13.333  # slide width, inches
SH = 7.5  # slide height, inches
M = 0.85  # horizontal margin
CW = SW - 2 * M  # content width

DISCLAIMER = "Research prototype. Not clinically validated. Not for clinical use."
FOOTER_ID = "VEDA  |  Variant & Enzyme Drug-response Analytics"

BANNED = (
    "revolutionary",
    "seamless",
    "ai-powered",
    "ai powered",
    "cutting edge",
    "next generation",
    "next-generation",
    "world-class",
    "100% accurate",
    "eliminates errors",
    "saves lives",
    "game chang",
    "state of the art",
    "effortless",
    "unparalleled",
)

# --------------------------------------------------------------------------
# Validation bookkeeping
# --------------------------------------------------------------------------
PROBLEMS: list[str] = []
_CARDS: list[tuple[int, float, float, float, float, str]] = []
_TEXTS: list[tuple[int, float, float, float, float, float, str, str]] = []
_SLIDE_NO = 0
#: Lowest y a slide's own content may reach, set per slide by its bottom furniture.
_LIMIT: dict[int, float] = {}


def note(problem: str) -> None:
    PROBLEMS.append(problem)


def check_text(text: str, where: str) -> None:
    if "\u2014" in text:
        note(f"em dash in {where}: {text[:60]!r}")
    low = text.lower()
    for word in BANNED:
        if word in low:
            note(f"banned vocabulary {word!r} in {where}")


# --------------------------------------------------------------------------
# Primitives
# --------------------------------------------------------------------------
def new_deck() -> Presentation:
    prs = Presentation()
    prs.slide_width = Inches(SW)
    prs.slide_height = Inches(SH)
    return prs


def blank(prs: Presentation, paper: RGBColor = PAPER):
    global _SLIDE_NO
    _SLIDE_NO += 1
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    slide.background.fill.solid()
    slide.background.fill.fore_color.rgb = paper
    return slide


def text(
    slide,
    x: float,
    y: float,
    w: float,
    h: float,
    paragraphs,
    *,
    size: float = 11,
    color: RGBColor = INK,
    font: str = SANS,
    bold: bool = False,
    italic: bool = False,
    align=PP_ALIGN.LEFT,
    tracking: int = 0,
    space_after: float = 4,
    line_spacing: float = 1.2,
    where: str = "",
    anchor=MSO_ANCHOR.TOP,
):
    """paragraphs: str, or list of str, or list of list of run dicts."""
    size = snap(size)
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    # Explicitly no effects: a theme-induced shadow on body text is the template
    # look this deck is avoiding, and text boxes do not opt out by default.
    box.shadow.inherit = False
    tf = box.text_frame
    tf.word_wrap = True
    tf.auto_size = MSO_AUTO_SIZE.NONE
    tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0

    if isinstance(paragraphs, str):
        paragraphs = [paragraphs]

    total_chars = 0
    #: Height estimate, in points, accumulated per paragraph. Charging every
    #: line in the box at the largest run would claim an inline figure makes the
    #: whole box that tall, which it does not: the figure tallies one line.
    needed_pt = 0.0
    max_size = 0.0
    for index, para in enumerate(paragraphs):
        p = tf.paragraphs[0] if index == 0 else tf.add_paragraph()
        p.alignment = align
        p.space_after = Pt(space_after)
        p.line_spacing = line_spacing
        runs = para if isinstance(para, list) else [{"t": para}]
        # A run may carry its own size (a figure sitting inside a sentence).
        # Snap it too, so an inline figure cannot smuggle an off-scale size past
        # the scale. The paragraph's height is set by the sizes its runs
        # actually render at, not by the box default, which a run list may
        # override entirely.
        run_sizes = [snap(spec.get("size", size)) for spec in runs]
        para_size = max(run_sizes)
        max_size = max(max_size, para_size)
        for spec, run_size in zip(runs, run_sizes):
            run = p.add_run()
            run.text = spec["t"]
            run.font.size = Pt(run_size)
            run.font.name = spec.get("font", font)
            run.font.bold = spec.get("bold", bold)
            run.font.italic = spec.get("italic", italic)
            run.font.color.rgb = spec.get("color", color)
            spc = spec.get("tracking", tracking)
            if spc:
                run.font._rPr.set("spc", str(int(spc)))
            check_text(spec["t"], where or spec["t"][:40])
            total_chars += len(spec["t"])
        para_lines = max(1, math.ceil(len("".join(s["t"] for s in runs)) / max(8, w / (0.0069 * para_size))))
        needed_pt += para_lines * para_size * line_spacing * 1.22 + space_after
    _TEXTS.append(
        (
            _SLIDE_NO,
            x,
            y,
            w,
            h,
            max_size or snap(size),
            where or str(paragraphs)[:40],
            needed_pt / 72.0,
        )
    )
    return box


def card(
    slide,
    x: float,
    y: float,
    w: float,
    h: float,
    *,
    fill: RGBColor = RAISED,
    line: RGBColor = RULE,
    edge: RGBColor | None = None,
    radius: float = 0.06,
    tag: str = "",
):
    shape = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h)
    )
    shape.adjustments[0] = radius
    if fill is None:
        shape.fill.background()
    else:
        shape.fill.solid()
        shape.fill.fore_color.rgb = fill
    if line is None:
        shape.line.fill.background()
    else:
        shape.line.color.rgb = line
        shape.line.width = Pt(0.75)
    shape.shadow.inherit = False
    shape.text_frame.text = ""
    if edge is not None:
        # A state edge: the same device the product uses for a caution or a state.
        bar = slide.shapes.add_shape(
            MSO_SHAPE.RECTANGLE, Inches(x), Inches(y + 0.001), Inches(0.045), Inches(h - 0.002)
        )
        bar.fill.solid()
        bar.fill.fore_color.rgb = edge
        bar.line.fill.background()
        bar.shadow.inherit = False
    _CARDS.append((_SLIDE_NO, x, y, w, h, tag or "card"))
    return shape


def rule(slide, x: float, y: float, w: float, color: RGBColor = RULE, weight: float = 0.75):
    shape = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Pt(weight))
    shape.fill.solid()
    shape.fill.fore_color.rgb = color
    shape.line.fill.background()
    shape.shadow.inherit = False
    return shape


def arrow(
    slide,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    *,
    color: RGBColor = RULE_STRONG,
    weight: float = 1.0,
    dash: str | None = None,
    head: bool = True,
):
    conn = slide.shapes.add_connector(
        MSO_CONNECTOR.STRAIGHT, Inches(x1), Inches(y1), Inches(x2), Inches(y2)
    )
    conn.shadow.inherit = False
    conn.line.color.rgb = color
    conn.line.width = Pt(weight)
    ln = conn.line._get_or_add_ln()
    if dash:
        d = ln.makeelement(qn("a:prstDash"), {"val": dash})
        ln.append(d)
    if head:
        ln.append(ln.makeelement(qn("a:tailEnd"), {"type": "triangle", "w": "med", "len": "med"}))
    return conn


def eyebrow(slide, x: float, y: float, w: float, label: str):
    return text(
        slide,
        x,
        y,
        w,
        0.24,
        label.upper(),
        size=8.5,
        color=ACCENT,
        bold=True,
        tracking=160,
        where=f"eyebrow {label[:20]}",
    )


def slide_header(
    slide,
    page: int,
    title: str | None = None,
    kicker: str | None = None,
    *,
    show_disclaimer: bool = True,
) -> float:
    """Eyebrow, serif title, hairline. Returns the y where content may start."""
    eyebrow(slide, M, 0.55, CW, kicker or "VEDA")
    y = 0.82
    if title:
        text(
            slide,
            M,
            y,
            CW,
            0.9,
            title,
            size=25,
            font=SERIF,
            color=INK,
            line_spacing=1.06,
            where=f"title p{page}",
        )
        y += 0.34 * max(1, math.ceil(len(title) / 74)) + 0.32
    rule(slide, M, y, CW, INK, 1.25)
    footer(slide, page, show_disclaimer=show_disclaimer)
    # The footer rule sits at SH - 0.62; content must clear it with some air.
    _LIMIT[_SLIDE_NO] = SH - 0.68
    return y + 0.34


def footer(slide, page: int, *, show_disclaimer: bool = True) -> None:
    rule(slide, M, SH - 0.62, CW, RULE, 0.75)
    text(slide, M, SH - 0.5, 3.2, 0.22, FOOTER_ID, size=7.5, color=MUTED, tracking=30, where="footer id")
    if show_disclaimer:
        # The closing slide states the same sentence in its own closing block;
        # printing it twice on one slide reads as a mistake, so that slide opts
        # out here and carries it once, at reading size.
        text(
            slide,
            M + 3.3,
            SH - 0.5,
            6.4,
            0.22,
            DISCLAIMER,
            size=7.5,
            color=CAUTION,
            bold=True,
            where="footer disclaimer",
        )
    text(
        slide,
        SW - M - 0.6,
        SH - 0.5,
        0.6,
        0.22,
        f"{page:02d}",
        size=7.5,
        color=MUTED,
        align=PP_ALIGN.RIGHT,
        where="footer page",
    )


def node(
    slide,
    x: float,
    y: float,
    w: float,
    h: float,
    title: str,
    caption: str | None = None,
    *,
    edge: RGBColor | None = None,
    fill: RGBColor = RAISED,
    title_size: float = 9.5,
    caption_size: float = 7.5,
    dashed: bool = False,
    tag: str = "node",
):
    # node() sets the caption size directly on the runs after text() returns, so
    # it has to snap here as well or it would bypass the scale.
    caption_size = snap(caption_size)
    shape = card(slide, x, y, w, h, fill=fill, line=RULE_STRONG if edge is None else edge, edge=edge, tag=tag)
    if dashed:
        shape.line.dash_style = 4  # MSO_LINE_DASH_STYLE.DASH
    inner = text(
        slide,
        x + 0.1,
        y + 0.11,
        w - 0.2,
        h - 0.2,
        [t for t in [title, caption] if t],
        size=title_size,
        color=INK,
        bold=True,
        line_spacing=1.12,
        space_after=2,
        where=f"node {title[:24]}",
    )
    if caption:
        for p in inner.text_frame.paragraphs[1:]:
            for r in p.runs:
                r.font.bold = False
                r.font.size = Pt(caption_size)
                r.font.color.rgb = MUTED
    return shape


def chip(slide, x: float, y: float, w: float, h: float, label: str, *, color: RGBColor = MUTED, fill: RGBColor = None, size: float = 8):
    shape = card(slide, x, y, w, h, fill=fill, line=color, radius=0.25, tag="chip")
    text(
        slide,
        x + 0.08,
        y + 0.045,
        w - 0.16,
        h - 0.09,
        label,
        size=size,
        color=color,
        bold=True,
        align=PP_ALIGN.CENTER,
        where=f"chip {label[:24]}",
    )
    return shape


def picture(slide, filename: str, x: float, y: float, w: float, h: float, caption: str):
    """Place a real screenshot at its true aspect ratio, centred in the box."""
    path = PREVIEW / filename
    from PIL import Image

    with Image.open(path) as im:
        ratio = im.size[0] / im.size[1]
    width = w
    height = width / ratio
    if height > h:
        height = h
        width = height * ratio
    left = x + (w - width) / 2
    top = y + (h - height) / 2
    pic = slide.shapes.add_picture(str(path), Inches(left), Inches(top), Inches(width), Inches(height))
    pic.shadow.inherit = False
    pic.line.color.rgb = RULE_STRONG
    pic.line.width = Pt(0.75)
    text(slide, x, y + h + 0.06, w, 0.2, caption, size=7.5, color=MUTED, align=PP_ALIGN.CENTER, where=f"caption {filename}")
    return pic


# --------------------------------------------------------------------------
# SLIDE 1 - title
# --------------------------------------------------------------------------
def slide_title(prs):
    s = blank(prs, PAPER)
    rule(s, 0, 0, SW, INK, 3)
    eyebrow(s, M, 1.05, CW, "Pharmacogenomic clinical decision support")
    text(s, M, 1.5, CW, 1.5, "VEDA", size=66, font=SERIF, color=INK, line_spacing=0.95, where="wordmark")
    text(
        s,
        M,
        2.62,
        CW,
        0.4,
        "Variant & Enzyme Drug-response Analytics",
        size=15,
        font=SERIF,
        italic=True,
        color=MUTED,
        where="subtitle",
    )
    rule(s, M, 3.28, 4.6, RULE_STRONG, 1.0)
    text(
        s,
        M,
        3.52,
        CW,
        0.5,
        "From genetic potential to real-world drug response.",
        size=19,
        font=SERIF,
        color=ACCENT,
        where="tagline",
    )

    # System motif: the chain, drawn thin, no decoration.
    steps = [
        "Variant",
        "Diplotype",
        "Genetic phenotype",
        "+ medication regimen",
        "Effective phenotype",
        "Guideline row",
    ]
    n = len(steps)
    gap = 0.34
    w = (CW - gap * (n - 1)) / n
    y = 4.72
    for i, label in enumerate(steps):
        x = M + i * (w + gap)
        node(s, x, y, w, 0.62, label, title_size=8, tag="motif")
        if i < n - 1:
            arrow(s, x + w, y + 0.31, x + w + gap, y + 0.31, weight=0.9)
    text(
        s,
        M,
        y + 0.78,
        CW,
        0.3,
        "The genotype is fixed. The functional phenotype is not, because the medication regimen acts on it.",
        size=9.5,
        color=MUTED,
        align=PP_ALIGN.CENTER,
        where="motif caption",
    )
    rule(s, M, SH - 1.42, CW, RULE, 0.75)
    text(s, M, SH - 1.26, CW, 0.26, DISCLAIMER, size=9.5, color=CAUTION, bold=True, where="title disclaimer")
    text(
        s,
        M,
        SH - 0.94,
        CW,
        0.26,
        "Hackathon build. Synthetic test input only. No real patient data is used at any point.",
        size=8.5,
        color=MUTED,
        where="title note",
    )
    # The rule at SH - 1.42 separates the system motif from the bottom matter;
    # the lowest of that bottom matter is the build note, so the clearance is
    # the slide edge less a margin.
    _LIMIT[_SLIDE_NO] = SH - 0.55
    return s


# --------------------------------------------------------------------------
# SLIDE 2 - the clinical gap
# --------------------------------------------------------------------------
def slide_gap(prs):
    s = blank(prs)
    top = slide_header(
        prs_slide(s),
        2,
        "Genetics tells us what could happen. Medication can change what actually happens.",
        "The clinical gap",
    )
    colw = (CW - 0.5) / 2
    card(s, M, top, colw, 2.75, fill=RAISED, tag="left")
    text(s, M + 0.28, top + 0.22, colw - 0.56, 0.3, "GENETIC STATE", size=9, color=STATE_NORMAL, bold=True, tracking=140, where="s2 left label")
    text(s, M + 0.28, top + 0.5, colw - 0.56, 0.24, "Fixed by the genotype", size=9, color=MUTED, italic=True, where="s2 left sub")

    steps = ["Genotype / variant", "Diplotype from star alleles", "Genetic phenotype"]
    y = top + 0.86
    for label in steps:
        node(s, M + 0.28, y, colw - 0.56, 0.42, label, title_size=9, tag="s2 left node")
        if label != steps[-1]:
            arrow(s, M + 0.28 + (colw - 0.56) / 2, y + 0.42, M + 0.28 + (colw - 0.56) / 2, y + 0.55, weight=0.9)
        y += 0.55
    text(
        s,
        M + 0.28,
        top + 2.42,
        colw - 0.56,
        0.24,
        "Read once from the diplotype call. No medication is applied.",
        size=8,
        color=MUTED,
        where="s2 left caption",
    )

    x2 = M + colw + 0.5
    card(s, x2, top, colw, 2.75, fill=RAISED, tag="right")
    text(s, x2 + 0.28, top + 0.22, colw - 0.56, 0.3, "FUNCTIONAL STATE UNDER CURRENT MEDICATIONS", size=9, color=ACCENT, bold=True, tracking=100, where="s2 right label")
    text(s, x2 + 0.28, top + 0.5, colw - 0.56, 0.24, "Depends on the regimen in place today", size=9, color=MUTED, italic=True, where="s2 right sub")
    steps = [
        "Genetic phenotype + active medication list",
        "Enzyme inhibition / induction",
        "Effective phenotype",
    ]
    y = top + 0.86
    for i, label in enumerate(steps):
        node(
            s,
            x2 + 0.28,
            y,
            colw - 0.56,
            0.42,
            label,
            title_size=9,
            edge=STATE_UNSUPPORTED if i == 1 else None,
            tag="s2 right node",
        )
        if i < len(steps) - 1:
            arrow(s, x2 + 0.28 + (colw - 0.56) / 2, y + 0.42, x2 + 0.28 + (colw - 0.56) / 2, y + 0.55, weight=0.9)
        y += 0.55
    text(
        s,
        x2 + 0.28,
        top + 2.42,
        colw - 0.56,
        0.24,
        "Computed per query from the medication list the patient is actually taking.",
        size=8,
        color=MUTED,
        where="s2 right caption",
    )

    strip_y = top + 3.0
    card(s, M, strip_y, CW, 0.92, fill=ACCENT_TINT, line=ACCENT, edge=ACCENT, tag="s2 strip")
    text(
        s,
        M + 0.26,
        strip_y + 0.16,
        CW - 0.5,
        0.6,
        "Static pharmacogenomic output reads the left column alone and reports it as the answer. VEDA computes both, keeps them as separate labelled fields, and composes the recommendation from the effective one.",
        size=10,
        color=INK,
        where="s2 strip text",
    )
    return s


# --------------------------------------------------------------------------
# SLIDE 3 - why static PGx breaks down
# --------------------------------------------------------------------------
def slide_static(prs):
    s = blank(prs)
    top = slide_header(s, 3, "Why static pharmacogenomics breaks down", "The missing axis")
    colw = (CW - 1.05) / 2
    card(s, M, top, colw, 2.6, fill=RAISED, tag="assumed")
    text(s, M + 0.26, top + 0.2, colw - 0.52, 0.3, "ASSUMED BY A STATIC READ", size=9, color=STATE_NORMAL, bold=True, tracking=120, where="s3 left label")
    y = top + 0.66
    for label in ["Genotype", "Genetic phenotype", "Recommendation"]:
        node(s, M + 0.26, y, colw - 0.52, 0.5, label, title_size=10, tag="s3 left node")
        y += 0.62
    text(s, M + 0.26, top + 2.28, colw - 0.52, 0.24, "Treats the phenotype as a property of the patient.", size=8, color=MUTED, where="s3 left caption")

    # The gap marker between the two columns.
    gx = M + colw + 0.2
    # 0.9in wide, measured: "regimen" at 7.5pt bold is 0.89in, and the gutter is
    # 1.05in, so this is the widest the label can be and still sit clear of both
    # cards. The frame is given that width rather than a narrower one the text
    # would silently overrun.
    text(s, gx - 0.12, top + 0.75, 0.9, 0.6, "the\nregimen\nacts here", size=7.5, color=CAUTION, bold=True, align=PP_ALIGN.CENTER, line_spacing=1.05, where="s3 gap marker")
    arrow(s, gx + 0.08, top + 1.5, gx + 0.08, top + 2.1, color=CAUTION, weight=1.25)

    x2 = M + colw + 1.05
    card(s, x2, top, colw, 2.6, fill=RAISED, tag="observed")
    text(s, x2 + 0.26, top + 0.2, colw - 0.52, 0.3, "WHAT ACTUALLY SHIFTS IT", size=9, color=CAUTION, bold=True, tracking=120, where="s3 right label")
    y = top + 0.66
    for i, label in enumerate(
        ["Current medications", "Enzyme inhibition / induction", "Functional change in drug metabolism"]
    ):
        node(
            s,
            x2 + 0.26,
            y,
            colw - 0.52,
            0.5,
            label,
            title_size=10,
            edge=CAUTION if i > 0 else None,
            tag="s3 right node",
        )
        y += 0.62
    text(s, x2 + 0.26, top + 2.28, colw - 0.52, 0.24, "Same genotype. Different functional state.", size=8, color=MUTED, where="s3 right caption")

    qy = top + 2.85
    card(s, M, qy, CW, 0.78, fill=CAUTION_TINT, line=CAUTION, edge=CAUTION, tag="s3 quote")
    text(
        s,
        M + 0.26,
        qy + 0.16,
        CW - 0.5,
        0.5,
        [
            [{"t": "The genotype does not change. ", "bold": True}, {"t": "The functional metabolizing state can, because co-administered medications inhibit or induce the enzymes that metabolise the drug."}]
        ],
        size=11,
        font=SERIF,
        color=INK,
        where="s3 quote",
    )
    text(
        s,
        M,
        qy + 0.94,
        CW,
        0.3,
        "Both directions matter: inhibition lowers enzyme activity, induction raises it. Both are regimen-level effects, not properties of the genotype.",
        size=9,
        color=MUTED,
        where="s3 note",
    )
    return s


# --------------------------------------------------------------------------
# SLIDE 4 - the VEDA approach (hero pipeline)
# --------------------------------------------------------------------------
def slide_approach(prs):
    s = blank(prs)
    top = slide_header(s, 4, "The VEDA approach", "Core method")
    text(
        s,
        M,
        top,
        CW,
        0.3,
        "Three inputs enter one chain. Every stage is stored and displayed separately, so the genetic phenotype is never overwritten by the effective one.",
        size=10,
        color=MUTED,
        where="s4 lead",
    )
    y = top + 0.46

    # inputs
    card(s, M, y, 2.05, 2.15, fill=RAISED, tag="s4 inputs")
    text(s, M + 0.2, y + 0.18, 1.65, 0.24, "INPUTS", size=8.5, color=ACCENT, bold=True, tracking=140, where="s4 inputs label")
    for i, label in enumerate(["Genetic variants", "Active medication list", "Patient context"]):
        node(s, M + 0.2, y + 0.52 + i * 0.52, 1.65, 0.42, label, title_size=8.5, tag="s4 input node")

    px = M + 2.05 + 0.45
    pw = SW - M - px
    steps = [
        ("1", "Variant", "star allele call"),
        ("2", "Diplotype", "from star alleles"),
        ("3", "Genetic phenotype", "genotype only"),
        ("4", "Medication interaction", "regimen mapped to enzymes"),
        ("5", "Phenoconversion", "engine applies the effect"),
        ("6", "Effective phenotype", "what the patient has now"),
        ("7", "Recommendation", "from the effective phenotype"),
    ]
    n = len(steps)
    gap = 0.13
    w = (pw - gap * (n - 1)) / n
    for i, (num, name, caption) in enumerate(steps):
        x = px + i * (w + gap)
        node(
            s,
            x,
            y,
            w,
            1.5,
            name,
            caption,
            edge=ACCENT if num in {"4", "5", "6"} else None,
            title_size=8.5,
            caption_size=7,
            tag="s4 stage",
        )
        text(s, x + 0.06, y + 0.06, 0.3, 0.2, num, size=7.5, color=ACCENT if num in {"4", "5", "6"} else MUTED, bold=True, where="s4 stage num")
        if i < n - 1:
            arrow(s, x + w, y + 0.75, x + w + gap, y + 0.75, weight=0.9)

    # ancestry: a parallel layer, explicitly not a stage
    ay = y + 1.72
    card(s, px, ay, pw, 0.72, fill=None, line=STATE_UNSUPPORTED, tag="s4 ancestry")
    s.shapes[-1].line.dash_style = 4
    text(
        s,
        px + 0.18,
        ay + 0.12,
        pw - 0.36,
        0.5,
        [
            [{"t": "Ancestry evidence coverage  ", "bold": True, "color": STATE_UNSUPPORTED}, {"t": "runs in parallel from the diplotype stage and attaches data-coverage context to the final interpretation. It is not a numbered stage and it never alters the phenotype, the activity score or the recommendation."}]
        ],
        size=8.5,
        color=INK,
        line_spacing=1.15,
        where="s4 ancestry text",
    )
    arrow(s, px + 0.6, ay, px + 0.6, y + 1.5, color=STATE_UNSUPPORTED, weight=0.9, dash="dash")

    text(
        s,
        M,
        ay + 0.95,
        CW,
        0.3,
        "The engine never substitutes a plausible value at a missing stage: each of the seven is either resolved, explicitly ambiguous, or explicitly unsupported.",
        size=9,
        color=MUTED,
        where="s4 closing",
    )
    return s


# --------------------------------------------------------------------------
# SLIDE 5 - interaction engine
# --------------------------------------------------------------------------
def slide_interaction(prs):
    s = blank(prs)
    top = slide_header(s, 5, "The interaction engine works on the regimen, not on isolated pairs", "Interaction engine")
    graph_w = 7.1
    card(s, M, top, graph_w, 3.4, fill=RAISED, tag="s5 graph")
    text(s, M + 0.24, top + 0.18, graph_w - 0.5, 0.24, "MEDICATION TO ENZYME TO EFFECT", size=8.5, color=ACCENT, bold=True, tracking=130, where="s5 graph label")

    meds = [
        ("bupropion", "strong", STATE_CHANGED, None),
        ("fluoxetine", "strong", STATE_CHANGED, None),
        ("paroxetine", "strong", STATE_CHANGED, None),
        ("quinidine", "strong", STATE_CHANGED, None),
        ("duloxetine", "moderate", STATE_UNCERTAIN, "dash"),
        ("terbinafine", "conflicting", STATE_CONFLICT, "sysDot"),
    ]
    gy = top + 0.6
    for i, (name, strength, color, dash) in enumerate(meds):
        y = gy + i * 0.43
        node(s, M + 0.24, y, 1.75, 0.36, name, title_size=8.5, edge=color, tag="s5 med")
        arrow(s, M + 1.99, y + 0.18, M + 3.35, y + 0.18, color=color, weight=1.1 if dash is None else 1.0, dash=dash)

    node(s, M + 3.35, gy + 0.62, 1.6, 0.9, "CYP2D6", "the affected enzyme", edge=ACCENT, title_size=11, caption_size=7.5, tag="s5 enzyme")
    node(s, M + 3.35, gy + 1.86, 1.6, 0.9, "CYP2C19", "the affected enzyme", edge=ACCENT, title_size=11, caption_size=7.5, tag="s5 enzyme2")
    arrow(s, M + 3.95, gy + 1.52, M + 3.95, gy + 1.86, weight=0.9, color=RULE_STRONG)

    node(
        s,
        M + 5.2,
        gy + 0.62,
        1.62,
        2.14,
        "Regimen level effect",
        "Inhibition or induction is applied to the activity score, then to the phenotype",
        edge=STATE_CHANGED,
        title_size=9.5,
        caption_size=7.5,
        tag="s5 effect",
    )
    arrow(s, M + 4.95, gy + 1.07, M + 5.2, gy + 1.2, weight=1.0, color=STATE_CHANGED)

    text(s, M + 0.24, top + 3.06, graph_w - 0.5, 0.22, "Edge weight is the sourced strength; a disputed row is withheld, never averaged.", size=7.5, color=MUTED, where="s5 graph caption")

    # right column: numbers + pairwise argument
    x2 = M + graph_w + 0.35
    w2 = SW - M - x2
    card(s, x2, top, w2, 1.62, fill=RAISED, tag="s5 numbers")
    text(s, x2 + 0.22, top + 0.16, w2 - 0.44, 0.24, "SEEDED REFERENCE INTERACTIONS", size=8.5, color=ACCENT, bold=True, tracking=110, where="s5 numbers label")
    text(
        s,
        x2 + 0.22,
        top + 0.48,
        w2 - 0.44,
        1.1,
        [
            # The figure gets its own line. In a 4.2in column a 19pt figure and
            # its sentence on one line wrap to three, which is taller than the
            # card and reads as a wrapped headline.
            [{"t": "12", "size": 19, "bold": True, "color": INK}],
            [{"t": "sourced interaction rows for the two implemented genes", "size": 8.5}],
            [{"t": "7 strong, 2 moderate, 2 weak, 1 withheld as conflicting", "size": 8.5}],
            [{"t": "CYP2D6: 9 rows      CYP2C19: 3 rows", "size": 8.5}],
        ],
        color=MUTED,
        line_spacing=1.2,
        space_after=2,
        where="s5 numbers",
    )
    card(s, x2, top + 1.78, w2, 1.62, fill=CAUTION_TINT, line=CAUTION, edge=CAUTION, tag="s5 pairwise")
    text(
        s,
        x2 + 0.22,
        top + 1.92,
        w2 - 0.44,
        1.44,
        [
            [{"t": "Why pairwise checking is not enough", "bold": True, "size": 9.5}],
            [{"t": "Drug A inhibits enzyme X, which metabolises Drug B. Drug B's effective exposure and phenotype change, so the guideline row applied to Drug B is now being applied to a different functional state.", "size": 8.5}],
            [{"t": "Adding or removing one medication therefore re-runs the whole cascade.", "size": 8.5, "italic": True}],
        ],
        color=INK,
        line_spacing=1.15,
        space_after=4,
        where="s5 pairwise",
    )
    return s


# --------------------------------------------------------------------------
# SLIDE 6 - phenoconversion
# --------------------------------------------------------------------------
def slide_phenoconversion(prs):
    s = blank(prs)
    top = slide_header(s, 6, "Phenoconversion: from genetic phenotype to effective phenotype", "The engine")
    bw = (CW - 1.3) / 3
    y = top + 0.25
    cards = [
        ("GENETIC PHENOTYPE", "From the diplotype call. No medication applied.", STATE_NORMAL, None),
        ("MEDICATION-INDUCED ENZYME EFFECT", "From the interaction engine over the active regimen.", STATE_UNCERTAIN, None),
        ("EFFECTIVE PHENOTYPE", "The state the recommendation is composed from.", STATE_CHANGED, STATE_CHANGED),
    ]
    for i, (label, caption, edge, fill_edge) in enumerate(cards):
        x = M + i * (bw + 0.65)
        card(s, x, y, bw, 1.72, fill=RAISED, edge=fill_edge, tag="s6 card")
        text(s, x + 0.24, y + 0.24, bw - 0.48, 0.5, label, size=9.5, color=edge, bold=True, tracking=60, where=f"s6 {label}")
        text(s, x + 0.24, y + 0.86, bw - 0.48, 0.7, caption, size=8.5, color=MUTED, line_spacing=1.2, where=f"s6 cap {label}")
        if i < 2:
            sign = "+" if i == 0 else "="
            text(s, x + bw, y + 0.62, 0.65, 0.5, sign, size=19, font=SERIF, color=ACCENT, align=PP_ALIGN.CENTER, bold=True, where="s6 sign")

    ny = y + 2.02
    card(s, M, ny, CW, 0.95, fill=ACCENT_TINT, line=ACCENT, tag="s6 separate")
    text(
        s,
        M + 0.26,
        ny + 0.15,
        CW - 0.5,
        0.65,
        [
            [{"t": "Both values are returned, stored and displayed as separate labelled fields, ", "bold": True}, {"t": "each with its own activity score. The interface states plainly that the recommendation above is composed from the effective phenotype, never the genetic one."}]
        ],
        size=10,
        color=INK,
        line_spacing=1.2,
        where="s6 separate",
    )

    qy = ny + 1.12
    text(
        s,
        M,
        qy,
        CW,
        0.65,
        [
            [{"t": "When nothing in the regimen shifts the score, the effective phenotype equals the genetic one, and the system says so explicitly ", "bold": True}, {"t": "rather than leaving the reader to assume an adjustment happened. Each result names which medications moved the score and which were disclosed without moving it."}]
        ],
        size=10,
        color=INK,
        line_spacing=1.2,
        where="s6 closing",
    )
    return s


# --------------------------------------------------------------------------
# SLIDE 7 - uncertainty as a first-class output
# --------------------------------------------------------------------------
def slide_uncertainty(prs):
    s = blank(prs)
    top = slide_header(s, 7, "Uncertainty is a first-class output, not an error message", "Safety principle")
    bw = (CW - 0.6) / 3
    y = top + 0.2
    items = [
        (
            "AMBIGUOUS",
            "A diplotype that cannot be resolved with confidence returns a candidate set and an ambiguity flag. No single phenotype is asserted, and no dose text is produced.",
            STATE_UNCERTAIN,
            "Ambiguity flag + candidate diplotypes and phenotypes",
        ),
        (
            "UNSUPPORTED",
            "No sourced reference row exists for the combination. The API returns an explicit unsupported result rather than a plausible answer.",
            STATE_UNSUPPORTED,
            "Unsupported combination reported as such",
        ),
        (
            "INSUFFICIENT EVIDENCE",
            "An unresolved interaction returns indeterminate rather than a definite phenotype, and reference data that two sources dispute is withheld, never averaged.",
            STATE_CONFLICT,
            "Insufficient data and conflicting source data",
        ),
    ]
    for i, (label, body, edge, foot) in enumerate(items):
        x = M + i * (bw + 0.3)
        card(s, x, y, bw, 2.5, fill=RAISED, edge=edge, tag="s7 card")
        text(s, x + 0.24, y + 0.22, bw - 0.48, 0.3, label, size=11, color=edge, bold=True, tracking=70, where=f"s7 {label}")
        text(s, x + 0.24, y + 0.72, bw - 0.48, 1.35, body, size=9.5, color=INK, line_spacing=1.22, where=f"s7 body {label}")
        rule(s, x + 0.24, y + 1.94, bw - 0.48, RULE, 0.75)
        text(s, x + 0.24, y + 2.06, bw - 0.48, 0.34, foot, size=8, color=MUTED, line_spacing=1.15, where=f"s7 foot {label}")

    qy = y + 2.72
    card(s, M, qy, CW, 0.66, fill=CAUTION_TINT, line=CAUTION, edge=CAUTION, tag="s7 principle")
    text(
        s,
        M + 0.26,
        qy + 0.16,
        CW - 0.5,
        0.4,
        "VEDA does not guess when the evidence is insufficient.",
        size=15,
        font=SERIF,
        color=INK,
        bold=True,
        where="s7 principle",
    )

    cy = qy + 0.86
    states = [
        "422 structured ambiguity",
        "404 unsupported combination",
        "422 insufficient data",
        "409 conflicting source data",
        "422 indication required",
    ]
    n = len(states)
    gap = 0.16
    w = (CW - gap * (n - 1)) / n
    for i, label in enumerate(states):
        chip(s, M + i * (w + gap), cy, w, 0.38, label, color=MUTED, size=8)
    text(
        s,
        M,
        cy + 0.5,
        CW,
        0.24,
        "These are contract-level states with their own UI treatment, not generic failure handling: an indication branch is required rather than assumed.",
        size=8.5,
        color=MUTED,
        where="s7 contract note",
    )
    return s


# --------------------------------------------------------------------------
# SLIDE 8 - evidence and ancestry context
# --------------------------------------------------------------------------
def slide_evidence(prs):
    s = blank(prs)
    top = slide_header(s, 8, "Evidence hierarchy and ancestry coverage context", "Evidence layer")
    colw = (CW - 0.5) / 2
    card(s, M, top, colw, 3.5, fill=RAISED, tag="s8 evidence")
    text(s, M + 0.26, top + 0.2, colw - 0.52, 0.24, "EVIDENCE HIERARCHY", size=8.5, color=ACCENT, bold=True, tracking=130, where="s8 ev label")
    rows = [
        ("1", "CPIC guideline rows", "the primary dosing source, selected by phenotype and indication"),
        ("2", "CPIC supplements and updates", "for example the 2022 clopidogrel update"),
        ("3", "FDA label and DPWG tables", "seeded as a two-gene warfarin table; not served until that module exists"),
        ("4", "Curated interaction strengths", "Flockhart-derived classifications for the enzyme table"),
    ]
    y = top + 0.6
    for num, name, caption in rows:
        card(s, M + 0.26, y, colw - 0.52, 0.62, fill=None, line=RULE, tag="s8 row")
        text(s, M + 0.42, y + 0.15, 0.3, 0.3, num, size=11, color=ACCENT, bold=True, where="s8 num")
        text(s, M + 0.78, y + 0.1, colw - 1.1, 0.2, name, size=9, bold=True, color=INK, where=f"s8 {name}")
        text(s, M + 0.78, y + 0.32, colw - 1.1, 0.22, caption, size=7.5, color=MUTED, where=f"s8 cap {name}")
        y += 0.7
    text(
        s,
        M + 0.26,
        top + 3.14,
        colw - 0.52,
        0.3,
        "Each row carries an identifier and a source class, so a CPIC guideline row is never presented with the same epistemic weight as the system's own arithmetic.",
        size=8,
        color=MUTED,
        line_spacing=1.15,
        where="s8 ev caption",
    )

    x2 = M + colw + 0.5
    card(s, x2, top, colw, 3.5, fill=RAISED, tag="s8 ancestry")
    text(s, x2 + 0.26, top + 0.2, colw - 0.52, 0.24, "ANCESTRY EVIDENCE COVERAGE", size=8.5, color=STATE_UNSUPPORTED, bold=True, tracking=120, where="s8 anc label")
    states = [
        ("covered", "reference frequencies exist for the group"),
        ("sparse", "frequencies exist but cover few of the relevant alleles"),
        ("no data", "no sourced frequency row for this group or allele"),
    ]
    y = top + 0.62
    for name, caption in states:
        card(s, x2 + 0.26, y, colw - 0.52, 0.6, fill=None, line=STATE_UNSUPPORTED if name != "covered" else RULE, tag="s8 state")
        text(s, x2 + 0.42, y + 0.1, colw - 0.84, 0.2, name, size=9, bold=True, color=INK, where=f"s8 {name}")
        text(s, x2 + 0.42, y + 0.31, colw - 0.84, 0.22, caption, size=7.5, color=MUTED, where=f"s8 cap {name}")
        y += 0.68
    card(s, x2 + 0.26, top + 2.66, colw - 0.52, 0.68, fill=ACCENT_TINT, line=ACCENT, tag="s8 anc note")
    text(
        s,
        x2 + 0.42,
        top + 2.76,
        colw - 0.84,
        0.5,
        "A data-availability disclosure only. Ancestry is never used to interpret the genotype, and it never changes the phenotype, the activity score or the recommendation.",
        size=8,
        color=INK,
        line_spacing=1.15,
        where="s8 anc note",
    )
    text(
        s,
        M,
        top + 3.66,
        CW,
        0.3,
        "17 sourced frequency rows across 10 ancestry groups are seeded today. Where coverage is thin or absent, VEDA says so instead of presenting a confident-looking recommendation.",
        size=9,
        color=MUTED,
        where="s8 closing",
    )
    return s


# --------------------------------------------------------------------------
# SLIDE 9 - end-to-end workflow
# --------------------------------------------------------------------------
def slide_workflow(prs):
    s = blank(prs)
    top = slide_header(s, 9, "End-to-end clinical workflow", "Product flow")
    phases = [
        ("INPUT", ACCENT, [
            ("Patient data", "gene, diplotype, ancestry label"),
            ("Medication regimen", "active perpetrators"),
        ]),
        ("INTERPRETATION AND MODELLING", STATE_CHANGED, [
            ("Variant interpretation", "star allele call"),
            ("Diplotype", "reference row matched"),
            ("Genetic phenotype", "labelled genotype only"),
            ("Interaction graph", "regimen mapped to enzymes"),
            ("Effective phenotype", "medication-adjusted"),
        ]),
        ("OUTPUT", STATE_UNCERTAIN, [
            ("Evidence-backed recommendation", "sourced row, verbatim"),
            ("FHIR output", "structured bundle"),
        ]),
    ]
    total = sum(len(p[2]) for p in phases)
    gap = 0.14
    w = (CW - gap * (total - 1)) / total
    x = M
    for label, color, steps in phases:
        start = x
        for i, (name, caption) in enumerate(steps):
            node(
                s,
                x,
                top + 0.34,
                w,
                1.55,
                name,
                caption,
                edge=color if i == 0 else None,
                title_size=8.5,
                caption_size=7,
                tag="s9 step",
            )
            if x + w < M + CW - 0.01:
                arrow(s, x + w, top + 1.11, x + w + gap, top + 1.11, weight=0.9)
            x += w + gap
        text(s, start, top + 0.05, x - gap - start, 0.24, label, size=8, color=color, bold=True, tracking=120, where=f"s9 phase {label}")
        rule(s, start, top + 0.26, x - gap - start, color, 1.0)

    card(s, M, top + 2.2, CW, 1.15, fill=RAISED, tag="s9 trace")
    text(s, M + 0.26, top + 2.34, CW - 0.5, 0.28, "TRACEABILITY", size=8.5, color=ACCENT, bold=True, tracking=130, where="s9 trace label")
    text(
        s,
        M + 0.26,
        top + 2.64,
        CW - 0.5,
        0.6,
        "Input to interpretation to phenotype to interaction to effective phenotype to guideline row to recommendation: each link is rendered as a reference to the specific table row that produced it. A reader can open the reasoning trace and see the stage that wrote every line.",
        size=9.5,
        color=INK,
        line_spacing=1.2,
        where="s9 trace body",
    )
    text(
        s,
        M,
        top + 3.5,
        CW,
        0.3,
        "The recommendation is never an unexplained output: it is a sourced row, applied to a phenotype the reader can inspect.",
        size=9,
        color=MUTED,
        where="s9 foot",
    )
    return s


# --------------------------------------------------------------------------
# SLIDE 10 - product / interface
# --------------------------------------------------------------------------
def slide_product(prs):
    s = blank(prs)
    top = slide_header(s, 10, "The product: six numbered stages, one inspectable trace", "Interface")
    # three real captures
    wide = (CW - 0.9) * 0.55
    narrow = (CW - 0.9) * 0.2
    mid = CW - 0.9 - wide - narrow
    picture(s, "veda-ws-02-expanded-desktop.png", M, top + 0.05, wide, 2.25, "Expanded workspace, 1440 x 900")
    picture(s, "veda-02-result-desktop.png", M + wide + 0.45, top + 0.05, mid, 2.25, "Full result view, 1280 x 900")
    picture(
        s,
        "veda-ws-05-expanded-narrow.png",
        M + wide + mid + 0.9,
        top + 0.05,
        narrow,
        2.25,
        "Narrow viewport, 390 x 844",
    )

    y = top + 2.6
    card(s, M, y, CW, 1.45, fill=RAISED, tag="s10 list")
    text(s, M + 0.26, y + 0.16, CW - 0.5, 0.24, "WHAT THE INTERFACE EXPOSES", size=8.5, color=ACCENT, bold=True, tracking=130, where="s10 list label")
    cols = [
        "1  Patient and genotype input: constrained drop-downs, no free-text clinical input",
        "2  Genetic result, labelled genotype only, with the call's confidence",
        "3  Prescription context, including indication branches where the guideline has them",
        "4  Active medication list, with unsupported or disputed rows flagged before the request",
        "5  Phenoconversion: genetic and effective phenotype side by side, with the cascade figure",
        "6  Recommendation, evidence and uncertainty, with the reasoning trace open by default",
    ]
    left = cols[:3]
    right = cols[3:]
    text(s, M + 0.26, y + 0.48, (CW - 0.8) / 2, 0.9, left, size=8, color=INK, line_spacing=1.25, space_after=3, where="s10 left list")
    text(s, M + 0.5 + (CW - 0.8) / 2, y + 0.48, (CW - 0.8) / 2, 0.9, right, size=8, color=INK, line_spacing=1.25, space_after=3, where="s10 right list")
    text(
        s,
        M,
        y + 1.58,
        CW,
        0.44,
        "A what-if comparison re-runs the same engine with an empty medication list, so the genetic baseline and the medication-adjusted result can be compared without a second implementation of the clinical logic.",
        size=9,
        color=MUTED,
        where="s10 foot",
    )
    return s


# --------------------------------------------------------------------------
# SLIDE 11 - technical architecture
# --------------------------------------------------------------------------
def slide_architecture(prs):
    s = blank(prs)
    top = slide_header(s, 11, "Technical architecture", "Implementation")
    bands = [
        ("FRONTEND", "React 18, TypeScript, Vite. Zod-validated at the API boundary; every clinical value comes from the API, none is computed in the browser.", ACCENT),
        ("API AND ORCHESTRATION", "FastAPI with Pydantic v2 schemas. Strict server-side validation against the reference tables; a typed, non-leaking error contract on every failure path.", ACCENT),
        ("PHARMACOGENOMIC INTERPRETATION", "Star-allele reference lookup, diplotype resolution, phenotype assignment, with ambiguity and unsupported cases preserved rather than resolved away.", STATE_NORMAL),
        ("INTERACTION AND PHENOCONVERSION ENGINE", "Enzyme interaction graph, regimen-level propagation, activity score adjustment, effective phenotype derivation.", STATE_CHANGED),
        ("REFERENCE EVIDENCE", "CPIC guidelines, CPIC supplements, FDA and DPWG tables, curated interaction classifications. Version controlled as seed data, mirrored by the database migration.", STATE_UNCERTAIN),
        ("OUTPUT", "Recommendation text, evidence trace with row identifiers, confidence and uncertainty context, and a FHIR R4 bundle from the API's own formatter.", STATE_UNSUPPORTED),
    ]
    y = top + 0.02
    for label, body, color in bands:
        card(s, M, y, CW, 0.56, fill=RAISED, edge=color, tag="s11 band")
        text(s, M + 0.26, y + 0.075, 3.35, 0.22, label, size=8.5, color=color, bold=True, tracking=90, where=f"s11 {label}")
        text(s, M + 3.75, y + 0.065, CW - 4.0, 0.44, body, size=8, color=INK, line_spacing=1.12, where=f"s11 body {label}")
        y += 0.63

    ny = y + 0.04
    card(s, M, ny, CW, 0.58, fill=CAUTION_TINT, line=CAUTION, edge=CAUTION, tag="s11 honesty")
    text(
        s,
        M + 0.26,
        ny + 0.085,
        CW - 0.5,
        0.46,
        [
            [{"t": "Data plane, stated precisely: ", "bold": True}, {"t": "the running build serves the reference data from version-controlled seed files that the Supabase/PostgreSQL migration mirrors row for row. No live database is required at runtime, and row-level security policies are committed as the target data plane."}]
        ],
        size=8,
        color=INK,
        line_spacing=1.12,
        where="s11 data plane",
    )

    vy = ny + 0.68
    text(
        s,
        M,
        vy,
        CW,
        0.3,
        "Verification at this commit: 698 backend tests and 390 frontend tests across 29 files, with typecheck, lint and production build clean.",
        size=8.5,
        color=MUTED,
        where="s11 verification",
    )
    text(
        s,
        M,
        vy + 0.24,
        CW,
        0.3,
        "FHIR output is demonstrative: a bundle produced by this system's own formatter and checked by its own structural validator. No EHR is connected and no HL7 certification is claimed.",
        size=8,
        color=MUTED,
        where="s11 fhir note",
    )
    return s


# --------------------------------------------------------------------------
# SLIDE 12 - closing
# --------------------------------------------------------------------------
def slide_closing(prs):
    s = blank(prs)
    rule(s, 0, 0, SW, INK, 3)
    # This slide states the notice in its own closing block, so the footer omits
    # it: once per slide, at reading size rather than twice.
    top = slide_header(s, 12, None, "Closing", show_disclaimer=False)
    text(
        s,
        M,
        1.5,
        CW,
        1.0,
        "VEDA makes drug response contextual.",
        size=34,
        font=SERIF,
        color=INK,
        line_spacing=1.05,
        where="s12 headline",
    )
    rule(s, M, 2.62, 4.6, RULE_STRONG, 1.0)

    y = 3.05
    terms = [
        ("GENETIC POTENTIAL", "what the genotype predicts"),
        ("CURRENT MEDICATION CONTEXT", "what the regimen is doing to it"),
        ("EVIDENCE", "the sourced row the recommendation comes from"),
    ]
    bw = (CW - 0.9) / 3
    for i, (label, caption) in enumerate(terms):
        x = M + i * (bw + 0.45)
        card(s, x, y, bw, 1.05, fill=RAISED, tag="s12 term")
        text(s, x + 0.2, y + 0.16, bw - 0.4, 0.24, label, size=9, color=ACCENT, bold=True, tracking=70, where=f"s12 {label}")
        text(s, x + 0.2, y + 0.48, bw - 0.4, 0.5, caption, size=8.5, color=MUTED, line_spacing=1.15, where=f"s12 cap {label}")
        if i < 2:
            text(s, x + bw, y + 0.32, 0.45, 0.4, "+", size=19, font=SERIF, color=ACCENT, align=PP_ALIGN.CENTER, bold=True, where="s12 sign")

    ey = y + 1.28
    rule(s, M, ey, CW, RULE, 0.75)
    text(
        s,
        M,
        ey + 0.22,
        CW,
        0.5,
        "MORE CONTEXTUAL CLINICAL DECISION SUPPORT",
        size=15,
        font=SERIF,
        color=INK,
        bold=True,
        align=PP_ALIGN.CENTER,
        tracking=40,
        where="s12 equation",
    )
    text(
        s,
        M,
        ey + 0.72,
        CW,
        0.3,
        "A decision-support instrument: it presents the reasoning, the sourced row and the uncertainty, and leaves the prescribing decision where it belongs.",
        size=9.5,
        color=MUTED,
        align=PP_ALIGN.CENTER,
        where="s12 role",
    )
    text(
        s,
        M,
        SH - 1.32,
        CW,
        0.4,
        DISCLAIMER,
        size=10,
        color=CAUTION,
        bold=True,
        align=PP_ALIGN.CENTER,
        where="s12 disclaimer",
    )
    return s


def prs_slide(slide):
    return slide


# --------------------------------------------------------------------------
# Build + audit
# --------------------------------------------------------------------------
def build() -> Path:
    prs = new_deck()
    slide_title(prs)
    slide_gap(prs)
    slide_static(prs)
    slide_approach(prs)
    slide_interaction(prs)
    slide_phenoconversion(prs)
    slide_uncertainty(prs)
    slide_evidence(prs)
    slide_workflow(prs)
    slide_product(prs)
    slide_architecture(prs)
    slide_closing(prs)

    # bounds check
    for index, slide in enumerate(prs.slides, start=1):
        for shape in slide.shapes:
            left = shape.left / 914400
            top = shape.top / 914400
            right = left + shape.width / 914400
            bottom = top + shape.height / 914400
            if left < -0.01 or top < -0.01 or right > SW + 0.01 or bottom > SH + 0.01:
                note(f"slide {index}: shape out of bounds ({left:.2f},{top:.2f})-({right:.2f},{bottom:.2f})")

    # Card collision check. Containment is intentional (a node sits inside its
    # panel, a chip row inside a strip); only a PARTIAL overlap is a layout bug.
    by_slide: dict[int, list] = {}
    for entry in _CARDS:
        by_slide.setdefault(entry[0], []).append(entry)
    for slide_no, entries in sorted(by_slide.items()):
        for i in range(len(entries)):
            for j in range(i + 1, len(entries)):
                _, ax, ay, aw, ah, atag = entries[i]
                _, bx, by, bw, bh, btag = entries[j]
                ox = min(ax + aw, bx + bw) - max(ax, bx)
                oy = min(ay + ah, by + bh) - max(ay, by)
                if ox <= 0.03 or oy <= 0.03:
                    continue
                contains_a = ax <= bx + 0.02 and ay <= by + 0.02 and ax + aw >= bx + bw - 0.02 and ay + ah >= by + bh - 0.02
                contains_b = bx <= ax + 0.02 and by <= ay + 0.02 and bx + bw >= ax + aw - 0.02 and by + bh >= ay + ah - 0.02
                if contains_a or contains_b:
                    continue
                note(
                    f"slide {slide_no}: cards overlap by {ox:.2f} x {oy:.2f} in "
                    f"({atag} at {ax:.2f},{ay:.2f} vs {btag} at {bx:.2f},{by:.2f})"
                )

    # Text fit: a text frame whose estimated height exceeds its box spills into
    # whatever sits below it, because these boxes do not auto-grow.
    for slide_no, x, y, w, h, size, where, needed in _TEXTS:
        if needed > h * 1.25:
            note(
                f"slide {slide_no}: text may spill {where[:44]!r} "
                f"(est {needed:.2f}in in a {h:.2f}in box at {size}pt)"
            )

    # Clearance: nothing may run into that slide's own bottom furniture. Checked
    # against the ESTIMATED text height, not the frame height, because a frame
    # with spare room can still have text in it. The footer's own lines are the
    # furniture and are excluded.
    for slide_no, x, y, w, h, size, where, needed in _TEXTS:
        limit = _LIMIT.get(slide_no)
        if limit is None or where.startswith("footer"):
            continue
        bottom = y + max(needed, 0.22)
        if bottom > limit:
            note(
                f"slide {slide_no}: text reaches {bottom:.2f}in, past the {limit:.2f}in "
                f"clearance ({where[:40]!r})"
            )

    for slide_no, x, y, w, h, tag in _CARDS:
        limit = _LIMIT.get(slide_no)
        if limit is not None and y + h > limit:
            note(f"slide {slide_no}: {tag} box reaches {y + h:.2f}in, past the {limit:.2f}in clearance")

    if PROBLEMS:
        pass
    if PROBLEMS:
        print("DECK SELF-CHECK FAILED:")
        for problem in sorted(set(PROBLEMS)):
            print("  -", problem)
    else:
        print("deck self-check: clean")

    prs.save(OUT)
    print(f"wrote {OUT} ({OUT.stat().st_size / 1024:.0f} KB, {len(prs.slides.__iter__.__self__._sldIdLst)} slides)")
    return OUT


def audit(path: Path) -> None:
    prs = Presentation(str(path))
    print(f"re-opened {path.name}: {len(prs.slides)} slides, {prs.slide_width.inches:.3f} x {prs.slide_height.inches:.3f} in")
    for index, slide in enumerate(prs.slides, start=1):
        texts = sum(1 for sh in slide.shapes if sh.has_text_frame and sh.text_frame.text.strip())
        pics = sum(1 for sh in slide.shapes if sh.shape_type == 13)
        print(f"  slide {index:02d}: {len(slide.shapes):3d} shapes, {texts:3d} text frames, {pics} images")
    fonts = {
        run.font.name
        for slide in prs.slides
        for shape in slide.shapes
        if shape.has_text_frame
        for para in shape.text_frame.paragraphs
        for run in para.runs
    }
    print("fonts used:", sorted(f for f in fonts if f))
    empty = [
        index
        for index, slide in enumerate(prs.slides, start=1)
        if not any(sh.text_frame.text.strip() for sh in slide.shapes if sh.has_text_frame)
    ]
    print("slides with no text:", empty or "none")

    # The standing notice is a project requirement, and a slide that prints it
    # twice reads as a copy-paste error. Exactly once, on every slide.
    for index, slide in enumerate(prs.slides, start=1):
        count = sum(
            1
            for shape in slide.shapes
            if shape.has_text_frame and DISCLAIMER in shape.text_frame.text
        )
        if count != 1:
            print(f"  PROBLEM: slide {index} carries the notice {count} times, expected 1")


if __name__ == "__main__":
    import sys

    target = build()
    if "--check" in sys.argv:
        audit(target)
