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

## Data Flow Separation (Rule 4: separate genetic and effective phenotype)

The system must maintain two distinct, separately-exposed fields at every stage after the diplotype call:

- `genetic_phenotype` — derived purely from genotype, unaffected by medications.
- `effective_phenotype` — genetic phenotype adjusted for current active medications (phenoconversion applied).

These are never merged into a single field in storage or in API responses.

## Serving Topology (frontend + backend)

`TECH\_STACK.md` deploys the two halves separately (Vercel/Netlify for the frontend,
Render/Railway for the backend). The same code also runs as **one origin** locally,
which is how the app is developed and demonstrated:

```
Unified (local / demo)                    Dev (editing the UI)
  http://localhost:8000                     http://localhost:5173
  ├── /            -> built SPA             ├── /            -> Vite dev server
  └── /api/v1      -> FastAPI               └── /api  --proxy-->  http://localhost:8000
```

* **Unified** — `python run.py` builds the frontend and lets FastAPI serve it at `/`
  (`backend/app/main.py`, `UnifiedFrontendMount`). One process, one URL. The mount
  never matches an `/api` path, so the API contract (documented endpoints, 404/405
  semantics) is identical with or without a build on disk.
* **Dev** — `python run.py --dev` runs the Vite dev server, which proxies `/api` to
  the backend (`frontend/vite.config.ts`).

Both modes are **same-origin from the browser's point of view**, which is deliberate:
CORS is disabled unless `ALLOWED_ORIGIN` names a real frontend origin
(`SECURITY.md`), so a cross-origin call would simply be blocked. The frontend's API
base therefore defaults to the relative path `/api/v1` (`frontend/src/config/env.ts`);
set `VITE_API_BASE_URL` (plus the backend's `ALLOWED_ORIGIN`) only for the split
deployment, where the API genuinely is on another origin.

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
    ENGINEERING_RULES.md
    PRD.md
    TECH_STACK.md
    ARCHITECTURE.md
    UI_SPEC.md
    DATABASE_SCHEMA.md
    API_SPEC.md
    ML_SPEC.md
    SECURITY.md
    PRIVACY.md
  README.md
```
