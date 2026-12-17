/**
 * Frontend environment configuration.
 *
 * SECURITY.md / engineering rule 5:
 *  - No secret is ever written in frontend code. Only the public API base URL
 *    is read here; the browser bundle is public by definition, so nothing
 *    secret may be placed in a `VITE_`-prefixed variable.
 *  - The Supabase service-role key must NEVER reach the frontend. This module
 *    fails fast if one is ever configured, rather than shipping it silently.
 *
 * `frontend/.env.example` documents the variables; copy it to `frontend/.env`
 * locally (that file is git-ignored).
 */

/**
 * Same-origin base path — `/api/v1`, not an absolute URL.
 *
 * VEDA is reached from ONE origin in both local modes:
 *  - unified: the backend serves the built UI and the API (`python run.py`),
 *    so the API really is at `/api/v1` on that origin;
 *  - dev: `npm run dev` proxies `/api` to the backend (vite.config.ts), so the
 *    browser still only ever calls its own origin.
 *
 * A relative base therefore needs no CORS configuration at all, which matters
 * because the backend disables CORS unless ALLOWED_ORIGIN names the real
 * frontend origin (SECURITY.md). Set `VITE_API_BASE_URL` to an absolute
 * http(s) URL only to call a backend on a *different* origin (e.g. a deployed
 * API), which does require the backend's ALLOWED_ORIGIN to name this frontend.
 */
const DEFAULT_API_BASE_URL = '/api/v1'

function isHttpUrl(value: string): boolean {
  try {
    const url = new URL(value)
    return url.protocol === 'http:' || url.protocol === 'https:'
  } catch {
    return false
  }
}

/**
 * A same-origin path (`/api/v1`), or an absolute http(s) origin. The leading
 * `//` case is excluded: it is protocol-relative and would silently point the
 * clinical request at whatever host the page came from.
 */
function isUsableBaseUrl(value: string): boolean {
  if (value.startsWith('/')) return !value.startsWith('//')
  return isHttpUrl(value)
}

function normalizeBaseUrl(value: string): string {
  return value.replace(/\/+$/, '')
}

export interface EnvConfig {
  /**
   * Base URL of the VEDA API: a same-origin path (`/api/v1`, the default) or an
   * absolute `http(s)://` URL when the API is on another origin.
   */
  readonly apiBaseUrl: string
  /** Non-fatal configuration problems, surfaced in the UI rather than hidden. */
  readonly warnings: readonly string[]
}

function readConfig(): EnvConfig {
  const warnings: string[] = []

  // A service-role key in the browser bundle would let any visitor bypass RLS
  // (SECURITY.md, engineering rule 6). Refuse to start rather than leak it.
  if (import.meta.env.VITE_SUPABASE_SERVICE_ROLE_KEY) {
    throw new Error(
      'VITE_SUPABASE_SERVICE_ROLE_KEY is set in the frontend environment. ' +
        'The service-role key must never be exposed to browser code (SECURITY.md). ' +
        'Remove it from the frontend .env and restart.',
    )
  }

  const configured = import.meta.env.VITE_API_BASE_URL?.trim()
  let apiBaseUrl = DEFAULT_API_BASE_URL

  if (configured) {
    if (isUsableBaseUrl(configured)) {
      apiBaseUrl = normalizeBaseUrl(configured)
    } else {
      warnings.push(
        `VITE_API_BASE_URL is not a valid http(s) URL or same-origin path; falling back to ${DEFAULT_API_BASE_URL}.`,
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
