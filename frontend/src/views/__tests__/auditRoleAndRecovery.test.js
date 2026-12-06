import { createRenderer, ssrContextKey } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import BossMeView from '../boss/BossMeView.vue'
import BossBoostersView from '../boss/BossBoostersView.vue'
import { errorText } from '@/api/boss'

const fixtures = vi.hoisted(() => ({
  auth: { isAdmin: false, isBooster: false, canPublish: true, accessToken: 'test', user: { id: 1, role: 'USER', username: '测试' }, signOut: vi.fn() },
  route: { query: { product: '7', q: '' } },
  router: { replace: vi.fn(), push: vi.fn() },
  wallet: vi.fn(),
}))
vi.mock('@/stores/auth', () => ({ useAuthStore: () => fixtures.auth }))
vi.mock('vue-router', () => ({ useRouter: () => fixtures.router, useRoute: () => fixtures.route }))
vi.mock('@/api/boss', async importOriginal => ({ ...await importOriginal(), bossApi: {
  wallet: fixtures.wallet,
  myOrders: vi.fn().mockResolvedValue({ total: 0, items: [], pages: 1 }),
  boosterApplication: vi.fn().mockResolvedValue(null),
  categories: vi.fn().mockResolvedValue([]),
  product: vi.fn().mockResolvedValue({ title: '测试服务' }),
  boosters: vi.fn().mockResolvedValue({ total: 0, items: [], pages: 1 }),
} }))
vi.mock('@/utils/api', () => ({ default: {} }))

let apps = []
function open(component) {
  const renderer = createRenderer({ createComment: () => ({}), insert() {}, remove() {} })
  const app = renderer.createApp({ ...component, render: () => null })
  app.provide(ssrContextKey, {})
  app.mount({})
  apps.push(app)
  return app._instance.setupState
}
beforeEach(() => {
  fixtures.auth.isAdmin = false
  fixtures.auth.isBooster = false
  fixtures.router.replace.mockClear()
  fixtures.wallet.mockReset().mockResolvedValue({ available_balance: '12.00' })
})
afterEach(() => { apps.forEach(app => app.unmount()); apps = [] })

describe('audit role and failure recovery', () => {
  it('keeps an unreadable wallet unknown and allows a successful retry', async () => {
    fixtures.wallet.mockRejectedValue(new Error('offline'))
    const view = open(BossMeView)
    await view.loadWallet()
    expect(view.wallet).toBeNull()
    expect(view.walletError).toContain('读取失败')
    fixtures.wallet.mockResolvedValue({ available_balance: '42.00' })
    await view.loadWallet()
    expect(view.wallet.available_balance).toBe('42.00')
    expect(view.walletError).toBe('')
  })
  it('offers administrators their management entry without a booster application', () => {
    fixtures.auth.isAdmin = true
    const keys = open(BossMeView).links.map(link => link.key)
    expect(keys).toContain('admin')
    expect(keys).not.toContain('apply')
    expect(keys).not.toContain('deposit')
  })
  it('offers boosters claims, service cards and deposit while customers cannot enter deposit', () => {
    expect(open(BossMeView).links.map(link => link.key)).not.toContain('deposit')
    fixtures.auth.isBooster = true
    expect(open(BossMeView).links.map(link => link.key)).toEqual(expect.arrayContaining(['claims', 'services', 'deposit']))
  })
  it('writes submitted search and the visible product filter to the URL and clears both product/category constraints together', async () => {
    const view = open(BossBoostersView)
    view.q = '  达人  '
    await view.search()
    expect(fixtures.router.replace).toHaveBeenLastCalledWith(expect.objectContaining({ query: expect.objectContaining({ product: '7', q: '达人' }) }))
    view.selectCategory(3)
    expect(view.productId).toBe('')
    expect(fixtures.router.replace).toHaveBeenLastCalledWith(expect.objectContaining({ query: expect.objectContaining({ category: 3, product: undefined }) }))
  })
  it('reads normalized API errors and preserves structured backend detail', () => {
    expect(errorText({ status: 403, message: '没有权限' })).toBe('没有权限')
    expect(errorText({ original: { response: { data: { detail: '余额不足' } } } })).toBe('余额不足')
  })
})
