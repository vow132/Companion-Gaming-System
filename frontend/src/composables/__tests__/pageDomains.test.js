import { createRenderer, defineComponent, h, nextTick, reactive, ssrContextKey } from 'vue'
import { createPinia } from 'pinia'
import * as Vue from 'vue'
import { readFileSync } from 'node:fs'
import { compileScript, compileTemplate, parse } from '@vue/compiler-sfc'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const fixture = vi.hoisted(() => ({ auth: null, orders: null, wallet: null, afterSales: null, chat: null, site: null, games: null, route: null, router: null, withdrawal: null, users: null, payout: null, serviceFee: null, notifications: null, api: { get: vi.fn(), post: vi.fn(), put: vi.fn() } }))
vi.mock('vue-router', () => ({ useRoute: () => fixture.route, useRouter: () => fixture.router }))
vi.mock('@/utils/api', () => ({ default: fixture.api }))
vi.mock('@/stores/auth', () => ({ useAuthStore: () => fixture.auth }))
vi.mock('@/stores/orders', () => ({ useOrdersStore: () => fixture.orders }))
vi.mock('@/stores/chat', () => ({ useChatStore: () => fixture.chat }))
vi.mock('@/stores/site', () => ({ useSiteStore: () => fixture.site }))
vi.mock('@/stores/blacklist', () => ({ useBlacklistStore: () => ({ isBlocked: () => false }) }))
vi.mock('@/stores/notifications', () => ({ useNotificationsStore: () => fixture.notifications }))
vi.mock('@/stores/withdrawalSettings', () => ({ useWithdrawalSettingsStore: () => fixture.withdrawal }))
vi.mock('@/stores/games', async (original) => ({ ...await original(), useGamesStore: () => fixture.games }))
vi.mock('@/stores/serviceFee', () => ({ useServiceFeeStore: () => fixture.serviceFee }))
vi.mock('@/stores/adminUsers', () => ({ useAdminUsersStore: () => fixture.users }))
vi.mock('@/stores/withdrawalPayout', async (original) => ({ ...await original(), useWithdrawalPayoutStore: () => fixture.payout }))
vi.mock('@/stores/afterSales', async (original) => ({ ...await original(), useAfterSalesStore: () => fixture.afterSales }))
vi.mock('@/stores/wallet', async (original) => ({ ...await original(), useWalletStore: () => fixture.wallet }))

import { useWalletPage } from '../wallet/useWalletPage'
import { useOrderHallPage } from '../hall/useOrderHallPage'
import { useOrderCenterPage } from '../orders/useOrderCenterPage'
import { useOrderDetailPage } from '../orderDetail/useOrderDetailPage'
import { useAdminPage } from '../admin/useAdminPage'
import WalletView from '../../views/WalletView.vue'
import OrderHallView from '../../views/OrderHallView.vue'
import OrderList from '../../views/OrderList.vue'
import OrderDetail from '../../views/OrderDetail.vue'
import AdminView from '../../views/AdminView.vue'
import OrderHallCard from '../../components/order/OrderHallCard.vue'
import PublishedOrderCard from '../../components/order/PublishedOrderCard.vue'

let mounted = []
let errors = []
let storage
const ok = () => vi.fn().mockResolvedValue({ success: true, data: {} })
const listeners = new Map()
const eventTarget = () => ({
  addEventListener: vi.fn((name, fn) => { const set = listeners.get(name) || new Set(); set.add(fn); listeners.set(name, set) }),
  removeEventListener: vi.fn((name, fn) => listeners.get(name)?.delete(fn)),
})
const orderFor = (id = 1) => ({ id: Number(id), user_id: 1, booster_id: 2, game_name: '王者荣耀', title: '上分', status: 'COMPLETED', claim_status: 'OPEN', max_claims: 2, claimed_count: 1, price: '100', claims: [], attachments: [], cancel_requests: [] })

function mountController(factory) {
  let controller
  const renderer = createRenderer({ createComment: () => ({}), insert() {}, remove() {} })
  const app = renderer.createApp(defineComponent({ setup() { controller = factory(); return () => null } }))
  app.config.errorHandler = (error) => errors.push(error)
  app.mount({})
  mounted.push(app)
  return controller
}
async function settle() { for (let i = 0; i < 12; i++) await Promise.resolve(); await nextTick() }

