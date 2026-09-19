/// <reference types="vite/client" />

/**
 * Frontend environment variables (frontend/.env.example).
 *
 * Only `VITE_`-prefixed variables are exposed to browser code by Vite.
 * SECURITY.md: the Supabase service-role key must never be present in the
 * frontend environment. `src/config/env.ts` fails fast if a service-role-named
 * variable is ever configured here.
 */
interface ImportMetaEnv {
  readonly VITE_API_BASE_URL?: string
  readonly VITE_SUPABASE_URL?: string
  readonly VITE_SUPABASE_ANON_KEY?: string
  /** Present only by mistake — guarded against in src/config/env.ts. */
  readonly VITE_SUPABASE_SERVICE_ROLE_KEY?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}
