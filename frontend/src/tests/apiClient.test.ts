import { describe, expect, it, vi } from 'vitest'
import { z } from 'zod'

import { VedaApiClient } from '../api/client'
import type { FetchLike } from '../api/client'
import { SAFE_MESSAGES } from '../api/errors'
import { AMBIGUOUS_DIPLOTYPE_BODY, fakeFetch } from './fixtures'

const echoSchema = z.object({ value: z.number() }).passthrough()

function jsonResponse(status: number, body: unknown, text?: string): Response {
  return new Response(text ?? JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function clientWith(fetchImpl: FetchLike, timeoutMs = 1000): VedaApiClient {
  return new VedaApiClient({ baseUrl: 'http://api.test/api/v1/', fetchImpl, timeoutMs })
}

describe('VedaApiClient — request handling', () => {
  it('joins the base URL and path without duplicating slashes and serializes the body', async () => {
    const seen: Array<{ url: string; init: RequestInit }> = []
    const fetchImpl: FetchLike = async (url, init) => {
      seen.push({ url, init })
      return jsonResponse(200, { value: 1 })
    }

    const result = await clientWith(fetchImpl).post('/diplotype', {
      gene: 'CYP2D6',
      genotype_input: '*1/*2',
    }, echoSchema)

    expect(result.ok).toBe(true)
    expect(seen).toHaveLength(1)
    expect(seen[0]?.url).toBe('http://api.test/api/v1/diplotype')
    expect(seen[0]?.init.method).toBe('POST')
    expect(JSON.parse(String(seen[0]?.init.body))).toEqual({
      gene: 'CYP2D6',
      genotype_input: '*1/*2',
    })
    expect((seen[0]?.init.headers as Record<string, string>)['Content-Type']).toBe(
      'application/json',
    )
  })

  it('returns parsed, contract-validated data on 2xx', async () => {
    const fetchImpl = fakeFetch({ '/recommend': { status: 200, body: { value: 7 } } })
    const result = await clientWith(fetchImpl).post('/recommend', {}, echoSchema)
    expect(result).toMatchObject({ ok: true, status: 200, data: { value: 7 } })
  })
})

describe('VedaApiClient — failure classification matches the API_SPEC taxonomy', () => {
  const cases: Array<{ name: string; status: number; body: unknown; expected: string }> = [
    { name: '400 invalid_input', status: 400, body: { error: 'invalid_input', message: 'bad value' }, expected: 'validation' },
    { name: '422 invalid_input (generic)', status: 422, body: { error: 'invalid_input', message: 'malformed body' }, expected: 'validation' },
    { name: '422 ambiguous', status: 422, body: AMBIGUOUS_DIPLOTYPE_BODY, expected: 'ambiguous' },
    {
      name: '422 insufficient_data',
      status: 422,
      body: { error: 'insufficient_data', message: 'unresolved interaction' },
      expected: 'insufficient_data',
    },
    {
      name: '422 indication_required',
      status: 422,
      body: { error: 'indication_required', message: 'indication needed' },
      expected: 'indication_required',
    },
    {
      name: '404 unsupported_combination',
      status: 404,
      body: { error: 'unsupported_combination', message: 'no sourced row' },
      expected: 'unsupported',
    },
    {
      name: '409 conflicting_source_data',
      status: 409,
      body: { error: 'conflicting_source_data', message: 'disputed' },
      expected: 'conflict',
    },
    { name: '500 internal_error', status: 500, body: { error: 'internal_error', message: 'x' }, expected: 'internal' },
  ]

  for (const testCase of cases) {
    it(`classifies ${testCase.name}`, async () => {
      const fetchImpl = fakeFetch({ '/x': { status: testCase.status, body: testCase.body } })
      const result = await clientWith(fetchImpl).post('/x', {}, echoSchema)
      expect(result.ok).toBe(false)
      if (result.ok) throw new Error('expected failure')
      expect(result.kind).toBe(testCase.expected)
      expect(result.status).toBe(testCase.status)
    })
  }

  it('carries the structured candidate set on an ambiguous failure', async () => {
    const fetchImpl = fakeFetch({ '/x': { status: 422, body: AMBIGUOUS_DIPLOTYPE_BODY } })
    const result = await clientWith(fetchImpl).post('/x', {}, echoSchema)
    if (result.ok) throw new Error('expected failure')
    expect(result.ambiguity).toMatchObject({
      ambiguityType: 'indeterminate',
      candidateDiplotypes: ['*1/*22'],
      candidatePhenotypes: ['indeterminate'],
      recommendationAction: 'no_recommendation',
      ambiguousAlternatives: ['*1/*22'],
    })
  })

  it('does NOT treat a bare proxy 404 as "unsupported combination"', async () => {
    // A misconfigured base URL or a reverse-proxy 404 must never tell a
    // clinician that VEDA has no reference row when VEDA never answered.
    const fetchImpl = fakeFetch({}) // every path falls through to {"detail":"Not Found"}
    const result = await clientWith(fetchImpl).post('/recommend', {}, echoSchema)
    if (result.ok) throw new Error('expected failure')
    expect(result.kind).toBe('http')
    expect(result.kind).not.toBe('unsupported')
  })

  it('uses a safe generic message for a non-JSON error body and never echoes it', async () => {
    const fetchImpl: FetchLike = async () =>
      new Response('<html>nginx 502 Bad Gateway</html>', { status: 502 })
    const result = await clientWith(fetchImpl).post('/recommend', {}, echoSchema)
    if (result.ok) throw new Error('expected failure')
    expect(result.kind).toBe('internal')
    // The text must agree with the classification. A 5xx reached *something*
    // that failed, so SAFE_MESSAGES.http ("the request could not be
    // completed") misdescribed it and was the message this case used to carry.
    expect(result.message).toBe(SAFE_MESSAGES.internal)
    expect(result.message).toMatch(/no clinical result/i)
    expect(result.message).not.toContain('nginx')
    expect(result.message).not.toContain('<html>')
  })

  it('describes a bodyless 5xx as an API failure, not a bad request', async () => {
    // The shape a dev proxy produces when the backend is unreachable: Vite
    // answers 500 with an empty body, so there is no server message to show.
    // It must not be presented as though the caller's request was invalid, and
    // it must never imply a clinical result.
    const fetchImpl: FetchLike = async () => new Response('', { status: 500 })
    const result = await clientWith(fetchImpl).post('/recommend', {}, echoSchema)
    if (result.ok) throw new Error('expected failure')
    expect(result.kind).toBe('internal')
    expect(result.message).toBe(SAFE_MESSAGES.internal)
    expect(result.message).not.toBe(SAFE_MESSAGES.validation)
  })

  it('still surfaces a server-provided message on a 5xx', async () => {
    // The fix above must not swallow real server detail: when the API does
    // describe the failure, that text is what the clinician sees.
    const fetchImpl: FetchLike = async () =>
      jsonResponse(500, { error: 'internal', message: 'Upstream reference table unavailable.' })
    const result = await clientWith(fetchImpl).post('/recommend', {}, echoSchema)
    if (result.ok) throw new Error('expected failure')
    expect(result.kind).toBe('internal')
    expect(result.message).toBe('Upstream reference table unavailable.')
  })
})

describe('VedaApiClient — transport failures and contract violations', () => {
  it('classifies a rejected fetch as a network failure', async () => {
    const fetchImpl: FetchLike = async () => {
      throw new TypeError('Failed to fetch')
    }
    const result = await clientWith(fetchImpl).post('/x', {}, echoSchema)
    if (result.ok) throw new Error('expected failure')
    expect(result.kind).toBe('network')
    expect(result.status).toBeNull()
    expect(result.message).toBe(SAFE_MESSAGES.network)
  })

  it('aborts and classifies a hanging request as a timeout', async () => {
    vi.useFakeTimers()
    try {
      const fetchImpl: FetchLike = (_input, init) =>
        new Promise<Response>((_resolve, reject) => {
          init.signal?.addEventListener('abort', () => {
            const error = new Error('aborted')
            error.name = 'AbortError'
            reject(error)
          })
        })

      const pending = clientWith(fetchImpl, 25).post('/x', {}, echoSchema)
      await vi.advanceTimersByTimeAsync(30)
      const result = await pending

      if (result.ok) throw new Error('expected failure')
      expect(result.kind).toBe('timeout')
      expect(result.message).toBe(SAFE_MESSAGES.timeout)
    } finally {
      vi.useRealTimers()
    }
  })

  it('classifies a 2xx body that violates the contract as malformed, not success', async () => {
    const fetchImpl = fakeFetch({ '/x': { status: 200, body: { value: 'not-a-number' } } })
    const result = await clientWith(fetchImpl).post('/x', {}, echoSchema)
    if (result.ok) throw new Error('expected failure')
    expect(result.kind).toBe('malformed_response')
  })

  it('classifies a 2xx non-JSON body as malformed', async () => {
    const fetchImpl = fakeFetch({ '/x': { status: 200, body: null, rawText: 'not json' } })
    const result = await clientWith(fetchImpl).post('/x', {}, echoSchema)
    if (result.ok) throw new Error('expected failure')
    expect(result.kind).toBe('malformed_response')
  })
})
