# ARCHITECTURE.md — VEDA

## High-Level Flow

```
[React Frontend]
   |  (genotype selection, medication chip add/remove)
   v
[FastAPI Backend]
   |
   |--> [Diplotype Caller]  --uses--> [Star Allele Reference Table]
   |         |
   |         v
   |   [Base Phenotype + Confidence Flag]
   |         |
   |--> [Phenoconversion Engine (NetworkX graph)]
   |         |  inputs: base phenotype, active medication list
   |         |  uses: [Enzyme-Interaction Reference Table]
   |         v
   |   [Effective Phenotype per Drug + Cascade Graph State]
   |         |
   |--> [Recommendation Composer]
   |         |  uses: [CPIC Guideline Table], [Ancestry Frequency Table]
   |         v    |   [Dosing Recommendation + Reasoning Trace + ancestry_coverage disclosure]
   |         |
   |         v
   |   [FHIR Formatter] --> Structured MedicationRequest/Observation JSON
   v
[Supabase Postgres] <-- reference data (CPIC, enzymes, alleles, ancestry frequencies)
                    <-- (optional) session/query audit log, RLS-protected
```

## Component Responsibilities

- **Diplotype Caller**: Deterministic rule-based lookup. Genotype in → star allele diplotype + base phenotype out. Never guesses on phase ambiguity — returns an explicit `ambiguous: true` flag with the possible diplotype set instead.
- **Phenoconversion Engine**: Graph propagation only. No free-text generation, no inference beyond the documented inhibition/induction strength values in the reference table.
- **Recommendation Composer**: Joins effective phenotype with the CPIC guideline table. Every recommendation carries a `reasoning_path` field listing which rules/table rows produced it.
- **FHIR Formatter**: Pure data transformation, no clinical logic.

## Data Flow Separation (Rule #4 in AGENTS.md)

The system must maintain two distinct, separately-exposed fields at every stage after the diplotype call:

- `genetic_phenotype` — derived purely from genotype, unaffected by medications.
- `effective_phenotype` — genetic phenotype adjusted for current active medications (phenoconversion applied).

These are never merged into a single field in storage or in API responses.

## Repository Structure (Recommended)

```
/veda
  /backend
    /app
      /routers        (diplotype.py, phenoconvert.py, recommend.py)
      /services        (diplotype_caller.py, phenoconversion_engine.py, recommendation_composer.py, fhir_formatter.py)
      /schemas          (Pydantic models)
      /db               (Supabase client, query helpers)
      main.py
    /tests
    requirements.txt
    .env.example
  /frontend
    /src
      /components       (PatientPanel, MedicationList, CascadeGraph, RecommendationCard, FhirToggle)
      /api               (typed API client)
      /tests
    package.json
    .env.example
  /supabase
    /migrations
  /docs
    AGENTS.md
    PRD.md
    TECH_STACK.md
    ARCHITECTURE.md
    UI_SPEC.md
    DATABASE_SCHEMA.md
    API_SPEC.md
    ML_SPEC.md
    SECURITY.md
    PRIVACY.md
    ACCEPTANCE_CRITERIA.md
  README.md
```
