/** Pure configuration checks shared by k6 and the dependency-free Node checks. */
const positive = (value, name, fallback) => {
  const number = Number(value ?? fallback)
  if (!Number.isSafeInteger(number) || number <= 0) throw new Error(`${name} must be a positive integer`)
  return number
}
const duration = (value) => {
  const match = /^(\d+)(s|m)$/.exec(value)
  if (!match || Number(match[1]) <= 0 || Number(match[1]) * (match[2] === 'm' ? 60 : 1) > 1800) {
    throw new Error('DURATION must be between 1s and 30m')
  }
  return value
}
const validToken = (token) => typeof token === 'string' && token.length >= 20 && !token.includes('REPLACE_')

export function buildConfig(env, fixtures) {
  if (!env.BASE_URL || !/^https?:\/\/[^/@\s?#]+(?:\/[^\s?#]*)?$/.test(env.BASE_URL)) {
    throw new Error('BASE_URL must explicitly name a test API URL, without credentials or query strings')
  }
  const scenario = env.SCENARIO || 'read'
  if (!['read', 'claim', 'ws'].includes(scenario)) throw new Error('SCENARIO must be read, claim, or ws')
  if (scenario !== 'read' && (env.ALLOW_WRITES !== 'true' || !['test', 'staging'].includes(env.TARGET_ENV))) {
    throw new Error('Write scenarios require ALLOW_WRITES=true and TARGET_ENV=test or staging')
  }
  const tokens = fixtures?.tokens || []
  if (!Array.isArray(tokens) || (scenario !== 'ws' && !tokens.length) || tokens.some((item) =>
    !validToken(item.access_token) || !Number.isSafeInteger(item.user_id) || item.user_id <= 0)) {
    throw new Error('tokens must contain valid pre-generated access_token and positive user_id entries')
  }
  if (scenario === 'claim' && (tokens.length < 100 || new Set(tokens.map((item) => item.user_id)).size !== tokens.length ||
    new Set(tokens.map((item) => item.access_token)).size !== tokens.length)) {
    throw new Error('The claim burst needs at least 100 distinct eligible booster accounts')
  }
  const readVus = positive(env.READ_VUS, 'READ_VUS', 20)
  const wsVus = positive(env.WS_VUS, 'WS_VUS', 10)
  if (readVus > 2000 || wsVus > 2000) throw new Error('VU count exceeds the script limit of 2000')
  const pairs = fixtures?.ws_pairs || []
  if (scenario === 'ws' && (!Array.isArray(pairs) || pairs.length < wsVus || pairs.some((pair) =>
    !validToken(pair.receiver_token) || !validToken(pair.sender_token) ||
    !Number.isSafeInteger(pair.receiver_user_id) || pair.receiver_user_id <= 0 ||
    !Number.isSafeInteger(pair.sender_user_id) || pair.sender_user_id <= 0 ||
    pair.receiver_token === pair.sender_token ||
    pair.receiver_user_id === pair.sender_user_id || !Number.isSafeInteger(pair.conversation_id) || pair.conversation_id <= 0))) {
    throw new Error('Each WS VU needs a conversation pair with distinct sender/receiver accounts and valid tokens')
  }
  if (scenario === 'ws' && (new Set(pairs.slice(0, wsVus).map((pair) => pair.receiver_user_id)).size !== wsVus ||
    new Set(pairs.slice(0, wsVus).map((pair) => pair.sender_user_id)).size !== wsVus)) {
    throw new Error('Use distinct receiver and sender accounts per WS VU to avoid per-user connection/send limits')
  }
  const prefix = env.RESULT_PREFIX || 'scripts/loadtest/results/capacity'
  if (!/^scripts\/loadtest\/results\/[a-zA-Z0-9_-]+$/.test(prefix)) {
    throw new Error('RESULT_PREFIX must stay under scripts/loadtest/results/; run k6 from the repository root')
  }
  return {
    baseUrl: env.BASE_URL.replace(/\/+$/, ''), scenario, readVus, wsVus, tokens, pairs,
    duration: duration(env.DURATION || '1m'),
    claimOrderId: scenario === 'claim' ? positive(env.CLAIM_ORDER_ID, 'CLAIM_ORDER_ID') : null,
    p95: positive(env.MAX_P95_MS, 'MAX_P95_MS', 1000), p99: positive(env.MAX_P99_MS, 'MAX_P99_MS', 2500),
    prefix,
  }
}

export function summarize(data, config) {
  const value = (metric, field) => data.metrics?.[metric]?.values?.[field] ?? null
  return {
    measured: true, observed_at: new Date().toISOString(), target: config.baseUrl, scenario: config.scenario,
    http: { qps: value('http_reqs', 'rate'), requests: value('http_reqs', 'count'),
      p95_ms: value('http_req_duration', 'p(95)'), p99_ms: value('http_req_duration', 'p(99)'),
      unexpected_rate: value('unexpected_http', 'rate') },
    endpoints: Object.fromEntries(['hall_refresh', 'wallet_query', 'claim_burst', 'chat_send'].map((name) => [name, {
      qps: value(`http_reqs{name:${name}}`, 'rate'), requests: value(`http_reqs{name:${name}}`, 'count'),
      p95_ms: value(`http_req_duration{name:${name}}`, 'p(95)'), p99_ms: value(`http_req_duration{name:${name}}`, 'p(99)'),
    }])),
    claims: { accepted: value('claim_accepted', 'count'), conflicts: value('claim_conflicts', 'count'),
      limited: value('claim_limited', 'count'), invariants_ok: value('claim_invariants_ok', 'rate') },
    websocket: { authenticated_rate: value('ws_authenticated', 'rate'), delivered_rate: value('ws_delivered', 'rate'),
      delivery_p95_ms: value('ws_delivery_ms', 'p(95)'), delivery_p99_ms: value('ws_delivery_ms', 'p(99)'),
      errors: value('ws_errors', 'count') },
    thresholds: Object.fromEntries(Object.entries(data.metrics || {}).filter(([, metric]) => metric.thresholds)
      .map(([name, metric]) => [name, metric.thresholds])),
  }
}
