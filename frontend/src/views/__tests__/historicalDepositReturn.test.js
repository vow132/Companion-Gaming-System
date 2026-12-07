import { createRenderer, ssrContextKey } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import DepositView from '../DepositView.vue'
const fixture = vi.hoisted(() => ({
  auth: { user: { id: 1, role: 'USER' }, isBooster: false },
  router: { replace: vi.fn() },
  store: { depositOverview: { enabled: true, deposit_balance: 10, available_balance: 20, can_return: true, return_only: true, tiers: [] }, depositOverviewLoading: false,
    fetchDepositOverview: vi.fn(), fetchWallet: vi.fn(), fetchTransactions: vi.fn(), transferToDeposit: vi.fn(), transferFromDeposit: vi.fn() },
}))
vi.mock('@/stores/auth', () => ({ useAuthStore: () => fixture.auth }))
vi.mock('@/stores/wallet', () => ({ useWalletStore: () => fixture.store }))
vi.mock('vue-router', () => ({ useRouter: () => fixture.router }))
let app
function open() {
  const renderer = createRenderer({ createComment: () => ({}), insert() {}, remove() {} })
  app = renderer.createApp({ ...DepositView, render: () => null })
  app.provide(ssrContextKey, {})
  app.mount({})
  return app._instance.setupState
}
beforeEach(() => {
  fixture.store.depositOverview = { enabled: true, deposit_balance: 10, available_balance: 20, can_return: true, return_only: true, tiers: [] }
  fixture.store.fetchDepositOverview.mockReset().mockResolvedValue({ success: true })
  fixture.store.fetchWallet.mockReset().mockResolvedValue({ success: true })
  fixture.store.fetchTransactions.mockReset().mockResolvedValue({ success: true })
  fixture.store.transferToDeposit.mockReset()
  fixture.store.transferFromDeposit.mockReset().mockResolvedValue({ success: true, data: { deposit_balance: 0 } })
  fixture.router.replace.mockClear()
})
afterEach(() => app?.unmount())
describe('historical customer deposits', () => {
  it('never allows a customer to initiate a new deposit even if the global feature is enabled', async () => {
    const view = open()
    view.inForm.amount = '5'
    await view.submitIn()
    expect(fixture.store.transferToDeposit).not.toHaveBeenCalled()
    expect(view.inMessage.text).toContain('只能退回')
  })
  it('returns the whole historical balance and exits to the wallet before overview becomes forbidden', async () => {
    const view = open()
    view.outForm.amount = '10'
    await view.submitOut()
    expect(fixture.store.transferFromDeposit).toHaveBeenCalledWith(10)
    expect(fixture.router.replace).toHaveBeenCalledWith({ name: 'wallet' })
    expect(fixture.store.fetchDepositOverview).toHaveBeenCalledOnce()
  })
  it('keeps server cooling and reserve restrictions instead of bypassing them for legacy funds', async () => {
    fixture.store.depositOverview.can_return = false
    fixture.store.depositOverview.return_block_reason = '仍有资金预留'
    const view = open()
    view.outForm.amount = '10'
    await view.submitOut()
    expect(fixture.store.transferFromDeposit).not.toHaveBeenCalled()
    expect(view.outMessage.text).toBe('仍有资金预留')
  })
})
