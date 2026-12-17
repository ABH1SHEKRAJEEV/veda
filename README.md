# VEDA — Variant & Enzyme Drug-response Analytics

Pharmacogenomic clinical decision support: it calls a star-allele diplotype from a
genotype, builds a live enzyme-interaction cascade from the patient's active
medications (phenoconversion), and returns a guideline-traceable dosing
recommendation together with the evidence that produced it.

> **Research prototype. Not clinically validated. Not for clinical use.**
> Every genotype and medication is synthetic test input. No real patient data is used.

![VEDA result view: genetic phenotype normal, effective phenotype poor after bupropion, with the enzyme-drug cascade](.preview/veda-02-result-desktop.png)

More screenshots are in [`.preview/`](.preview).

## What it does

1. **Diplotype caller** — genotype in, star-allele diplotype and genetic phenotype out.
   Phase ambiguity is returned as an explicit `is_ambiguous` candidate set, never guessed.
2. **Phenoconversion engine** — medications inhibit or induce enzymes, shifting the
   *effective* phenotype. `genetic_phenotype` and `effective_phenotype` are separate
   fields at every layer and are never merged.
3. **Recommendation composer** — joins the effective phenotype with the CPIC guideline
   row and returns the recommendation text verbatim with a `reasoning_path` naming the
   exact reference rows used.
4. **FHIR formatter** — emits a FHIR-shaped `MedicationRequest` / `Observation` bundle.
5. **Interface** — React UI showing the numbered clinical chain (input → genetic result
   → prescription context → medications → phenoconversion cascade → recommendation),
   with the evidence trace one click away. Light and dark follow the OS.

### Clinical coverage

| Gene | Drug | Guideline source |
|---|---|---|
| CYP2D6 | codeine | CPIC 2021 (NBK100662) |
| CYP2C19 | clopidogrel | CPIC 2022 (PMC9287492) |
| CYP2C9 / VKORC1 | warfarin | FDA label table + DPWG |

Reference data lives in [`supabase/seed-data/`](supabase/seed-data) as CSVs mirrored
1:1 by the seed migration. Every row carries its citation; `supabase/seed-data/SOURCES.md`
records the source checks. Disputed interactions (for example terbinafine) are stored
as `BLOCKED-CONFLICTING` and are never scored.

## Quickstart

Prerequisites: Python 3.11+ and Node 18+.

```bash
python -m pip install -r backend/requirements.txt
cd frontend && npm install && cd ..

python run.py            # builds the UI, serves UI + API on http://localhost:8000
python run.py --dev      # backend :8000 + Vite dev server on http://localhost:5173
python run.py --no-build # serve the existing frontend/dist
```

One origin, one command: the FastAPI app serves the built SPA at `/` and the API at
`/api/v1`, so no CORS configuration is needed. The interactive API docs are at `/docs`.

Environment variables are optional for local use. Copy `backend/.env.example` to
`backend/.env` and `frontend/.env.example` to `frontend/.env` only if you need to
override something. Real `.env` files are git-ignored and must never be committed.

## Verification

```bash
cd backend && python -m pytest -q          # 698 tests
cd .. && python verify_seed.py             # CSVs mirror the seed migration 1:1
cd frontend && npm run typecheck && npm test && npm run lint && npm run build
```

At the last run: backend `698 passed`, frontend `391 passed` (29 files), typecheck,
lint and build clean.

## Repository layout

```
backend/            FastAPI app (routers, schemas, services) and pytest suite
frontend/           React + Vite UI, typed API client, Vitest suite
supabase/
  migrations/       Version-controlled schema, RLS policies and seed migration
  seed-data/        Cited reference CSVs (star alleles, interactions, CPIC, ancestry)
deck/               Pitch deck built from code, with its own geometry checks
.preview/           Screenshots of the current interface
run.py              Unified launcher (builds the frontend, serves one origin)
verify_seed.py      Checks that the seed migration mirrors every CSV row and value
```

Root documents: [`AGENTS.md`](AGENTS.md) (standing rules), [`PRD.md`](PRD.md),
[`ARCHITECTURE.md`](ARCHITECTURE.md), [`API_SPEC.md`](API_SPEC.md),
[`DATABASE_SCHEMA.md`](DATABASE_SCHEMA.md), [`TECH_STACK.md`](TECH_STACK.md),
[`UI_SPEC.md`](UI_SPEC.md), [`DESIGN.md`](DESIGN.md), [`SECURITY.md`](SECURITY.md),
[`PRIVACY.md`](PRIVACY.md), [`ML_SPEC.md`](ML_SPEC.md),
[`ACCEPTANCE_CRITERIA.md`](ACCEPTANCE_CRITERIA.md).

## What is deliberately not here

- **No machine learning model.** Rule-based and knowledge-graph reasoning only; see
  [`ML_SPEC.md`](ML_SPEC.md).
- **No structural-variant-aware calling.** CYP2D6 copy-number duplications and similar
  variants are not called, and this is disclosed in the interface.
- **No live EHR integration.** The FHIR output is demonstrative.
- **No pharmacokinetic decay modelling.** Each query is a static snapshot.
- **No free-text clinical input.** Gene, diplotype, drug, indication and medications
  come from whitelists derived from the reference tables; the server validates them.
- **No Supabase credentials in the client.** All clinical reads go through the backend
  so server-side validation and RLS always apply.
