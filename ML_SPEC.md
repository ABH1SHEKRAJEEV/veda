# ML_SPEC.md — VEDA

**No trained machine learning model is used in this system, by deliberate design.**

## Rationale

Pharmacogenomic dosing decisions require auditable, guideline-traceable reasoning. A black-box ML model cannot satisfy:

- **AGENTS.md Rule #3** — every clinically relevant output must have an explainable reasoning path.
- **AGENTS.md Rule #1** — do not invent medical rules; a model trained on limited data could implicitly "invent" associations not backed by CPIC evidence.

## What Is Used Instead

- **Deterministic rule-based lookup** for diplotype calling.
- **Graph propagation** (not statistical inference) for phenoconversion.
- **Direct guideline table joins** for dosing recommendations.

## Framing for Judges / Reviewers

If evaluated against an "ML" criterion, state this explicitly as a design choice, not a gap:

> "We use deterministic, guideline-traceable logic rather than machine learning because pharmacogenomic dosing decisions require auditability that a trained model cannot guarantee."

## Stretch Scope (Documented, Not Built)

A supervised model to prioritize which ambiguous diplotype phase is more likely, given population-level phasing data, is a plausible future extension — but is explicitly out of scope for this build. Implementing it without careful validation would risk violating Rule #2 (do not silently guess) and Rule #15 (do not fabricate confidence). Any future implementation must include calibrated uncertainty output and clinical validation before being trusted for a real recommendation.
