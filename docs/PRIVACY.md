# PRIVACY.md — VEDA

- **All patient/genomic data is treated as sensitive**, even though the hackathon build uses only synthetic data — this is a stated design principle, not just current-build behavior.
- **No real patient data is used at any point** in development, testing, or demo — synthetic genotype/medication scenarios only, explicitly documented in the UI's Scope Disclosure panel.
- **Minimal retention**: the `query_log` table stores only what's needed to reproduce a session's result (genotype input, medication list, output) — no names, no direct identifiers, scoped to an authenticated `user_id` under RLS.
- **Self-reported ancestry** is used exclusively to compute the evidence-coverage disclosure (`ancestry_coverage` — data availability of cited reference frequencies only); it is never used to alter, upgrade, or downgrade the underlying clinical dosing logic itself. This separation is explicit in `ARCHITECTURE.md` and in the UI copy itself.
- **No third-party analytics or tracking scripts** are embedded in the frontend, given the sensitivity of the domain, even in demo form.
