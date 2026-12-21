import http from 'k6/http'
import ws from 'k6/ws'
import { check, sleep } from 'k6'
import { Counter, Rate, Trend } from 'k6/metrics'
import { buildConfig, summarize } from './contract.mjs'

if (!__ENV.TOKEN_FILE) throw new Error('TOKEN_FILE must point to pre-generated test credentials')
const config = buildConfig(__ENV, JSON.parse(open(__ENV.TOKEN_FILE)))
const unexpected = new Rate('unexpected_http')
const accepted = new Counter('claim_accepted')
const conflicts = new Counter('claim_conflicts')
const limited = new Counter('claim_limited')
const invariants = new Rate('claim_invariants_ok')
const wsAuthenticated = new Rate('ws_authenticated')
const wsDelivered = new Rate('ws_delivered')
const wsDeliveryMs = new Trend('ws_delivery_ms', true)
const wsErrors = new Counter('ws_errors')

const scenarios = {
  read: { executor: 'constant-vus', vus: config.readVus, duration: config.duration, exec: 'readTraffic' },
  claim: { executor: 'per-vu-iterations', vus: 100, iterations: 1, maxDuration: '45s', exec: 'claimBurst' },
  ws: { executor: 'constant-vus', vus: config.wsVus, duration: config.duration, gracefulStop: '15s', exec: 'chatDelivery' },
}
const thresholds = {
  checks: ['rate>0.99'],
  unexpected_http: ['rate<0.01'],
  http_req_duration: [`p(95)<${config.p95}`, `p(99)<${config.p99}`],
}
const endpointNames = config.scenario === 'read' ? ['hall_refresh', 'wallet_query']
  : config.scenario === 'claim' ? ['claim_burst'] : ['chat_send']
