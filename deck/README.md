# VEDA pitch deck

`VEDA_Pitch_Deck.pptx` — 12 slides, 16:9, built from code so it can be revised and
re-verified rather than hand-patched.

## Build and verify

```bash
cd deck
python build_deck.py            # writes VEDA_Pitch_Deck.pptx, runs the geometry self-check
python build_deck.py --check    # also prints per-slide shape/text/image counts, fonts, notice placement
python audit_deck.py            # design-consistency audit over the built file (exit 1 on a violation)
```

## What the checks actually verify

`build_deck.py` self-check, on the geometry it just laid out:

- nothing off-slide, no partial overlap between cards (containment is allowed)
- text frames sized for their content, by a per-paragraph estimate
- clearance: no element reaches that slide's own bottom furniture
- no banned marketing words, no em/en dashes in rendered strings

`audit_deck.py`, read back from the `.pptx` so it cannot be fooled by the builder's
own account of itself:

- palette: every fill, line and text colour is one of the 14 tokens copied from
  `frontend/src/styles.css`, and every slide background is the paper token
- type: two typefaces, and every size on the 13-step scale
- geometry: content inside the margin or deliberately full-bleed, no half-bleeds
- two corner radii only (panel, pill), and one line-weight set
- no gradient, glow, shadow, blur or reflection in the slide XML
- **text fit measured with real font metrics** (`C:/Windows/Fonts`), reporting only
  frames whose measured text actually reaches something below it
- the standing notice appears exactly once on every slide

Both checkers were negative-controlled: deliberately broken decks were shown to
make each fail, so a clean run means something.

## What is not verified

No renderer is installed here (no LibreOffice, no PowerPoint automation), so the
deck has **not** been looked at as rendered by PowerPoint. Layout is verified
geometrically and by font metrics, not visually. Two things a human should confirm
on first open: how the 7pt diagram captions and the three screenshots read at
projection distance.

## Content rules this deck holds to

Every number, gene, drug and endpoint on the slides traces to the repository:
12 interaction rows (7 strong / 2 moderate / 2 weak / 1 withheld), 9 CYP2D6 and 3
CYP2C19, 17 ancestry frequency rows across 10 groups, the CYP2D6/CYP2C19 single-gene
modules (codeine, clopidogrel), the warfarin table seeded but deliberately not
served, FHIR R4 (4.0.1) from the app's own formatter, and 698 backend / 390 frontend
tests re-run at build time. No clinical effect sizes, accuracy figures, outcome
claims or citations are invented.
