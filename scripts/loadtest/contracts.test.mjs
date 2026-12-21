import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { buildConfig, summarize } from './contract.mjs'

const token = 'header.payload.signature'
const tokens = Array.from({ length: 100 }, (_, index) => ({ access_token: `${token}-${index}`, user_id: index + 1 }))
const env = { BASE_URL: 'http://127.0.0.1:8000/api/v1' }
test('base URL and write authorization are explicit and read is the default', () => {
  assert.throws(() => buildConfig({}, { tokens }), /BASE_URL/)
  assert.equal(buildConfig(env, { tokens }).scenario, 'read')
  assert.throws(() => buildConfig({ ...env, SCENARIO: 'claim', CLAIM_ORDER_ID: '1' }, { tokens }), /ALLOW_WRITES/)
  assert.throws(() => buildConfig({ ...env, SCENARIO: 'ws', ALLOW_WRITES: 'true', TARGET_ENV: 'production' }, { tokens }), /TARGET_ENV/)
  assert.throws(() => buildConfig({ ...env, RESULT_PREFIX: '../outside' }, { tokens }), /RESULT_PREFIX/)
})
test('claim burst requires 100 distinct boosters and a specific fixture order', () => {
  const write = { ...env, SCENARIO: 'claim', ALLOW_WRITES: 'true', TARGET_ENV: 'staging', CLAIM_ORDER_ID: '7' }
  assert.throws(() => buildConfig(write, { tokens: tokens.slice(0, 99) }), /100 distinct/)
  assert.throws(() => buildConfig(write, { tokens: tokens.map((entry) => ({ ...entry, user_id: 1 })) }), /100 distinct/)
  assert.equal(buildConfig(write, { tokens }).claimOrderId, 7)
})
test('WS validation requires actual sender/receiver pairs and rejects same-account echo', () => {
  const write = { ...env, SCENARIO: 'ws', ALLOW_WRITES: 'true', TARGET_ENV: 'test', WS_VUS: '1' }
  assert.throws(() => buildConfig(write, { ws_pairs: [] }), /conversation pair/)
  const pair = { receiver_token: token, sender_token: `${token}-sender`, receiver_user_id: 1, sender_user_id: 2, conversation_id: 7 }
  assert.equal(buildConfig(write, { ws_pairs: [pair] }).wsVus, 1)
  assert.throws(() => buildConfig(write, { ws_pairs: [{ ...pair, sender_user_id: 1 }] }), /distinct/)
})
test('summary contains observed metrics and leaves unavailable values null', () => {
  const config = buildConfig(env, { tokens })
  const result = summarize({ metrics: { http_reqs: { values: { count: 100, rate: 12 } },
    http_req_duration: { values: { 'p(95)': 200, 'p(99)': 350 } } } }, config)
  assert.equal(result.http.qps, 12)
  assert.equal(result.http.p95_ms, 200)
  assert.equal(result.websocket.delivered_rate, null)
  assert.equal(JSON.stringify(result).includes(token), false)
})
test('k6 script checks message delivery, fresh fixture and funded capacity', () => {
  const source = readFileSync(new URL('./platform.k6.js', import.meta.url), 'utf8')
  assert.match(source, /vus: 100, iterations: 1/)
  assert.match(source, /order.claimed_count !== 0/)
  assert.match(source, /event.event === 'new_message'/)
  assert.match(source, /event.data\?\.message\?\.content === marker/)
  assert.match(source, /order.claimed_count <= data.maxClaims/)
  assert.doesNotMatch(source, /event: 'ping'/)
})
