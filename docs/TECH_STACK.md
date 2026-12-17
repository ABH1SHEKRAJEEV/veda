# TECH_STACK.md — VEDA

These are approved technology choices. Do not substitute or add major dependencies without documenting the reason in this file.

| Layer | Choice | Rationale |
|---|---|---|
| Backend framework | Python + FastAPI | Fast to build, native JSON APIs, good fit for rule-engine + graph logic |
| Phenoconversion engine | NetworkX (directed graph) | Enzymes as nodes, drug inhibition/induction as edges; avoids reinventing graph traversal |
| Database | PostgreSQL via Supabase | Managed Postgres + built-in Row Level Security (RLS) + auth primitives |
| Frontend | React (Vite) — plain web React, not React Native | Fast prototyping, suited to the live "what-if" simulator; this is a web app, not a mobile app |
| Visualization | Recharts / D3.js | Render the live-updating enzyme-interaction cascade graph |
| Auth | Supabase Auth | Avoid hand-rolling session/auth logic |
| Deployment | Vercel/Netlify (frontend) + Render/Railway (backend) | Avoid localhost dependency during judging |
| Input validation | Pydantic (backend) + Zod or equivalent (frontend) | Strict schema validation on both sides; server-side is authoritative |
| Testing | Pytest (backend), Vitest/React Testing Library (frontend) | Unit tests against pre-validated demo scenarios |
| Version control / migrations | Git + Supabase CLI migrations | Version-controlled schema changes, no manual dashboard edits |

## Explicitly Not Used

- **Machine learning / trained models** — see `ML_SPEC.md` for rationale.
- **React Native / any mobile framework** — VEDA is a web application only.
- **Drag-and-drop UI libraries** — see `UI_SPEC.md`; interaction model is dropdown + chip-based by design, not drag-and-drop.
