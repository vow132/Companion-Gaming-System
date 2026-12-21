import { createRenderer, reactive, ssrContextKey } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const fixture = vi.hoisted(() => ({ auth: null, get: vi.fn(), post: vi.fn(), navigate: vi.fn() }))
vi.mock('@/stores/auth', () => ({ useAuthStore: () => fixture.auth }))
vi.mock('@/utils/api', () => ({ default: { get: fixture.get, post: fixture.post } }))
vi.mock('vue-router', () => ({ useRoute: () => ({ params: { id: 3 }, query: {} }), useRouter: () => ({ push: fixture.navigate }) }))

import BossBoosterView from '../boss/BossBoosterView.vue'

const card = { kind: 'SERVICE', id: 71, title: '服务卡', price: '100.00', price_unit: 'ORDER' }
const apps = []
function open(isAdmin) {
  fixture.auth = reactive({ user: { id: 5, role: isAdmin ? 'ADMIN' : 'USER' }, isAuthenticated: true, isAdmin })
  const app = createRenderer({ createComment: () => ({}), insert() {}, remove() {} })
    .createApp({ ...BossBoosterView, render: () => null })
  app.provide(ssrContextKey, {})
  app.mount({})
  apps.push(app)
  return app._instance.setupState
}
beforeEach(() => {
  fixture.get.mockReset().mockImplementation(async path => ({ data: path === '/wallet'
    ? { available_balance: '100.00' } : { id: 3, services: [card] } }))
  fixture.post.mockReset().mockResolvedValue({ data: { id: 777 } })
  fixture.navigate.mockReset()
  const values = new Map()
  for (const name of ['localStorage', 'sessionStorage']) vi.stubGlobal(name, {
    getItem: key => values.get(key) || null, setItem: (key, value) => values.set(key, String(value)), removeItem: key => values.delete(key),
  })
})
afterEach(() => { apps.splice(0).forEach(app => app.unmount()); vi.unstubAllGlobals() })

describe('service card quotes', () => {
  it('keeps the full admin quote without a coupon or buyer wallet requirement', async () => {
    const view = open(true)
    await view.openService(card)
    expect(view.couponReady).toBe(true)
    expect(view.serviceShortfall).toBe(0)
    expect(fixture.get).not.toHaveBeenCalledWith('/wallet')
    view.serviceCoupon = { id: 9, discount: '20.00' }
    expect(view.servicePayable).toBe(100)
    await view.submitService()
    expect(fixture.post).toHaveBeenCalledWith('/services/71/order', expect.objectContaining({
      checkout: expect.objectContaining({ unit_price: '100.00', payable: '100.00' }), coupon_id: undefined,
    }))
    expect(fixture.navigate).toHaveBeenCalledWith(expect.objectContaining({ name: 'order-detail', params: { id: 777 } }))
  })
  it('requires a checked coupon quote and uses the customer cash payable', async () => {
    const view = open(false)
    await view.openService(card)
    await view.submitService()
    expect(fixture.post).not.toHaveBeenCalled()
    view.serviceCoupon = { id: 9, discount: '20.00' }
    view.couponReady = true
    await view.submitService()
    expect(fixture.post).toHaveBeenCalledWith('/services/71/order', expect.objectContaining({
      checkout: expect.objectContaining({ unit_price: '100.00', payable: '80.00' }), coupon_id: 9,
    }))
  })
})
