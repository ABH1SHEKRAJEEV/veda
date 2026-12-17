# SECURITY.md — VEDA

- **No hardcoded secrets.** All API keys, Supabase service-role keys, and database credentials are loaded from environment variables, never committed to the repository. `.env` is git-ignored; `.env.example` documents required variables with placeholder values only.
- **Supabase Row Level Security is never bypassed.** All reference table reads go through RLS-scoped policies (public read-only). All query-log writes/reads are scoped to `auth.uid()`. The service-role key is never exposed to the frontend and is used only in trusted backend contexts, if at all.
- **Server-side input validation on every endpoint** using Pydantic schemas — strict type, length, and allowed-value validation (e.g., gene names and drug names validated against an enum/whitelist derived from the reference tables, not accepted as arbitrary strings). Frontend validation is a UX convenience only; it is never the source of truth.
- **Rate limiting** on all public API endpoints to prevent abuse (even a simple in-memory or Redis-backed limiter is acceptable for hackathon scope; documented as a production TODO if not fully implemented).
- **Safe error handling**: no stack traces, internal file paths, database error messages, or credentials ever surface in API responses. Detailed errors are logged server-side only.
- **Secure database queries**: all queries use parameterized queries / the Supabase client library — no raw string concatenation of user input into SQL.
- **CORS** configured restrictively to only the deployed frontend origin, not wildcard.
- **HTTPS enforced** on all deployed endpoints.
- **Dependency hygiene**: dependencies pinned in `requirements.txt` / `package-lock.json`; run a vulnerability scan (`pip-audit`, `npm audit`) before final submission and address any high-severity findings.
- **No admin/debug endpoints** exposed in the deployed build.

## Verification Checklist Before Demo

- [ ] Grep repository history for anything resembling a real API key or credential.
- [ ] Confirm `.env` is listed in `.gitignore` and was never committed.
- [ ] Manually test RLS by querying as a non-privileged/anonymous user and confirming reference tables are read-only and query_log rows from other users are inaccessible.
- [ ] Send malformed input to every endpoint and confirm the response is generic (no stack trace, no internal detail).
- [ ] Confirm CORS rejects requests from an arbitrary third-party origin.
