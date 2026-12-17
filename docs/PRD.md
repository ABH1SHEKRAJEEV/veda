# PRD — VEDA (Variant & Enzyme Drug-response Analytics)

## Problem Statement

Adverse drug reactions are a leading cause of hospitalization worldwide, and a major driver is genotype-blind prescribing. Existing pharmacogenomic tools are static lookups: enter a genotype, get a fixed dosing recommendation. This fails for three reasons:

1. **Phenoconversion** — a patient's genetically predicted metabolizer status can be temporarily overridden by drugs they are already taking. Static tools ignore this entirely.
2. **Polypharmacy cascades** — most patients needing this are on multiple medications simultaneously, creating interaction effects across several enzymes at once, not isolated gene-drug pairs.
3. **Ancestry data gaps** — pharmacogenomic reference data is skewed toward European-ancestry cohorts. Confident-sounding recommendations can be unreliable for underrepresented populations without ever flagging that uncertainty.

## Solution Summary

VEDA models pharmacogenomic risk as a dynamic, interacting system rather than a static table lookup:

- Calls star-allele diplotypes from genotype input, explicitly flagging ambiguous calls.
- Builds a live enzyme-interaction graph from the patient's active medication list, propagating inhibition/induction effects to compute **effective** (not just genetic) metabolizer status.
- Recomputes in real time as medications are added or removed.
- Flags confidence level on every output, including ancestry-based data sparsity warnings.
- Emits structured, FHIR-shaped output for real-world EHR compatibility.

## Target Users

Prescribing clinicians, hospital pharmacists, and clinical pharmacogenomics/genetic counseling teams managing polypharmacy patients.

## Beneficiaries

Patients on multiple medications — especially elderly patients and those with chronic multi-morbidity — who face the highest risk of drug-interaction-driven adverse events.

## Goals (Hackathon Scope)

- Support 3–4 well-documented CPIC gene-drug pairs (e.g., CYP2D6+codeine, CYP2C19+clopidogrel, CYP2C9/VKORC1+warfarin).
- Correctly demonstrate phenoconversion across a live-editable medication list.
- Demonstrate confidence flagging and ancestry-sparsity warnings on at least one scenario.
- Emit at least one FHIR-shaped output resource.

## Explicit Non-Goals (Out of Scope for Hackathon Build)

- No real patient data — synthetic/sample data only.
- No structural-variant-aware diplotype calling (e.g., CYP2D6 gene duplication) — flagged as a known simplification, not implemented.
- No machine learning model — this is a rule-based / knowledge-graph reasoning system by design (see `ML_SPEC.md`).
- No production-grade EHR integration — FHIR output is demonstrative, not a live integration.
- No time-dynamic (pharmacokinetic decay/induction ramp) modeling — static per-query snapshot only.

## Success Metrics (Demo-Level)

- All pre-validated demo scenarios return correct, reproducible outputs on every run.
- Live add/remove of a medication visibly updates the cascade graph and recommendation within demo-acceptable latency (<1s for local demo).
- Zero unhandled crashes on out-of-scope input (system degrades gracefully to an explicit "unsupported / insufficient data" state).
