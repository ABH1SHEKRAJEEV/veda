# ACCEPTANCE_CRITERIA.md — VEDA

A feature is **not** considered complete unless every applicable item below is satisfied and actually tested (AGENTS.md Rule #14).

## Diplotype Caller
- [ ] Given a supported gene + valid genotype, returns correct diplotype and genetic phenotype matching the pre-validated reference table (verified against at least 3 known test cases).
- [ ] Given an ambiguous/unphaseable genotype, returns `is_ambiguous: true` with the full alternative set — never a single silently-guessed answer.
- [ ] Given an unsupported gene, returns an explicit `unsupported` response, not a fabricated result.

## Phenoconversion Engine
- [ ] Given a base phenotype + medication list with no interacting drugs, `effective_phenotype` equals `genetic_phenotype` exactly.
- [ ] Given a medication list with a known strong inhibitor, `effective_phenotype` correctly shifts per the reference table, and the specific contributing edge is listed in `reasoning_path`.
- [ ] Adding/removing a medication triggers a full, correct recompute — verified by at least 2 add/remove sequences with known expected outcomes.

## Recommendation Composer
- [ ] Every returned recommendation includes a non-empty `reasoning_path` referencing specific reference-table rows.
- [ ] `genetic_phenotype` and `effective_phenotype` are always present as separate fields, never merged.
- [ ] When `self_reported_ancestry` is supplied, `/recommend` includes the additive `ancestry_coverage` object (`self_reported_ancestry`, `status`, `detail`) with `status` correctly `covered` / `sparse` / `no_data` per DATA_MODEL_ADDENDUM.md §6.4 and the sanctioned API_SPEC wording in `detail`.

## Security
- [ ] No secrets present in repository history (verified by manual grep + `.gitignore` check).
- [ ] All reference-table reads and query-log access verified to respect RLS policies under a non-privileged test user.
- [ ] All API endpoints reject malformed/out-of-whitelist input with a generic error, no stack trace leakage.

## UI
- [ ] Genotype and medication selection are dropdown/chip-based only — no free text accepted for clinical fields.
- [ ] Cascade graph visibly updates within acceptable latency on every add/remove action.
- [ ] Confidence badges and the `ancestry_coverage` disclosure render with both color and text label.

## General
- [ ] All pre-validated demo scenarios produce identical, correct output across at least 3 repeated runs.
- [ ] Relevant automated tests pass after each significant implementation phase.
- [ ] No feature is presented as "working" in the pitch or README without having been actually run and observed to produce correct output.
