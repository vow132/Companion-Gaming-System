import { setImmediate as settle } from 'node:timers/promises'
import { createRenderer, ssrContextKey } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import Checkout from '../boss/BossCheckoutView.vue'

const { api, route } = vi.hoisted(() => ({
  api: { product: vi.fn(), wallet: vi.fn(), boosters: vi.fn(), booster: vi.fn(), orderProduct: vi.fn() },
  route: { params: { id: '12' }, query: {} },
}))
vi.mock('@/api/boss', async (original) => ({ ...await original(), bossApi: api }))
vi.mock('@/utils/api', () => ({ default: {} }))
vi.mock('@/stores/auth', () => ({ useAuthStore: () => ({ user: { id: 5 } }) }))
vi.mock('vue-router', () => ({ useRoute: () => route, useRouter: () => ({}) }))

const product = {
  id: 12, title: '双排陪玩',
  skus: [{ id: 1, price: 10 }, { id: 2, price: 80000 }],
}
let app
async function openCheckout() {
  // 挂载实际 setup 和生命周期；这些回归只需要观察业务状态。
  const renderer = createRenderer({ createComment: () => ({}), insert() {}, remove() {} })
  app = renderer.createApp({ ...Checkout, render: () => null })
  app.provide(ssrContextKey, {})
  app.mount({})
  await settle()
  return app._instance.setupState
}

beforeEach(() => {
  vi.resetAllMocks()
  route.query = {}
  api.product.mockResolvedValue(product)
  api.wallet.mockResolvedValue({ available_balance: '200000' })
  api.boosters.mockResolvedValue({ items: [] })
})
afterEach(() => app?.unmount())

describe('商品结算的独立加载与支付条件', () => {
  it('达人列表失败时仍可通过大厅下单，主动指定的人必须重新核对或明确取消', async () => {
    route.query.booster = '71'
    api.boosters.mockRejectedValueOnce(new Error('达人服务离线'))
    const view = await openCheckout()
    view.form.boss_contact = '演示联系方式'
    view.couponReady = true
    expect(view.product.id).toBe(12)
    expect(view.boosterState).toBe('error')
    expect(view.paymentIssue.target).toBe('checkout-booster')
    expect(view.canSubmit).toBe(false)
    await view.submit()
    expect(api.orderProduct).not.toHaveBeenCalled()
    view.form.designated_booster_id = null
    expect(view.canSubmit).toBe(true)
  })

  it('达人列表和个人资料可以就地重试，保留此前指定的达人', async () => {
    route.query.booster = '71'
    api.booster.mockRejectedValueOnce(new Error('网络中断')).mockResolvedValue({
      id: 71, work_status: 'AVAILABLE', services: [{ kind: 'PRODUCT', id: 12 }],
    })
    const view = await openCheckout()
    expect(view.boosterState).toBe('error')
    await view.loadBoosters()
    expect(view.designated.id).toBe(71)
    expect(view.eligible).toHaveLength(1)
    expect(api.product).toHaveBeenCalledTimes(1)
  })

  it('余额无法读取时保留表单，不把未知余额当成零；重试后按真实差额恢复', async () => {
    api.wallet.mockRejectedValueOnce(new Error('网络中断')).mockResolvedValue({ available_balance: '0.00' })
    const view = await openCheckout()
    view.form.boss_contact = '老板联系方式'
    view.couponReady = true
    expect(view.walletState).toBe('error')
    expect(view.balance).toBeNull()
    expect(view.shortfall).toBeNull()
    expect(view.paymentIssue.target).toBe('checkout-wallet-retry')
    await view.loadWallet()
    expect(view.form.boss_contact).toBe('老板联系方式')
    expect(view.balance).toBe(0)
    expect(view.shortfall).toBe(10)
    expect(view.paymentIssue.target).toBe('checkout-recharge')
  })

  it('商品重试只刷新商品；高价规格的数量和必填项都有明确定位', async () => {
    api.product.mockRejectedValueOnce(new Error('商品服务离线'))
    const view = await openCheckout()
    expect(view.product).toBeNull()
    expect(view.productError).toContain('商品服务离线')
    await view.loadProduct()
    expect(api.wallet).toHaveBeenCalledTimes(1)
    expect(view.paymentIssue.target).toBe('checkout-contact')
    view.form.boss_contact = '游戏 ID'
    view.form.quantity = 2
    view.form.sku_id = 2
    expect(view.paymentIssue.target).toBe('checkout-quantity')
    view.form.quantity = 1
    expect(view.paymentIssue.target).toBe('checkout-coupon')
    view.couponReady = true
    expect(view.canSubmit).toBe(true)
  })
})
