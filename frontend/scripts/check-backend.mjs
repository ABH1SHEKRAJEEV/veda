/**
 * Pre-dev backend check (npm `predev`).
 *
 * `npm run dev` proxies `/api` to the backend (vite.config.ts), so starting the
 * dev server with no backend behind it turns every request the UI makes into an
 * ECONNREFUSED proxy error — noise that hides the one thing worth knowing.
 * This check runs first and says it plainly.
 *
 * It NEVER blocks the dev server: the frontend is still useful on its own and
 * the UI reports the failure itself. A missing backend is a warning, not an
 * error. The probe retries for a few seconds so that `python run.py --dev`,
 * which starts the backend and the dev server together, does not warn while
 * uvicorn is still binding its port.
 */
const BASE = process.env.VEDA_BACKEND_URL ?? 'http://localhost:8000';
const TOTAL_WAIT_MS = 8000;
const RETRY_INTERVAL_MS = 500;
const PROBE_TIMEOUT_MS = 1000;

/** Any HTTP response — including 4xx — means the backend is answering. */
async function probe() {
  try {
    const response = await fetch(`${BASE}/api/v1/recommend`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: '{}',
      signal: AbortSignal.timeout(PROBE_TIMEOUT_MS),
    });
    return response.status > 0;
  } catch {
    return false;
  }
}

async function waitForBackend() {
  const deadline = Date.now() + TOTAL_WAIT_MS;
  for (;;) {
    if (await probe()) return true;
    if (Date.now() >= deadline) return false;
    await new Promise((resolve) => setTimeout(resolve, RETRY_INTERVAL_MS));
  }
}

if (!(await waitForBackend())) {
  console.warn(
    `\n  ! The VEDA backend is not answering on ${BASE}.\n` +
      '    The dev server will start, but every API request will fail until it is up.\n' +
      '    Start both halves with one command (from the repository root):\n' +
      '        python run.py --dev\n' +
      '    or the backend alone:\n' +
      '        cd backend && python -m uvicorn app.main:app --port 8000\n',
  );
}
