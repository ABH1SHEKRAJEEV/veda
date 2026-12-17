"""Audit the built deck's shape graph for design-consistency violations.

The builder's own self-check covers geometry (overlap, spill, clearance). This
covers the things that make a deck look assembled rather than designed: a stray
colour, a third typeface, a shape half-outside the margin, a shadow, a stretched
screenshot. Read-only: it opens the .pptx and reports.

Run:  python audit_deck.py
"""

from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

from io import BytesIO

from PIL import Image
from pptx import Presentation
from pptx.enum.dml import MSO_FILL

HERE = Path(__file__).resolve().parent
DECK = HERE / "VEDA_Pitch_Deck.pptx"
PREVIEW = HERE.parent / ".preview"

SW, SH, M = 13.333, 7.5, 0.85

#: The whole palette, from frontend/src/styles.css. Nothing else may appear.
PALETTE = {
    "F2EFE7",  # paper
    "FBFAF7",  # raised
    "1A1D21",  # ink
    "5A6068",  # muted
    "D9D3C7",  # rule
    "8A8375",  # rule strong
    "1F4E79",  # accent
    "E8EEF4",  # accent tint
    "8A5A00",  # caution / uncertain
    "F6EEDD",  # caution tint
    "46586C",  # state normal
    "1F6F43",  # state changed
    "6F4F86",  # state unsupported
    "A01B1B",  # state conflict
}
FONTS = {"Georgia", "Segoe UI", "+mn-lt", "+mn-ea", "+mj-lt", "+mj-ea"}
EMU = 914400


def inches(v) -> float:
    return v / EMU


#: Real font files, so fit is measured rather than estimated from character
#: counts. PowerPoint ships these on Windows; without them the measurement is
#: skipped rather than faked.
FONT_DIR = Path("C:/Windows/Fonts")
FONT_FILES = {
    ("Segoe UI", False, False): "segoeui.ttf",
    ("Segoe UI", True, False): "segoeuib.ttf",
    ("Segoe UI", False, True): "segoeuii.ttf",
    ("Segoe UI", True, True): "segoeuiz.ttf",
    ("Georgia", False, False): "georgia.ttf",
    ("Georgia", True, False): "georgiab.ttf",
    ("Georgia", False, True): "georgiai.ttf",
    ("Georgia", True, True): "georgiaz.ttf",
}
_CACHE: dict[tuple, object] = {}


def _font(name: str, bold: bool, italic: bool):
    from PIL import ImageFont

    key = (name, bold, italic)
    if key not in _CACHE:
        path = FONT_DIR / FONT_FILES.get(key, "segoeui.ttf")
        _CACHE[key] = ImageFont.truetype(str(path), 100)
    return _CACHE[key]


def measure_fit(prs) -> list[str]:
    """Wrap every paragraph with real glyph widths and report frames that spill.

    The builder estimates from character counts; this measures. A frame whose
    text needs more height than it has will visibly overlap whatever is below
    it, because these frames do not auto-grow.
    """
    if not FONT_DIR.exists():
        print("\nmeasured text fit: skipped, no font directory on this machine")
        return []

    problems: list[str] = []
    for index, slide in enumerate(prs.slides, 1):
        # Boxes that can be run into: the footer rule's line and every card. A
        # frame with 0.03in of slack below it is not a defect if nothing sits
        # there; the same frame over a card is.
        boxes: list[tuple[float, float, float, float, str]] = []
        for other in slide.shapes:
            if other.shape_type == 1 or other.shape_type == 5:  # autoshape
                ox, oy = inches(other.left), inches(other.top)
                boxes.append((ox, oy, ox + inches(other.width), oy + inches(other.height), "card"))
        boxes.append((0.0, SH - 0.62, SW, SH, "footer rule"))

        for shape in slide.shapes:
            if not shape.has_text_frame or not shape.text_frame.text.strip():
                continue
            frame_w = shape.width / 12700.0  # pt
            frame_h = shape.height / 12700.0
            sx, sy = inches(shape.left), inches(shape.top)
            frame_w_in = inches(shape.width)
            needed_h = 0.0
            widest_word = 0.0
            for para in shape.text_frame.paragraphs:
                if not para.runs:
                    continue
                # A paragraph's line height is set by its largest run.
                para_pt = max((r.font.size.pt if r.font.size else 18.0) for r in para.runs)
                remaining = frame_w
                lines = 0
                for run in para.runs:
                    size = run.font.size.pt if run.font.size else 18.0
                    font = _font(run.font.name or "Segoe UI", bool(run.font.bold), bool(run.font.italic))
                    for word in run.text.split(" "):
                        if not word:
                            continue
                        w_pt = font.getlength(word) * size / 100.0
                        widest_word = max(widest_word, w_pt)
                        if remaining < w_pt and remaining < frame_w:
                            lines += 1
                            remaining = frame_w
                        remaining -= w_pt + font.getlength(" ") * size / 100.0
                lines += 1
                spacing = para.line_spacing if isinstance(para.line_spacing, float) else 1.2
                needed_h += lines * para_pt * spacing * 1.2
                if para.space_after is not None:
                    needed_h += para.space_after.pt
                if para.space_before is not None:
                    needed_h += para.space_before.pt
            where = shape.text_frame.text.strip().replace("\n", " / ")[:44]
            bottom = sy + needed_h / 72.0

            # Vertical spill only counts if something is there to collide with.
            blockers = [
                (by, tag)
                for bx, by, bxr, byr, tag in boxes
                if bx < sx + frame_w_in - 0.02
                and bxr > sx + 0.02
                and by >= sy + 0.04
                and by < bottom - 0.02
            ]
            if blockers:
                by, tag = min(blockers)
                problems.append(
                    f"slide {index}: measured text runs to {bottom:.2f}in and meets the "
                    f"{tag} at {by:.2f}in ({where!r})"
                )
            elif bottom > SH - 0.15:
                problems.append(f"slide {index}: measured text runs to {bottom:.2f}in, off the slide ({where!r})")

            # Horizontal: an unbreakable word wider than the frame breaks the
            # margin or the card it sits in, whichever comes first.
            if widest_word > frame_w + 0.05:
                problems.append(
                    f"slide {index}: a single word measures {widest_word / 72:.2f}in in a "
                    f"{frame_w / 72:.2f}in frame ({where!r})"
                )
    return problems


