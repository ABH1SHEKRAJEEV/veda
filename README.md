# VEDA — Variant \& Enzyme Drug-response Analytics

Precision medicine / pharmacogenomic clinical decision-support tool. See `/docs` for full specification.

## Docs Index

* `AGENTS.md` — standing rules for any agent (human or AI) working in this repo. **Read first.**
* `PRD.md` — problem, solution, scope, goals
* `TECH\_STACK.md` — approved technologies
* `ARCHITECTURE.md` — system design and repo structure
* `UI\_SPEC.md` — screen-by-screen UI behavior
* `DATABASE\_SCHEMA.md` — full SQL schema + RLS policies
* `API\_SPEC.md` — endpoint contracts
* `ML\_SPEC.md` — why no ML model is used
* `SECURITY.md` — security requirements and verification checklist
* `PRIVACY.md` — privacy requirements
* `ACCEPTANCE\_CRITERIA.md` — per-feature completion checklist, must be satisfied before any feature is marked done

## Getting Started with Google Antigravity

1. Copy `AGENTS.md` to the **project root** (not just `/docs`) — Antigravity reads this file automatically before any agent begins work.
2. Copy `backend.env.example` → `backend/.env.example` and `frontend.env.example` → `frontend/.env.example`, then create real local `.env` files from them (never commit the real ones).
3. Open the project in Antigravity and select **Agent-assisted development** with Planning enabled, so the agent proposes a plan before acting — important given the number of non-negotiable rules in `AGENTS.md`.
4. Suggested first prompt to give the agent:

> "Read AGENTS.md and every file in /docs. Scaffold the repository structure exactly as described in ARCHITECTURE.md, including empty backend and frontend folders, before writing any implementation code. Do not implement any clinical logic until the scaffold is reviewed."

5. Suggested second prompt, once scaffold is approved:

> "Implement the diplotype caller service described in ARCHITECTURE.md and API\_SPEC.md, using only the reference data structure in DATABASE\_SCHEMA.md. Do not add any gene-drug pairs, phenotypes, or dosing rules beyond what's explicitly defined in the reference tables. Write pytest tests covering the ACCEPTANCE\_CRITERIA.md items for the Diplotype Caller section before marking this task complete."

6. Continue phase by phase (phenoconversion engine → recommendation composer → API layer → frontend), always pointing the agent back to the relevant `ACCEPTANCE\_CRITERIA.md` section before it's allowed to call a phase done.

## What This Documentation Does NOT Include (You Still Need To Provide)

* **The actual CPIC gene-drug guideline data, star-allele definitions, and enzyme-interaction strengths** for your chosen 3–4 gene-drug pairs. The schema and API expect this data, but it must be sourced and entered by your team from CPIC/ClinPGx directly — no agent should fabricate these values (AGENTS.md Rule #1). Prepare this as a seed SQL file or CSV before your build session.
* **Your 2–3 validated demo scenarios** (specific genotype + medication list combinations with hand-verified expected outputs) — decide these in advance and hand them to the agent as test fixtures.
* **Actual Supabase project credentials** — create the project and get real keys; only placeholders are provided here.