// Vitest loads SFCs through the server transform. Attach the client template
// compiled from the same saved SFC so this renderer exercises shipped bindings.
function attachClientTemplate(component, relativePath) {
  const filename = new URL(relativePath, import.meta.url)
  const { descriptor } = parse(readFileSync(filename, 'utf8'), { filename: filename.pathname })
  const script = compileScript(descriptor, { id: relativePath })
  const template = compileTemplate({ source: descriptor.template.content, filename: filename.pathname, id: relativePath, compilerOptions: { bindingMetadata: script.bindings } })
  expect(template.errors).toEqual([])
  const code = template.code.replace(/import \{([^}]+)\} from "vue"/g, (_, bindings) => `const {${bindings.replace(/\bas\b/g, ':')}} = Vue`)
    .replace('export function render', 'function render')
  component.render = new Function('Vue', `${code}; return render`)(Vue)
}
function mountView(component, props = {}) {
  attachClientTemplate(component, `../../views/${component.__name}.vue`)
  attachClientTemplate(OrderHallCard, '../../components/order/OrderHallCard.vue')
  attachClientTemplate(PublishedOrderCard, '../../components/order/PublishedOrderCard.vue')
  const root = { type: 'root', children: [], props: {} }
  const node = (type, text = '') => ({ type, tagName: type.toUpperCase(), text, children: [], props: {}, value: '', options: [],
    addEventListener() {}, removeEventListener() {}, setAttribute() {}, removeAttribute() {},
    style: { setProperty() {} }, classList: { add() {}, remove() {} },
  })
  const body = node('body')
  const renderer = createRenderer({
    createElement: node, createText: text => node('text', text), createComment: text => node('comment', text),
    setText: (target, text) => { target.text = text }, setElementText: (target, text) => { target.text = text; target.children = [] },
    patchProp: (target, key, previous, value) => { target.props[key] = value },
    insert(target, parent, anchor) {
      if (target.parent) target.parent.children = target.parent.children.filter(child => child !== target)
      target.parent = parent
      const index = parent.children.indexOf(anchor)
      if (index < 0) parent.children.push(target)
      else parent.children.splice(index, 0, target)
    },
    remove(target) { if (target.parent) target.parent.children = target.parent.children.filter(child => child !== target) },
    parentNode: target => target.parent,
    nextSibling(target) { return target.parent?.children[target.parent.children.indexOf(target) + 1] || null },
    querySelector: selector => selector === 'body' ? body : null,
  })
  const app = renderer.createApp(component, props)
  app.use(createPinia())
  app.provide(ssrContextKey, {})
  app.component('RouterLink', { props: ['to'], setup: (props, { slots }) => () => h('a', { to: props.to }, slots.default?.()) })
  app.config.errorHandler = error => errors.push(error)
  app.config.warnHandler = warning => { if (warning.includes('not defined on instance')) errors.push(new Error(warning)) }
  app.mount(root)
  mounted.push(app)
  const walk = (target, matches = []) => { matches.push(target); for (const child of target.children || []) walk(child, matches); return matches }
  return { state: app._instance.setupState, nodes: () => walk(root), text: () => walk(root).filter(n => n.type !== 'comment').map(n => n.text).join(' ') }
}

