/** One key per submitted form; reuse it if the request needs to be retried. */
export function createFundRequestKey() {
  return globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random().toString(36).slice(2)}`
}
