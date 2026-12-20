export const NOTIFICATION_POLL_BASE_MS = 2_000
export const NOTIFICATION_POLL_MAX_MS = 30_000
export const NOTIFICATION_RECONCILE_MS = 30_000
const SLOW_RESPONSE_MS = 2_500

// A completed request schedules the next one. Slow requests and failures cannot
// accumulate interval callbacks while the network or the server is overloaded.
export function createNotificationPoller({
  run,
  isVisible = () => document.visibilityState === 'visible',
  isConnected = () => false,
  now = Date.now,
  random = Math.random,
  setTimer = (callback, delay) => window.setTimeout(callback, delay),
  clearTimer = (timer) => window.clearTimeout(timer),
}) {
  let interval = NOTIFICATION_POLL_BASE_MS
  let timer = null
  let running = false
  let inFlight = false
  let generation = 0

  function clear() {
    if (timer !== null) clearTimer(timer)
    timer = null
  }

  function schedule() {
    clear()
    if (!running || inFlight || !isVisible()) return
    const base = isConnected() ? Math.max(interval, NOTIFICATION_RECONCILE_MS) : interval
    const delay = Math.min(NOTIFICATION_POLL_MAX_MS, Math.round(base * (0.8 + 0.4 * random())))
    timer = setTimer(() => { tick().catch(() => {}) }, delay)
  }

  async function tick() {
    clear()
    if (!running || inFlight || !isVisible()) return
    const currentGeneration = generation
    const started = now()
    inFlight = true
    let failed = false
    let skipped = false
    try {
      const result = await run()
      failed = result?.failed === true
      skipped = result?.skipped === true
    } catch {
      failed = true
    } finally {
      inFlight = false
      if (currentGeneration === generation && !skipped) {
        interval = failed || now() - started >= SLOW_RESPONSE_MS
          ? Math.min(interval * 2, NOTIFICATION_POLL_MAX_MS)
          : Math.max(NOTIFICATION_POLL_BASE_MS, interval / 2)
      }
      schedule()
    }
  }

  return {
    start() { running = true; return tick() },
    stop() { running = false; generation += 1; clear() },
    pause() { clear() },
    resume() { schedule() },
    get interval() { return interval },
  }
}
