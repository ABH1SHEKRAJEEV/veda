# DESIGN.md — VEDA

Design direction for the VEDA interface. The identity, mood, palette constraint and
typography requirement below are **the product owner's words**; the tokens and rules
under "Execution" are how this project applies them. The direction is not the agent's
invention and nothing here should be changed without the owner.

## Identity (owner's brief, verbatim)

> A clinical laboratory instrument operated by a pahrmocogenomics specialist as well
> as normal day to day humans, presented with clarity of a high end scientific
> publication. The user should feel : I can inspect exactly why VEDA reached this
> conculsion. Avoid pure white, go for an off white them if possible. Typography
> should be readable.

Two audiences, in the owner's order:

1. A **pharmacogenomics specialist**, who reads activity scores, allele diplotypes,
   interaction strengths and evidence row ids, and wants them dense and exact.
2. **Day-to-day humans**, who must be able to follow the same screen without a
   genetics background, which means every expert value keeps a plain-language label
   beside it.

The product promise the visual language must serve: **"I can inspect exactly why VEDA
reached this conclusion."** The trace is the product. Decoration never competes with it.

## Personality

Calm, exact, inspectable. The interface behaves like a laboratory instrument that
shows its work: quiet surfaces, hairline rules, tabular figures, and one reserved
accent that marks where the reader currently is. No gradients, no glow, no glass, no
decorative motion.

## Dials

Dial: **ENERGY 1 / RHYTHM 2 / MOTION 1**

- **ENERGY 1** (calm). Owner's brief asks for the clarity of a scientific publication
  and a laboratory instrument. Both are low-volume, high-signal forms: hierarchy comes
  from type scale, hairlines and whitespace, not from colour or size contrast games.
- **RHYTHM 2** (consistent with a few breaks). Three treatments, used deliberately:
  the masthead is a banded publication header, working panels are flat sheets with
  hairline rules, and the recommendation is the single raised surface. Everything else
  stays on the same grid, so the page reads as one document rather than a card gallery.
- **MOTION 1** (hover and focus states only). A clinical result must not animate: a
  value that moves is a value the reader might misattribute to a new computation. Only
  focus rings, hover and disabled states change, and they change instantly.

## Palette

Off-white ground, dark ink, hairline rules, and exactly one accent. Neutral tones are
not counted against the palette limit (R-29); the accent is one colour.

| Token | Light | Dark | Reason (one line, R-31) |
|---|---|---|---|
| `--paper` | `#f2efe7` | `#14161a` | Owner asked for off-white, not pure white: a warm paper ground removes the glare of `#ffffff` under ward lighting and reads like a journal page. |
| `--paper-raised` | `#fbfaf7` | `#1b1f24` | The one raised surface (the recommendation) needs to sit above the page, so it is a lighter sheet than the ground. |
| `--ink` | `#1a1d21` | `#e8e5df` | Near-black rather than `#000`: maximum legibility without the harsh edge of pure black on paper. |
| `--ink-muted` | `#5a6068` | `#a8adb5` | Secondary text (units, hints, provenance) must still clear WCAG AA 4.5:1, so it is a deliberate mid-tone, never light grey on grey (R-25). |
| `--rule` | `#d9d3c7` | `#2e343b` | Hairlines are the publication's structural device; they separate without adding boxes. |
| `--accent` | `#1f4e79` | `#93bde3` | A deep ink blue, the traditional scientific-journal accent. Chosen specifically because it sits outside the five state colours below, so the accent can never be mistaken for a clinical state. Used at one moment: the active step marker and links. |
| `--accent-tint` | `#e8eef4` | `#1d2b38` | Tint behind the current step only; the accent is otherwise absent (one deliberate accent). |

**State colours are not palette choices.** They are the interface's clinical semantics
and are carried over unchanged in meaning from the seed data and the API contract:
normal, changed, uncertain, unsupported, conflicting, unknown. Each is paired with a
distinct stroke pattern **and** a text label, so colour is always a redundant channel
(project rule, carried from `UI_SPEC.md`).

## Typography

Requirement: readable (owner). Two families, each with a job, both from the system so
nothing is fetched over the network (PRIVACY.md forbids third-party requests, and a
self-hosted webfont adds a load-time dependency a clinical tool does not need).

- **Serif** (`Iowan Old Style`, `Palatino`, `Georgia` stack) for the document voice:
  the wordmark, panel and step titles, and long prose blocks (the prototype notice, the
  scope disclosure, error explanations). This is what gives the "high-end scientific
  publication" register the owner asked for.
- **Sans** (`system-ui`, `Segoe UI`, `Roboto`) for the instrument layer: labels,
  controls, tables, badges, provenance. Dense UI text is more legible in sans at small
  sizes, and it reads as interface rather than as prose.
- **Tabular numerals** on every clinical number (activity scores, row ids, allele
  counts) so figures align in columns the way an instrument's readout does.
- **Monospace** only where the content is literally machine text: the FHIR payload and
  the raw reasoning trace.

Body text is 1rem with 1.6 line-height; nothing clinical is set below 0.8rem.

## Carried-over project constraints (not visual preferences)

- Colour is never the only signal: state is always colour + stroke pattern + text.
- Visible focus indicator on every interactive control (`:focus-visible`, 3px, accent).
- Nothing overflows its container; tables scroll, long traces wrap, layout collapses to
  one column on narrow viewports.
- The cascade figure is a **printed plate**: it keeps a light surface in both themes so
  the figure stays legible and reproducible. Text on the plate is ink on paper in both
  modes, which is why the whole SVG palette stays light even in dark mode.
- Light and dark follow the operating system (`prefers-color-scheme`), both verified for
  contrast. There is no theme toggle: the instrument does not raise its voice, and the OS
  already owns that decision for the reader.
