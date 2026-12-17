# AGENTS.md — VEDA Project Standing Rules

This file defines non-negotiable operating rules for any agent (human or AI) working in this repository. Read this in full before making any change. These rules override convenience, speed, or demo polish at all times.

## Project Context

VEDA (Variant \& Enzyme Drug-response Analytics) is a pharmacogenomic clinical decision-support tool. It computes genotype-derived drug metabolism phenotypes, adjusts them dynamically for active medication interactions (phenoconversion), and outputs guideline-traceable dosing recommendations. See `PRD.md`, `ARCHITECTURE.md`, `DATABASE\_SCHEMA.md`, and `API\_SPEC.md` in this same directory for full context before implementing anything.

## Non-Negotiable Rules

1. **Do not invent medical or pharmacogenomic rules.** Every dosing guideline, allele-phenotype mapping, and interaction strength must trace to a cited source (CPIC, ClinPGx, or equivalent). No plausible-sounding but unsourced rule may be added, ever, even to fill a gap in a demo scenario.
2. **Do not silently guess when genotype interpretation is ambiguous.** If a diplotype cannot be resolved with confidence, return an explicit ambiguity flag and the candidate set — never a single confident-looking answer.
3. **Every clinically relevant output must have an explainable reasoning path.** No output may be returned without a traceable `reasoning\_path` field referencing the specific rule/table row(s) that produced it.
4. **Separate genetic phenotype from medication-adjusted effective phenotype.** These are distinct, separately-labeled fields at every layer — storage, API, and UI. Never merge them.
5. **Never hardcode secrets, API keys, database credentials, or service-role keys.** All secrets load from environment variables only; see `.env.example` for the required variable names (no real values). Nothing resembling a real key may ever be committed.
6. **Never bypass Supabase Row Level Security.** All data access respects RLS policies as defined in `DATABASE\_SCHEMA.md`. The service-role key is never exposed client-side and is never used to route around RLS for convenience.
7. **Treat all patient/genomic data as sensitive**, regardless of whether the current data is synthetic or real.
8. **Validate all external inputs.** Every input (genotype, drug name, ancestry selection) is validated server-side against a strict schema/whitelist, per `API\_SPEC.md`. Frontend validation is a UX convenience only, never the source of truth.
9. **Do not mark a feature complete without satisfying `ACCEPTANCE\_CRITERIA.md`.** Check every applicable item for that feature before reporting it as done.
10. **Prefer migrations and version-controlled configuration over manual dashboard changes.** All schema changes go through committed migration files in `/supabase/migrations`.
11. **Preserve existing working functionality when modifying the codebase.** Do not silently regress previously-passing behavior. Re-run relevant tests before and after changes.
12. **Before implementing a major architectural change, inspect the existing repository.** Do not assume file structure or existing implementations — check first.
13. **Run relevant tests after every significant implementation phase.** Do not batch multiple untested changes together.
14. **Do not claim a feature works unless it has actually been tested.** A statement that something "works" must be backed by an observed, successful test run, not an inference from reading the code.
15. **When uncertain about a medical interpretation, surface the uncertainty rather than fabricating an answer.** This applies to code, comments, generated documentation, and demo narration alike.

## File Map for Additional Context

* `PRD.md` — problem statement, goals, scope, non-goals
* `TECH\_STACK.md` — approved technology choices, do not substitute without reason
* `ARCHITECTURE.md` — system component diagram and data flow
* `UI\_SPEC.md` — screen-by-screen interaction spec
* `DATABASE\_SCHEMA.md` — full SQL schema and RLS policies
* `API\_SPEC.md` — endpoint contracts and error handling rules
* `ML\_SPEC.md` — explicit statement of why no ML model is used
* `SECURITY.md` — security requirements
* `PRIVACY.md` — privacy requirements
* `ACCEPTANCE\_CRITERIA.md` — per-feature completion checklist
* `DESIGN.md` — visual direction for the interface (owner's brief; read before UI work)
* `.env.example` — required environment variable names (no real values)

<!-- antislop:start -->
## antislop

For UI, copy, people, mobile layout, or code comments work, read the core skill and then the
skill for the task. Installed at the paths below (the paths were adjusted from the upstream
pointer block to this repository's install location):

- Core (always, before UI work): `.agents/skills/antislop/SKILL.md`
- UI / visual: `.agents/skills/antislop-ui/SKILL.md`
- People (contrast, keyboard, focus): `.agents/skills/antislop-human/SKILL.md`

Contrast checks use `.agents/skills/antislop-human/contrast-check.py`.

Visual direction lives in `DESIGN.md`; antislop is the filter applied on top of it, not a
substitute for direction.
<!-- antislop:end -->

