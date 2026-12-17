# Engineering rules

These rules are non-negotiable for anyone changing VEDA. They override convenience,
speed and demo polish at all times.

VEDA (Variant & Enzyme Drug-response Analytics) is a pharmacogenomic clinical
decision-support tool. It computes genotype-derived drug metabolism phenotypes,
adjusts them dynamically for active medication interactions (phenoconversion), and
outputs guideline-traceable dosing recommendations. See
[`PRD.md`](PRD.md), [`ARCHITECTURE.md`](ARCHITECTURE.md),
[`DATABASE_SCHEMA.md`](DATABASE_SCHEMA.md) and [`API_SPEC.md`](API_SPEC.md) for full
context.

## Rules

1. **Do not invent medical or pharmacogenomic rules.** Every dosing guideline,
 allele-phenotype mapping, and interaction strength must trace to a cited source
 (CPIC, ClinPGx, or equivalent). No plausible-sounding but unsourced rule may be
 added, ever, even to fill a gap in a demo scenario.
2. **Do not silently guess when genotype interpretation is ambiguous.** If a diplotype
 cannot be resolved with confidence, return an explicit ambiguity flag and the
 candidate set, never a single confident-looking answer.
3. **Every clinically relevant output must have an explainable reasoning path.** No
 output may be returned without a traceable `reasoning_path` field referencing the
 specific rule or table row(s) that produced it.
4. **Separate genetic phenotype from medication-adjusted effective phenotype.** These
 are distinct, separately labelled fields at every layer: storage, API and UI. Never
 merge them.
5. **Never hardcode secrets, API keys, database credentials, or service-role keys.**
 All secrets load from environment variables only; see `.env.example` for the
 required variable names (no real values). Nothing resembling a real key may ever be
 committed.
6. **Never bypass Supabase Row Level Security.** All data access respects RLS policies
 as defined in [`DATABASE_SCHEMA.md`](DATABASE_SCHEMA.md). The service-role key is
 never exposed client-side and is never used to route around RLS for convenience.
7. **Treat all patient and genomic data as sensitive**, regardless of whether the
 current data is synthetic or real.
8. **Validate all external inputs.** Every input (genotype, drug name, ancestry
 selection) is validated server-side against a strict schema or whitelist, per
 [`API_SPEC.md`](API_SPEC.md). Frontend validation is a UX convenience only, never
 the source of truth.
9. **A feature is complete only when it is covered by passing tests** and its
 documented contract is satisfied.
10. **Prefer migrations and version-controlled configuration over manual dashboard
 changes.** All schema changes go through committed migration files in
 `/supabase/migrations`.
11. **Preserve existing working functionality when modifying the codebase.** Do not
 silently regress previously passing behaviour. Re-run relevant tests before and
 after changes.
12. **Before implementing a major architectural change, inspect the existing
 repository.** Do not assume file structure or existing implementations; check
 first.
13. **Run relevant tests after every significant implementation phase.** Do not batch
 multiple untested changes together.
14. **Do not claim a feature works unless it has actually been tested.** A statement
 that something works must be backed by an observed, successful test run, not an
 inference from reading the code.
15. **When uncertain about a medical interpretation, surface the uncertainty rather
 than fabricating an answer.** This applies to code, comments, generated
 documentation and demo narration alike.
