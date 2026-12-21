import axios from 'axios'
import { createRenderer, ssrContextKey } from 'vue'
import { createPinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const fixture = vi.hoisted(() => ({ navigate: vi.fn(), route: { params: { id: '12' }, query: {} } }))
vi.mock('@/router', () => ({ default: { push: vi.fn(), currentRoute: { value: { fullPath: '/checkout/12' } } } }))
vi.mock('vue-router', () => ({ useRoute: () => fixture.route, useRouter: () => ({ replace: fixture.navigate, push: fixture.navigate }) }))
vi.mock('@/stores/games', () => ({ useGamesStore: () => ({ ensureCatalog: async () => {}, getGameById: () => null }) }))

import api from '@/utils/api'
import { useAuthStore } from '@/stores/auth'
import { privateSessionEpoch, privateStoreIsolation } from '@/utils/privateSession'
import Checkout from '../boss/BossCheckoutView.vue'
import Service from '../ServiceDetailView.vue'

function storage() {
  const values = new Map()
  return { getItem: key => values.get(key) || null, setItem: (key, value) => values.set(key, String(value)), removeItem: key => values.delete(key) }
}
function response(config, data) { return { data, status: 200, statusText: 'OK', headers: {}, config } }
function httpError(config, status, message) {
  const error = new Error(message)
  error.config = config
  error.response = { status, data: { detail: message }, config, headers: {} }
  return error
}

let app, auth, pinia, expired, orderFailure, orderCalls, refreshCalls, releaseOrder, holdOrder
beforeEach(() => {
  vi.stubGlobal('localStorage', storage())
  vi.stubGlobal('sessionStorage', storage())
  fixture.navigate.mockReset()
  expired = false; orderFailure = false; holdOrder = false; orderCalls = 0; refreshCalls = 0
  pinia = createPinia().use(privateStoreIsolation)
  auth = useAuthStore(pinia)
  auth.setTokens('old-access', 'old-refresh')
  auth.setUser({ id: 5, role: 'USER' })
  axios.defaults.adapter = async config => {
    refreshCalls++
    return response(config, { access_token: 'new-access', refresh_token: 'new-refresh' })
  }
  api.defaults.adapter = async config => {
    if (config.url === '/products/12') return response(config, { id: 12, title: 'Test product', skus: [{ id: 1, price: '10.00' }] })
    if (config.url === '/wallet') return response(config, { available_balance: '100.00' })
    if (config.url === '/boosters') return response(config, { items: [] })
    if (config.url === '/services/12') return response(config, { id: 12, booster_id: 3, title: 'Test service', game_id: null, price_per_hour: '10.00', price_unit: 'HOUR' })
    if (config.url === '/auth/login') return response(config, { access_token: 'login-access', refresh_token: 'login-refresh', user: { id: 5, role: 'USER' } })
    if (/^\/(products|services)\/12\/order$/.test(config.url)) {
      orderCalls++
      if (expired && config.headers.Authorization === 'Bearer old-access') throw httpError(config, 401, 'expired')
      if (holdOrder) await new Promise(resolve => { releaseOrder = resolve })
      if (orderFailure) throw httpError(config, 422, '余额不足')
      return response(config, { id: 777 })
    }
    throw new Error(`Unexpected path: ${config.url}`)
  }
})
afterEach(() => { app?.unmount(); app = null; vi.unstubAllGlobals() })

async function open(kind, { couponsReviewed = true } = {}) {
  const component = kind === 'product' ? Checkout : Service
  const renderer = createRenderer({ createComment: () => ({}), insert() {}, remove() {} })
  app = renderer.createApp({ ...component, render: () => null }, kind === 'service' ? { id: 12 } : {})
  app.use(pinia); app.provide(ssrContextKey, {}); app.mount({})
  const view = app._instance.setupState
  await vi.waitFor(() => expect(kind === 'product' ? view.walletState : view.service?.id).toBe(kind === 'product' ? 'ready' : 12))
  if (kind === 'product') view.form.boss_contact = 'Test contact'
  // This renderless fixture replays the parent callback for CouponPicker's ready event.
  const onCouponReady = ready => { view.couponReady = ready }
  onCouponReady(couponsReviewed)
  return { view, onCouponReady, submit: () => kind === 'product' ? view.submit() : view.handleOrder(), error: () => kind === 'product' ? view.error : view.submitError }
}

describe.each(['product', 'service'])('%s checkout with the real authentication and HTTP interceptors', kind => {
  it('waits for coupon review before sending an order request', async () => {
    const { view, submit, onCouponReady } = await open(kind, { couponsReviewed: false })
    expect(view.couponReady).toBe(false)
    await submit()
    expect(orderCalls).toBe(0); expect(refreshCalls).toBe(0)
    expect(fixture.navigate).not.toHaveBeenCalled()
    expect(sessionStorage.getItem(`checkout.intent.5.${kind}.12`)).toBeNull()
    onCouponReady(true)
    await submit()
    expect(orderCalls).toBe(1)
    expect(fixture.navigate).toHaveBeenCalledWith(expect.objectContaining({ name: 'order-detail', params: { id: 777 } }))
  })
  it('handles a successful order after a normal 401 token refresh', async () => {
    const { submit, error } = await open(kind)
    expired = true
    await submit()
    expect(orderCalls).toBe(2); expect(refreshCalls).toBe(1)
    expect(auth.user.id).toBe(5); expect(auth.accessToken).toBe('new-access')
    expect(fixture.navigate).toHaveBeenCalledWith(expect.objectContaining({ name: 'order-detail', params: { id: 777 } }))
    expect(error()).toBe('')
    expect(sessionStorage.getItem(`checkout.intent.5.${kind}.12`)).toBeNull()
  })
  it('shows the business error returned after a normal 401 token refresh', async () => {
    const { submit, error } = await open(kind)
    expired = true; orderFailure = true
    await submit()
    expect(orderCalls).toBe(2); expect(refreshCalls).toBe(1)
    expect(error()).toBe('余额不足'); expect(fixture.navigate).not.toHaveBeenCalled()
    expect(sessionStorage.getItem(`checkout.intent.5.${kind}.12`)).toBeTruthy()
  })
  it('ignores an old response after switching accounts', async () => {
    const { submit, error } = await open(kind)
    holdOrder = true
    const pending = submit()
    await vi.waitFor(() => expect(orderCalls).toBe(1))
    auth.setTokens('account-b-access', 'account-b-refresh'); auth.setUser({ id: 8, role: 'USER' })
    releaseOrder(); await pending
    expect(auth.user.id).toBe(8); expect(fixture.navigate).not.toHaveBeenCalled(); expect(error()).toBe('')
  })
  it('ignores an old response after logout and login to the same account', async () => {
    const { submit, error } = await open(kind)
    holdOrder = true
    const pending = submit()
    await vi.waitFor(() => expect(orderCalls).toBe(1))
    auth.logout(); await auth.login('buyer@example.com', 'Password123')
    releaseOrder(); await pending
    expect(auth.user.id).toBe(5); expect(auth.accessToken).toBe('login-access')
    expect(fixture.navigate).not.toHaveBeenCalled(); expect(error()).toBe('')
  })
})

describe('business identity checks keep authentication session boundaries', () => {
  it('allows normal token rotation only when the caller opts in', () => {
    const context = auth.getSessionContext()
    auth.setTokens('new-access', 'new-refresh')
    expect(auth.isCurrentSession(context)).toBe(false)
    expect(auth.isCurrentSession(context, { requireSameToken: false })).toBe(true)
  })
  it('starts a new generation and clears private state for explicit same-account login', async () => {
    const context = auth.getSessionContext()
    const epoch = privateSessionEpoch()
    localStorage.setItem('signed_img_v1', '{"private":"url"}')
    const result = await auth.login('buyer@example.com', 'Password123')
    expect(result.success).toBe(true)
    expect(auth.sessionGeneration).toBeGreaterThan(context.generation)
    expect(privateSessionEpoch()).toBeGreaterThan(epoch)
    expect(localStorage.getItem('signed_img_v1')).toBeNull()
    expect(auth.isCurrentSession(context, { requireSameToken: false })).toBe(false)
  })
})