beforeEach(() => {
  vi.useFakeTimers()
  errors = []
  listeners.clear()
  storage = new Map()
  vi.stubGlobal('localStorage', { getItem: (key) => storage.get(key) || null, setItem: (key, value) => storage.set(key, String(value)), removeItem: (key) => storage.delete(key) })
  vi.stubGlobal('document', { ...eventTarget(), hidden: false, visibilityState: 'visible', body: { style: {} }, documentElement: { clientHeight: 900 }, querySelector: () => null, querySelectorAll: () => [] })
  vi.stubGlobal('window', { ...eventTarget(), setTimeout, clearTimeout, setInterval, clearInterval, innerWidth: 1280, innerHeight: 900, scrollTo: vi.fn(), location: { pathname: '/', origin: 'http://localhost' } })
  fixture.route = reactive({ query: {} })
  fixture.router = { replace: vi.fn().mockResolvedValue(undefined), push: vi.fn().mockResolvedValue(undefined) }
  fixture.auth = reactive({ user: { id: 1, role: 'USER' }, isAdmin: false, isBooster: false, isBoss: true, isAuthenticated: true, canPublish: true, canAccept: false, getSessionContext: () => ({ id: 1 }), isCurrentSession: () => true })
  fixture.orders = reactive({ orders: [], claims: [], currentOrder: null, myClaims: [], myClaimsPagination: { page: 1, pages: 1 }, pagination: { page: 1, pages: 1 }, filters: {}, hallStats: {}, myClaimsLoading: false, loading: false, error: '', myClaimsError: '',
    hasOrdersForContext: () => false, hasMyClaimsCache: () => false, primeOrderDetail: () => false,
    setPage: vi.fn((page) => { fixture.orders.pagination.page = page }), setFilters: vi.fn((filters) => { fixture.orders.filters = filters }), setOrdersContext: vi.fn(),
    clearCurrentOrder: vi.fn(() => { fixture.orders.currentOrder = null }),
    fetchOrder: vi.fn(async (id) => { fixture.orders.currentOrder = orderFor(id); return { success: true, data: fixture.orders.currentOrder } }),
    fetchMyClaims: ok(), fetchClaims: ok(), fetchCancelRequests: ok(), createCancelRequest: ok(), decideCancelRequest: ok(), refreshOrdersContext: ok(), reviewClaim: ok(), confirmOrder: ok(), applyOrderStateChange: vi.fn(),
    fetchHallDigest: vi.fn().mockResolvedValue({ success: true, data: { count: 0, max_updated_at: null, earliest_deadline: null, stats_included: true } }),
  })
  fixture.wallet = reactive({ wallet: { available_balance: '200', deposit_balance: '10' }, walletLoading: false, walletError: '', depositOverview: { enabled: true, deposit_balance: 10, available_balance: 200, can_return: true, return_only: false }, rechargeConfig: { enabled: true, min_amount: '1', pay_methods: [{ type: 'alipay', name: '支付宝' }] }, transactions: [], myWithdrawals: [], myRecharges: [], transactionsPagination: { page: 1, pages: 1 }, myWithdrawalsPagination: { page: 1, pages: 1 }, myRechargesPagination: { page: 1, pages: 1 }, adminWithdrawals: [], adminWithdrawalsPagination: { page: 1, pages: 1 }, quota: {},
    fetchWallet: ok(), fetchTransactions: ok(), fetchMyWithdrawals: ok(), fetchMyRecharges: ok(), fetchQuota: ok(), fetchRechargeConfig: ok(), createRecharge: ok(), fetchDepositOverview: ok(), transferToDeposit: ok(), transferFromDeposit: ok(), fetchAdminWithdrawals: ok(), createWithdrawal: ok(), reviewWithdrawal: ok(), markPaid: ok(), assignOrder: ok(),
  })
  fixture.afterSales = reactive({ myAfterSales: [], adminAfterSalesPagination: { page: 1, pages: 1 }, hasPendingBoosterAfterSale: false, fetchMyAfterSales: ok(), fetchAdminAfterSales: ok(), reviewAfterSale: ok() })
  fixture.chat = reactive({ conversations: [], socketStatus: 'connected', lastOrderStateChange: null, fetchConversations: ok(), fetchUnreadSummary: ok(), getOrderUnreadCount: () => 0 })
  fixture.site = reactive({ settings: {}, fetchSettings: ok() })
  fixture.games = reactive({ adminGames: [], adminPagination: { page: 1, pages: 1 }, fetchAdminGames: ok() })
  fixture.withdrawal = { isChannelEnabled: () => true, fetchChannels: ok() }
  fixture.users = { fetchUsers: ok() }
  fixture.payout = { createBatch: ok() }
  fixture.serviceFee = { fetchSettings: ok() }
  fixture.notifications = reactive({ newOrderNotificationVersion: 0 })
  fixture.api.get.mockReset().mockImplementation(async (url) => ({ data: url.endsWith('/reviews') ? { items: [] } : { items: [], total: 0, recovery_due: 0 } }))
  fixture.api.post.mockReset().mockResolvedValue({ data: {} })
  fixture.api.put.mockReset().mockResolvedValue({ data: {} })
})
afterEach(async () => {
  for (const app of mounted) app.unmount()
  mounted = []
  await settle()
  expect(errors.map(e => e.message), errors.map(e => e.stack || e.message).join('\n')).toEqual([])
  expect(vi.getTimerCount()).toBe(0)
  expect([...listeners.values()].reduce((n, set) => n + set.size, 0)).toBe(0)
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('composed page domains execute during real Vue setup', () => {
  it.each(['USER', 'BOOSTER', 'ADMIN'])('mounts all five controllers and cleans up timers/listeners for %s', async (role) => {
    fixture.auth.user.role = role
    fixture.auth.user.admin_role = role === 'ADMIN' ? 'SUPER_ADMIN' : null
    fixture.auth.isAdmin = role === 'ADMIN'
    fixture.auth.isBooster = role === 'BOOSTER'
    fixture.auth.isBoss = role === 'USER'
    mountController(useWalletPage)
    mountController(useOrderHallPage)
    mountController(useOrderCenterPage)
    mountController(() => useOrderDetailPage(reactive({ id: '1' })))
    mountController(useAdminPage)
    await settle()
    expect(errors).toEqual([])
  })

  it('preserves the historical-customer return entry and blocks deposit transfers even with an enabled cached overview', async () => {
    const wallet = mountController(useWalletPage)
    expect(wallet.canReturnHistoricalDeposit.value).toBe(true)
    wallet.depositForm.value.amount = '5'
    await wallet.submitDepositTransfer()
    expect(fixture.wallet.transferToDeposit).not.toHaveBeenCalled()
    expect(wallet.depositError.value).toContain('只能退回')
    expect(fixture.wallet.fetchDepositOverview).not.toHaveBeenCalled()
    fixture.wallet.wallet.deposit_balance = '0'
    expect(wallet.canReturnHistoricalDeposit.value).toBe(false)
  })

  it('restores tab/filter context and applies a claim search through the actual domain', async () => {
    fixture.auth.isBooster = true
    storage.set('gb.orders.lastTab', 'claims')
    fixture.route.query = { claim_status: 'AFTER_SALE', claim_q: '订单1', claim_boss: '老板2', page: '2' }
    const center = mountController(useOrderCenterPage)
    await settle()
    expect(center.activeTab.value).toBe('claims')
    expect(fixture.orders.fetchMyClaims).toHaveBeenCalledWith('AFTER_SALE', 2, 20, '订单1', '老板2')
    center.switchTab('published')
    await settle()
    expect(storage.get('gb.orders.lastTab')).toBe('published')
    expect(fixture.orders.setOrdersContext).toHaveBeenCalledWith('minePublished', expect.any(Object))
  })

  it('keeps detail load sequencing when a previous route response completes late', async () => {
    let resolveOld
    fixture.orders.fetchOrder.mockImplementationOnce(() => new Promise(resolve => { resolveOld = resolve }))
    const props = reactive({ id: '1' })
    const detail = mountController(() => useOrderDetailPage(props))
    expect(detail.detailLoading.value).toBe(true)
    props.id = '2'
    await settle()
    expect(detail.order.value.id).toBe(2)
    expect(detail.detailLoading.value).toBe(false)
    resolveOld({ success: true, data: orderFor(1) })
    await settle()
    expect(detail.order.value.id).toBe(2)
    expect(detail.detailLoading.value).toBe(false)
    expect(fixture.orders.fetchClaims).toHaveBeenCalledWith('2')
    expect(fixture.orders.fetchClaims).not.toHaveBeenCalledWith('1')
  })

  it('updates the digest backoff shared between polling domains without treating 429 as a missing endpoint', async () => {
    const hall = mountController(useOrderHallPage)
    await settle()
    fixture.orders.fetchHallDigest.mockResolvedValueOnce({ success: false, status: 429, retryAfter: 5 })
    await hall.requestHallDigest({ includeStats: false })
    expect(hall.hallDigestRetryAt).toBe(Date.now() + 5000)
    expect(hall.hallDigestUnavailable).toBe(false)
    fixture.orders.refreshOrdersContext.mockClear()
    await hall.silentRefresh()
    expect(fixture.orders.refreshOrdersContext).not.toHaveBeenCalled()
    hall.hallDigestRetryAt = 0
    fixture.orders.fetchHallDigest.mockResolvedValueOnce({ success: true, data: { count: 1 } })
    await hall.requestHallDigest()
    expect(hall.hallDigestRetryAt).toBe(0)
  })

  it('renders the real boss wallet template without withdrawal controls and routes historical returns', async () => {
    const view = mountView(WalletView)
    await settle()
    expect(view.text()).toContain('退回历史保证金')
    expect(view.text()).toContain('快捷充值')
    expect(view.text()).toContain('我的优惠券')
    expect(view.text()).not.toContain('转入保证金')
    expect(view.text()).not.toContain('申请提现')
    const link = view.nodes().find(n => n.type === 'a' && n.props.to?.name === 'deposit')
    expect(link).toBeDefined()
    const withdraw = view.nodes().find(n => n.type === 'button' && n.text.trim() === '提现')
    expect(withdraw).toBeUndefined()
  })

  it('renders the booster wallet template and focuses the withdrawal form', async () => {
    fixture.auth.user.role = 'BOOSTER'
    fixture.auth.isBooster = true
    fixture.auth.isBoss = false
    const view = mountView(WalletView)
    await settle()
    const withdraw = view.nodes().find(n => n.type === 'button' && n.text.trim() === '提现')
    expect(withdraw?.props.onClick).toBeTypeOf('function')
    view.state.withdrawSectionRef = { scrollIntoView: vi.fn() }
    withdraw.props.onClick()
    expect(view.state.withdrawHighlighted).toBe(true)
    await vi.advanceTimersByTimeAsync(1800)
    expect(view.state.withdrawHighlighted).toBe(false)
  })

  it('renders hall and published cards through their provided domain context', async () => {
    fixture.orders.orders = [{ ...orderFor(), status: 'PENDING', claimed_count: 0 }]
    const hall = mountView(OrderHallView)
    await settle()
    expect(hall.text()).toContain('上分')
    const hallCard = hall.nodes().find(n => n.type === 'article' && n.props?.onClick)
    expect(hallCard).toBeDefined()
    hallCard.props.onClick()
    expect(fixture.router.push).toHaveBeenCalledWith(expect.objectContaining({ name: 'order-detail', params: { id: 1 } }))
    const center = mountView(OrderList)
    await settle()
    expect(center.text()).toContain('上分')
    expect(errors).toEqual([])
  })

  it('renders the real detail and admin shells with bound modal/role state', async () => {
    const detail = mountView(OrderDetail, { id: '1' })
    await settle()
    expect(detail.text()).toContain('上分')
    fixture.auth.user.role = 'ADMIN'
    fixture.auth.user.admin_role = 'SUPER_ADMIN'
    fixture.auth.isAdmin = true
    fixture.route.query.tab = 'dashboard'
    const admin = mountView(AdminView)
    await settle()
    expect(admin.text()).toContain('运营')
    expect(errors).toEqual([])
  })

  it('validates and submits admin actions in the right domain and cleans up the paid selection', async () => {
    fixture.auth.isAdmin = true
    fixture.auth.user.admin_role = 'SUPER_ADMIN'
    const admin = mountController(useAdminPage)
    admin.openAssignModal({ id: 11, game_name: '王者荣耀' })
    await admin.submitModal()
    expect(admin.modal.value.error).toContain('有效的打手')
    expect(fixture.wallet.assignOrder).not.toHaveBeenCalled()
    admin.modal.value.booster_id = '2'
    await admin.submitModal()
    expect(fixture.wallet.assignOrder).toHaveBeenCalledWith(11, 2, '')
    expect(admin.modal.value).toBe(null)

    admin.selectedWithdrawalIds.value = [15]
    admin.selectedWithdrawalAmounts.value = { 15: 95 }
    admin.openMarkPaidModal({ id: 15, amount: '100', net_amount: '95' })
    expect(admin.modal.value.amount).toBe('95')
    admin.modal.value.payment_reference = ' reference '
    const paymentState = admin.modal.value
    fixture.wallet.markPaid.mockResolvedValueOnce({ success: false, error: '网络失败，请重试' })
    await admin.submitModal()
    expect(admin.selectedWithdrawalIds.value).toEqual([15])
    const paymentRequestKey = paymentState.requestKey
    expect(paymentRequestKey).toEqual(expect.any(String))
    await admin.submitModal()
    expect(fixture.wallet.markPaid).toHaveBeenNthCalledWith(1, 15, 'reference', paymentRequestKey)
    expect(fixture.wallet.markPaid).toHaveBeenNthCalledWith(2, 15, 'reference', paymentRequestKey)
    expect(admin.selectedWithdrawalIds.value).toEqual([])
    expect(admin.selectedWithdrawalTotal.value).toBe(0)

    admin.openAfterSaleApproveModal({ id: 18, amount: '100' })
    admin.modal.value.amount = '101'
    await admin.submitModal()
    expect(admin.modal.value.error).toContain('不超过申请金额')
    expect(fixture.afterSales.reviewAfterSale).not.toHaveBeenCalled()
    admin.modal.value.amount = '50'
    await admin.submitModal()
    expect(fixture.afterSales.reviewAfterSale).toHaveBeenCalledWith(18, { action: 'approve', reason: '', amount: 50 })
    admin.openAfterSaleCloseModal({ id: 19, amount: '0' })
    await admin.submitModal()
    expect(admin.modal.value.error).toBe('请填写取消原因')
    admin.modal.value.reason = ' 已处理 '
    await admin.submitModal()
    expect(fixture.afterSales.reviewAfterSale).toHaveBeenLastCalledWith(19, { action: 'close', reason: '已处理' })
  })

  it('restores admin submission state after an unexpected transport rejection', async () => {
    const admin = mountController(useAdminPage)
    admin.openAssignModal({ id: 11 })
    admin.modal.value.booster_id = '2'
    const state = admin.modal.value
    fixture.wallet.assignOrder.mockRejectedValueOnce(new Error('网络断开'))
    await admin.submitModal()
    expect(state.submitting).toBe(false)
    expect(state.error).toBe('网络断开')
    expect(admin.modal.value).toBe(state)
  })

  it('keeps admin role permissions and does not resolve a forbidden funds deep link for an operator', async () => {
    fixture.auth.isAdmin = true
    fixture.auth.user.admin_role = 'OPERATOR'
    fixture.route.query.tab = 'withdrawals'
    const admin = mountController(useAdminPage)
    await settle()
    expect(admin.canDispatch.value).toBe(true)
    expect(admin.canManageFunds.value).toBe(false)
    expect(admin.activeTab.value).not.toBe('withdrawals')
    expect(fixture.wallet.fetchAdminWithdrawals).not.toHaveBeenCalled()
  })

  it('uses the settlement domain to choose a booster review target without calling owner-only claim endpoints', async () => {
    fixture.auth.user.id = 2
    fixture.auth.isBooster = true
    const detail = mountController(() => useOrderDetailPage(reactive({ id: '1' })))
    await settle()
    expect(fixture.orders.fetchClaims).not.toHaveBeenCalled()
    expect(detail.reviewTargets.value).toEqual([{ id: 1, name: '老板' }])
    detail.reviewForm.value.content = '沟通顺畅'
    await detail.submitReview()
    expect(fixture.api.post).toHaveBeenCalledWith('/orders/1/reviews', { rating: 5, content: '沟通顺畅', target_id: 1 })
  })

  it('keeps claim-level cancellation state and reloads negotiation records after a request', async () => {
    fixture.orders.fetchOrder.mockImplementation(async (id) => {
      fixture.orders.currentOrder = { ...orderFor(id), status: 'LOCKED' }
      return { success: true }
    })
    fixture.orders.claims = [{ id: 31, order_id: 1, booster_id: 2, status: 'CLAIMED', booster_compensation_available: 50 }]
    const detail = mountController(() => useOrderDetailPage(reactive({ id: '1' })))
    await settle()
    expect(detail.canInitiateCancelRequest.value).toBe(true)
    detail.openCancelRequestModal()
    expect(detail.cancelRequestForm.value.claim_id).toBe(31)
    detail.cancelRequestForm.value.reason = '服务时间不匹配'
    detail.cancelRequestForm.value.compensation_amount = '10'
    await detail.submitCancelRequest()
    expect(fixture.orders.createCancelRequest).toHaveBeenCalledWith(1, { claim_id: 31, reason: '服务时间不匹配', compensation_amount: 10 })
    expect(detail.cancelRequestModalOpen.value).toBe(false)
    fixture.orders.cancelRequests = [{ id: 8, claim_id: 31, status: 'PENDING', requester_id: 1, recipient_id: 2 }]
    expect(detail.canInitiateCancelRequest.value).toBe(false)
    expect(detail.claimRowStatusMeta(fixture.orders.claims[0]).label).toBe('申请取消中')
  })

  it('submits withdrawal fees and recharge state across their ledger and form domains', async () => {
    fixture.wallet.quota = { available: true, withdrawal_fee_rate: 5 }
    const wallet = mountController(useWalletPage)
    await settle()
    wallet.withdrawForm.value = { amount: '100', channel: 'ALIPAY', account_name: ' 姓名 ', account_no: ' 账号 ' }
    await wallet.submitWithdrawal()
    expect(fixture.wallet.createWithdrawal).toHaveBeenCalledWith({ amount: 100, channel: 'ALIPAY', account_name: '姓名', account_no: '账号' })
    expect(wallet.withdrawMessage.value.text).toContain('预计到账 ¥95')
    expect(wallet.withdrawForm.value.amount).toBe('')
    wallet.openRecharge()
    expect(wallet.rechargeForm.value.paymentMethod).toBe('alipay')
    wallet.rechargeForm.value.amount = '20'
    await wallet.submitRecharge()
    expect(fixture.wallet.createRecharge).toHaveBeenCalledWith(20, 'alipay')
    expect(wallet.showRechargeModal.value).toBe(false)
  })
})
