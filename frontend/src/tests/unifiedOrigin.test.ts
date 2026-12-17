/**
 * Unified single-origin wiring.
 *
 * The browser must reach the VEDA API from the SAME origin it loaded the UI from,
 * because the backend deliberately disables CORS unless ALLOWED_ORIGIN names a
 * real frontend origin (SECURITY.md; `backend/app/main.py`). Two mechanisms make
 * that true and both are pinned here:
 *
 *   * the default API base is a same-origin path (`/api/v1`), which works whether
 *     the backend also serves the built UI (`python run.py`) or the dev server
 *     proxies `/api` to it (`npm run dev`); and
 *   * `vite.config.ts` actually has that proxy, so `npm run dev` cannot silently
 *     regress into a cross-origin call that the browser would block.
 *
 * Nothing here asserts a clinical value; every expectation is about transport.
 */
import { afterEach, describe, expect, it, vi } from 'vitest'

import packageJson from '../../package.json'
import checkBackendSource from '../../scripts/check-backend.mjs?raw'
import viteConfigSource from '../../vite.config.ts?raw'
import type { FetchLike } from '../api/client'

/**
 * Load `config/env` fresh with the given `VITE_*` values.
 *
 * The module reads `import.meta.env` once at import time, so each case needs a
 * clean module registry. An empty string means "unset" — `env.ts` trims and
 * treats empty as absent, which avoids depending on how `vi.stubEnv` handles an
 * explicit `undefined`.
 */
async function loadEnv(values: Record<string, string> = {}) {
  vi.resetModules()
  vi.unstubAllEnvs()
  for (const [key, value] of Object.entries(values)) vi.stubEnv(key, value)
  return import('../config/env')
}

afterEach(() => {
  vi.unstubAllEnvs()
})

describe('API base URL — same-origin by default', () => {
  it('defaults to the same-origin API path so the browser never crosses origins', async () => {
    const { env } = await loadEnv()

    expect(env.apiBaseUrl).toBe('/api/v1')
    expect(env.warnings).toEqual([])
    // The point of the default: it is relative, so the request is same-origin.
    expect(env.apiBaseUrl.startsWith('/')).toBe(true)
  })

  it('honours an absolute URL when the API is on another origin', async () => {
    const { env } = await loadEnv({ VITE_API_BASE_URL: 'http://api.example/api/v1/' })

    expect(env.apiBaseUrl).toBe('http://api.example/api/v1')
  })

  it('honours a same-origin path override and drops the trailing slash', async () => {
    const { env } = await loadEnv({ VITE_API_BASE_URL: '/veda/api/v1/' })

    expect(env.apiBaseUrl).toBe('/veda/api/v1')
  })

  it.each(['//evil.example/api/v1', 'not a url', 'ftp://api.example'])(
    'falls back to the same-origin default and warns for %s',
    async (value) => {
      const { env } = await loadEnv({ VITE_API_BASE_URL: value })

      expect(env.apiBaseUrl).toBe('/api/v1')
      expect(env.warnings).toHaveLength(1)
      expect(env.warnings[0]).toContain('VITE_API_BASE_URL')
    },
  )

  it('refuses to start if a service-role key is present in the frontend env', async () => {
    await expect(
      loadEnv({ VITE_SUPABASE_SERVICE_ROLE_KEY: 'not-a-real-key' }),
    ).rejects.toThrow(/service-role key must never be exposed/i)
  })
})

describe('API client — requests stay on the app’s own origin', () => {
  it('calls every endpoint under the same-origin base', async () => {
    vi.resetModules()
    vi.unstubAllEnvs()

    const { createVedaApi } = await import('../api/vedaClient')
    const urls: string[] = []
    const fetchImpl: FetchLike = async (input) => {
      urls.push(input)
      return new Response('{}', {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    }

    const api = createVedaApi({ fetchImpl })
    await api.resolveDiplotype({ gene: 'CYP2D6', genotype_input: '*1/*1' })
    await api.phenoconvert({
      gene: 'CYP2D6',
      genetic_phenotype: 'normal',
      active_medications: [],
    })
    await api.recommend({
      gene: 'CYP2D6',
      genotype_input: '*1/*1',
      target_drug: 'codeine',
      active_medications: [],
    })

    // Relative URLs: fetched from whatever origin served the page.
    expect(urls).toEqual([
      '/api/v1/diplotype',
      '/api/v1/phenoconvert',
      '/api/v1/recommend',
    ])
    expect(urls.every((url) => url.startsWith('/api/v1/'))).toBe(true)
  })
})

describe('Vite dev server — proxies the API to the backend', () => {
  it('explains a missing backend instead of only logging ECONNREFUSED stacks', () => {
    // Running `npm run dev` with no backend behind it used to produce a raw
    // AggregateError per request, which hides the actual cause. npm runs
    // `predev` first, and the proxy itself explains the failure once if the
    // check is bypassed.
    expect(packageJson.scripts.predev).toContain('scripts/check-backend.mjs')
    expect(checkBackendSource).toContain('python run.py --dev')
    expect(viteConfigSource).toContain('cannot reach the VEDA backend')
  })

  it('routes /api to the backend port run.py starts', () => {
    // Static guard, in the style of the seed-parity check in
    // referenceOptions.test.ts: removing the proxy would make `npm run dev`
    // cross-origin, and CORS would then block every request in the browser.
    expect(viteConfigSource).toMatch(/['"]\/api['"]\s*:/)
    expect(viteConfigSource).toContain('http://localhost:8000')
    expect(viteConfigSource).toMatch(/port:\s*5173/)
  })
})
