import { createRenderer, ssrContextKey } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import BossOrdersView from '../boss/BossOrdersView.vue'

vi.mock('@/api/boss', () => ({ bossApi: { myOrders: vi.fn().mockResolvedValue({ items: [], pages: 1 }) }, errorText: String, formatMoney: String }))
vi.mock('vue-router', () => ({ useRoute: () => ({ query: {} }), useRouter: () => ({ replace: vi.fn() }) }))
vi.mock('@/components/boss/BossShell.vue', () => ({ default: { render: () => null } }))

let app
afterEach(() => app?.unmount())

function openOrders() {
  const renderer = createRenderer({ createComment: () => ({}), insert() {}, remove() {} })
  app = renderer.createApp({ ...BossOrdersView, render: () => null })
  app.provide(ssrContextKey, {})
  app.mount({})
  return app._instance.setupState
}

describe('老板订单实付按服务端流水金额显示', () => {
  it('取消一个券单名额后使用90，不将原优惠再次减为80', () => {
    const view = openOrders()
    expect(view.paidTotal({ price: '100', max_claims: 1, coupon_discount: '20', publisher_paid_amount: '90.00' })).toBe(90)
    expect(view.paidTotal({ price: '100', max_claims: 1, coupon_discount: '20', publisher_paid_amount: '0.00' })).toBe(0)
  })
  it('没有财务流水的历史单保留未知金额，不猜测错误实付', () => {
    const view = openOrders()
    expect(view.paidTotal({ price: '100', max_claims: 1, coupon_discount: '20' })).toBeNull()
  })
})