def colour_of(colour_format) -> str | None:
    try:
        if colour_format.type is None:
            return None
        return str(colour_format.rgb)
    except Exception:
        return None


def solid_colour(fill) -> str | None:
    """Foreground colour of a fill, or None when the fill is not solid."""
    try:
        if fill.type == MSO_FILL.SOLID:
            return colour_of(fill.fore_color)
    except Exception:
        pass
    return None


def main() -> int:
    prs = Presentation(DECK)
    problems: list[str] = []
    notes: list[str] = []

    got = (prs.slide_width / EMU, prs.slide_height / EMU)
    print(f"deck: {DECK.name}  {SW} x {SH} in nominal, {got[0]:.3f} x {got[1]:.3f} actual")
    if abs(got[0] - SW) > 0.01 or abs(got[1] - SH) > 0.01:
        problems.append(f"slide size is {got[0]:.3f} x {got[1]:.3f}, expected {SW} x {SH}")

    seen_colours: Counter[str] = Counter()
    seen_fonts: Counter[str] = Counter()
    seen_sizes: Counter[float] = Counter()
    seen_weights: Counter[float] = Counter()
    seen_radii: Counter[float] = Counter()
    full_bleed = 0
    pictures = 0

    for index, slide in enumerate(prs.slides, 1):
        # Background must be the paper token. A default (inherited) background
        # is white, which is a different colour from PAPER and reads as a
        # mistake next to the panels.
        try:
            bg = colour_of(slide.background.fill.fore_color)
        except Exception:
            bg = None
        if bg != "F2EFE7":
            problems.append(f"slide {index}: background is {bg}, expected F2EFE7 (PAPER)")
        seen_colours[bg] += 1

        for shape in slide.shapes:
            left, top = inches(shape.left), inches(shape.top)
            right, bottom = left + inches(shape.width), top + inches(shape.height)

            # Bounds and margins: content sits inside the margin, or the element
            # is a deliberate full-bleed band. Nothing half-hangs off the edge.
            if right < -0.01 or bottom < -0.01 or left > SW + 0.01 or top > SH + 0.01:
                problems.append(f"slide {index}: shape entirely off-slide at {left:.2f},{top:.2f}")
            elif left < M - 0.01 or right > SW - M + 0.01:
                if left <= 0.01 and right >= SW - 0.01:
                    full_bleed += 1
                else:
                    problems.append(
                        f"slide {index}: {shape.shape_type} at x {left:.2f}-{right:.2f} breaks the {M}in margin"
                    )
            if bottom > SH + 0.01:
                problems.append(f"slide {index}: shape bottom {bottom:.2f} past the slide edge")

            # Shadows. A deck like this one uses rule weight and tint for
            # separation; a drop shadow is a different visual language.
            if shape.shape_type is not None and shape.shape_type != 13:  # 13 = picture
                shadow = getattr(shape, "shadow", None)
                if shadow is not None and getattr(shadow, "inherit", None) is not False:
                    has_effect = shape._element.findall(
                        ".//{http://schemas.openxmlformats.org/drawingml/2006/main}effectLst"
                    )
                    if not has_effect:
                        notes.append(f"slide {index}: shape may inherit a shadow ({shape.shape_type})")

            # Solid fills and lines must come from the palette.
            fill = getattr(shape, "fill", None)
            if fill is not None:
                colour = solid_colour(fill)
                if colour:
                    seen_colours[colour] += 1
                    if colour not in PALETTE:
                        problems.append(f"slide {index}: off-palette fill #{colour}")
            line = getattr(shape, "line", None)
            if line is not None:
                colour = solid_colour(line.fill)
                if colour:
                    seen_colours[colour] += 1
                    if colour not in PALETTE:
                        problems.append(f"slide {index}: off-palette line #{colour}")
                try:
                    if line.width:
                        seen_weights[round(line.width.pt, 2)] += 1
                except Exception:
                    pass

            # Corner radius: one value for cards everywhere, or the card family
            # stops looking like one family. A connector's `adjustments` is not a
            # corner radius, so only autoshapes are read.
            adjustments = getattr(shape, "adjustments", None)
            if adjustments is not None and shape.shape_type is not None:
                if "CONNECTOR" not in str(shape.shape_type):
                    try:
                        if len(adjustments):
                            seen_radii[round(adjustments[0], 3)] += 1
                    except Exception:
                        pass

            if shape.shape_type == 13:  # PICTURE
                pictures += 1
                # Read the embedded bytes, not the source path: python-pptx
                # reports an embedded picture's filename as a generic image.png,
                # so a path check would silently verify nothing.
                blob = BytesIO(shape.image.blob)
                with Image.open(blob) as im:
                    want = im.size[0] / im.size[1]
                got_ratio = shape.width / shape.height
                if abs(want - got_ratio) / want > 0.01:
                    problems.append(
                        f"slide {index}: screenshot stretched ({want:.3f} -> {got_ratio:.3f})"
                    )
                if not shape.image.ext.lower().lstrip(".") in {"png", "jpg", "jpeg"}:
                    problems.append(f"slide {index}: screenshot is {shape.image.ext} (not a raster preview)")

            if shape.has_text_frame:
                for para in shape.text_frame.paragraphs:
                    for run in para.runs:
                        if run.font.name:
                            seen_fonts[run.font.name] += 1
                            if run.font.name not in FONTS:
                                problems.append(f"slide {index}: off-system font {run.font.name!r}")
                        if run.font.size:
                            seen_sizes[round(run.font.size.pt, 1)] += 1
                        colour = colour_of(run.font.color)
                        if colour:
                            seen_colours[colour] += 1
                            if colour not in PALETTE:
                                problems.append(f"slide {index}: off-palette text #{colour}")
                        if run.text.strip() and not run.font.color.type:
                            problems.append(f"slide {index}: text {run.text[:28]!r} has no explicit colour")

    print(f"\ncolours used ({len([c for c in seen_colours if c])} distinct):")
    for colour, count in seen_colours.most_common():
        print(f"   {count:5}  #{colour}  {'ok' if colour in PALETTE or colour is None else 'OFF-PALETTE'}")
    print(f"\nfonts: {dict(seen_fonts)}")
    # The builder snaps every size to one scale. This proves it from the file
    # rather than trusting the builder's own account of itself.
    scale = {7.0, 7.5, 8.0, 8.5, 9.0, 9.5, 10.0, 11.0, 15.0, 19.0, 25.0, 34.0, 66.0}
    print(f"font sizes ({len(seen_sizes)} steps): {sorted(seen_sizes)}")
    for size in seen_sizes:
        if size not in scale:
            problems.append(f"font size {size}pt is off the type scale")
    print(f"line weights: {sorted(seen_weights)}")
    # Two radii by design: 0.06 for panels and cards, 0.25 for the pill-shaped
    # chips. Any third value means the component family has drifted.
    print(f"corner radii: {sorted(seen_radii)}  (expected [0.06, 0.25])")
    for radius in seen_radii:
        if radius not in (0.06, 0.25):
            problems.append(f"unexpected corner radius {radius}")
    print(f"full-bleed bands: {full_bleed}   screenshots placed: {pictures}")

    if notes:
        print("\nnotes (checked, no action):")
        for n in sorted(set(notes)):
            print(f"   - {n}")

    # Effects, read from the slide XML: the visual direction rules out gradients,
    # glow, shadows, blur and reflection. Absence is the requirement, so it is
    # checked rather than assumed.
    effects = {"gradFill": 0, "glow": 0, "outerShdw": 0, "blur": 0, "reflectionEff": 0}
    import zipfile

    with zipfile.ZipFile(DECK) as z:
        for name in z.namelist():
            if not name.startswith("ppt/slides/slide"):
                continue
            xml = z.read(name).decode("utf-8")
            for key in effects:
                effects[key] += xml.count(f"<a:{key}")
    print(f"effects in slide XML: {effects}  (all expected 0)")
    for key, count in effects.items():
        if count:
            problems.append(f"{count} {key} element(s) in the slide XML")

    overflows = measure_fit(prs)
    if overflows:
        print("\nmeasured text fit (real font metrics), overflowing frames:")
        for line in overflows:
            print(f"   - {line}")
        problems.extend(overflows)
    else:
        print("\nmeasured text fit: every frame holds its text")

    if problems:
        print("\nDESIGN AUDIT FAILED:")
        for p in sorted(set(problems)):
            print(f"   - {p}")
        return 1
    print("\ndesign audit: clean")
    return 0


if __name__ == "__main__":
    sys.exit(main())
