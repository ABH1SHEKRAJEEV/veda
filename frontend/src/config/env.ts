/**
 * Frontend environment configuration.
 *
 * SECURITY.md / AGENTS.md Rule #5:
 *  - No secret is ever written in frontend code. Only the public API base URL
 *    is read here; the browser bundle is public by definition, so nothing
 *    secret may be placed in a `VITE_`-prefixed variable.
 *  - The Supabase service-role key must NEVER reach the frontend. This module
 *    fails fast if one is ever configured, rather than shipping it silently.
 *
 * `frontend/.env.example` documents the variables; copy it to `frontend/.env`
 * locally (that file is git-ignored).
 */

/** Vite exposes only `VITE_`-prefixed variables to browser code. */
const DEFAULT_DEV_API_BASE_URL = 'http://localhost:8000/api/v1'

function isHttpUrl(value: string): boolean {
  try {
    const url = new URL(value)
    return url.protocol === 'http:' || url.protocol === 'https:'
  } catch {
    return false
  }
}

function normalizeBaseUrl(value: string): string {
  return value.replace(/\/+$/, '')
}

export interface EnvConfig {
  /** Absolute base URL of the VEDA API, e.g. `http://localhost:8000/api/v1`. */
  readonly apiBaseUrl: string
  /** Non-fatal configuration problems, surfaced in the UI rather than hidden. */
  readonly warnings: readonly string[]
}

function readConfig(): EnvConfig {
  const warnings: string[] = []

  // A service-role key in the browser bundle would let any visitor bypass RLS
  // (SECURITY.md, AGENTS.md Rule #6). Refuse to start rather than leak it.
  if (import.meta.env.VITE_SUPABASE_SERVICE_ROLE_KEY) {
    throw new Error(
      'VITE_SUPABASE_SERVICE_ROLE_KEY is set in the frontend environment. ' +
        'The service-role key must never be exposed to browser code (SECURITY.md). ' +
        'Remove it from the frontend .env and restart.',
    )
  }

  const configured = import.meta.env.VITE_API_BASE_URL?.trim()
  let apiBaseUrl = DEFAULT_DEV_API_BASE_URL

  if (configured) {
    if (isHttpUrl(configured)) {
      apiBaseUrl = normalizeBaseUrl(configured)
    } else {
      warnings.push(
        `VITE_API_BASE_URL is not a valid http(s) URL; falling back to ${DEFAULT_DEV_API_BASE_URL}.`,
      )
    }
  }

  return { apiBaseUrl, warnings }
}

export const env: EnvConfig = readConfig()

/**
 * Request timeout. The API is local/rule-based (no long-running computation), so
 * a hung request must fail quickly and visibly rather than leave the UI
 * spinning (UI_SPEC.md "Live Recompute Behavior").
 */
export const API_TIMEOUT_MS = 15_000

/** UI_SPEC.md: show a loading state for any request taking longer than ~300ms. */
export const SLOW_REQUEST_THRESHOLD_MS = 300