for (const name of endpointNames) {
  thresholds[`http_req_duration{name:${name}}`] = [`p(95)<${config.p95}`, `p(99)<${config.p99}`]
  thresholds[`http_reqs{name:${name}}`] = ['rate>0']
}
if (config.scenario === 'claim') {
  thresholds.claim_accepted = ['count>0']
  thresholds.claim_invariants_ok = ['rate==1']
}
if (config.scenario === 'ws') {
  thresholds.ws_authenticated = ['rate>0.99']
  thresholds.ws_delivered = ['rate>0.99']
  thresholds.ws_errors = ['count==0']
  thresholds.ws_delivery_ms = [`p(95)<${config.p95}`, `p(99)<${config.p99}`]
}
export const options = {
  scenarios: { [config.scenario]: scenarios[config.scenario] }, thresholds,
  summaryTrendStats: ['avg', 'min', 'med', 'max', 'p(95)', 'p(99)'],
}
const headers = (token) => ({ Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' })
const params = (token, name, expected = [200]) => ({ headers: headers(token), tags: { name }, timeout: '10s',
  responseCallback: http.expectedStatuses(...expected) })
const body = (response) => { try { return response.json() } catch { return null } }

export function setup() {
  if (config.scenario !== 'claim') return null
  const response = http.get(`${config.baseUrl}/orders/${config.claimOrderId}`,
    params(config.tokens[0].access_token, 'claim_fixture'))
  const order = body(response)
  if (response.status !== 200 || !order || order.claimed_count !== 0 || order.claim_status !== 'OPEN' ||
      !['PENDING', 'LOCKED'].includes(order.status) || !Number.isInteger(order.max_claims) || order.max_claims <= 0) {
    throw new Error('CLAIM_ORDER_ID must be a fresh, open test order with funded slots and no claims')
  }
  return { maxClaims: order.max_claims }
}

export function readTraffic() {
  const token = config.tokens[(__VU - 1) % config.tokens.length].access_token
  const isHall = __ITER % 2 === 0
  const path = isHall ? '/orders/?page=1&pageSize=25&slim=1' : '/wallet'
  const response = http.get(`${config.baseUrl}${path}`, params(token, isHall ? 'hall_refresh' : 'wallet_query'))
  unexpected.add(response.status !== 200)
  check(response, { 'read status 200': (r) => r.status === 200,
    'read response has expected shape': () => isHall ? Array.isArray(body(response)?.items) : body(response)?.available_balance != null })
  // One hall refresh per four seconds per account stays below the normal hall limit.
  sleep(2 + Math.random() * 0.25)
}

export function claimBurst() {
  const token = config.tokens[__VU - 1].access_token
  const response = http.put(`${config.baseUrl}/orders/${config.claimOrderId}/accept`, '{}',
    params(token, 'claim_burst', [200, 409, 429]))
  unexpected.add(![200, 409, 429].includes(response.status))
  accepted.add(response.status === 200 ? 1 : 0)
  conflicts.add(response.status === 409 ? 1 : 0)
  limited.add(response.status === 429 ? 1 : 0)
  check(response, { 'claim is accepted, conflict, or explicitly limited': (r) => [200, 409, 429].includes(r.status),
    'accepted claim belongs to target order': () => response.status !== 200 || body(response)?.id === config.claimOrderId })
}

export function chatDelivery() {
  const pair = config.pairs[__VU - 1]
  const marker = `loadtest-${__VU}-${__ITER}-${Date.now()}`
  let authenticated = false
  let delivered = false
  let sendStarted = 0
  wsErrors.add(0)
  let response
  try {
    response = ws.connect(`${config.baseUrl.replace(/^http/, 'ws')}/chat/ws`, { tags: { name: 'chat_socket' } }, (socket) => {
    socket.on('open', () => socket.send(JSON.stringify({ event: 'auth', data: { token: pair.receiver_token } })))
    socket.on('error', () => { wsErrors.add(1); socket.close() })
    socket.on('message', (raw) => {
      let event
      try { event = JSON.parse(raw) } catch { wsErrors.add(1); socket.close(); return }
      if (event.event === 'auth_fail' || event.event === 'error') { wsErrors.add(1); socket.close(); return }
      if (event.event === 'auth_ok' && !authenticated) {
        authenticated = event.data?.user_id === pair.receiver_user_id
        if (!authenticated) { wsErrors.add(1); socket.close(); return }
        sendStarted = Date.now()
        // The real app sends via HTTP and receives new_message on the other user's WS.
        const sent = http.post(`${config.baseUrl}/chat/conversations/${pair.conversation_id}/messages`,
          JSON.stringify({ content: marker }), params(pair.sender_token, 'chat_send', [201]))
        unexpected.add(sent.status !== 201)
        if (!check(sent, { 'chat persisted for the intended sender': () => sent.status === 201 &&
            body(sent)?.sender_id === pair.sender_user_id && body(sent)?.conversation_id === pair.conversation_id })) {
          wsErrors.add(1); socket.close()
        }
      }
      if (authenticated && event.event === 'new_message' && event.data?.conversation_id === pair.conversation_id &&
          event.data?.message?.content === marker && event.data?.message?.sender_id === pair.sender_user_id) {
        delivered = true
        wsDeliveryMs.add(Date.now() - sendStarted)
        socket.close()
      }
    })
    socket.setTimeout(() => { if (!delivered) wsErrors.add(1); socket.close() }, 10000)
    })
  } catch {
    wsErrors.add(1)
  }
  wsAuthenticated.add(authenticated)
  wsDelivered.add(delivered)
  check(response, { 'websocket upgrade 101': (r) => r?.status === 101,
    'authenticated receiver got the actual chat message': () => authenticated && delivered })
  sleep(2)
}

export function teardown(data) {
  if (config.scenario !== 'claim') return
  const response = http.get(`${config.baseUrl}/orders/${config.claimOrderId}`,
    params(config.tokens[0].access_token, 'claim_verify'))
  const order = body(response)
  const valid = response.status === 200 && order?.id === config.claimOrderId &&
    order.max_claims === data.maxClaims && Number.isInteger(order.claimed_count) &&
    order.claimed_count > 0 && order.claimed_count <= data.maxClaims
  invariants.add(valid)
  check(response, { 'post-burst claims remain within funded capacity': () => valid })
}

export function handleSummary(data) {
  const report = summarize(data, config)
  return {
    stdout: `${JSON.stringify(report, null, 2)}\n`,
    [`${config.prefix}.baseline.json`]: JSON.stringify(report, null, 2),
    [`${config.prefix}.k6.json`]: JSON.stringify(data, null, 2),
  }
}
