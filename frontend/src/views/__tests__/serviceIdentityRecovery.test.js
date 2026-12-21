import { createRenderer, h, nextTick, reactive, ssrContextKey } from 'vue'
import { createPinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ServiceDetailView from '../ServiceDetailView.vue'
import { useServicesStore } from '@/stores/services'
import { clearPrivateSession, privateStoreIsolation } from '@/utils/privateSession'
import { saveOrderMemory, setOrderMemoryEnabled } from '@/utils/orderMemory'

const fixture = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), auth: null, query: {}, navigate: vi.fn() }))
vi.mock('@/utils/api', () => ({ default: { get: fixture.get, post: fixture.post } }))
vi.mock('@/stores/auth', () => ({ useAuthStore: () => fixture.auth }))
vi.mock('@/stores/games', () => ({ useGamesStore: () => ({ ensureCatalog: async () => {}, getGameById: () => null }) }))
vi.mock('vue-router', () => ({ useRoute: () => ({ query: fixture.query }), useRouter: () => ({ push: fixture.navigate }) }))

const service = { id: 71, booster_id: 3, title: '公开服务', game_id: null, price_per_hour: '10.00', price_unit: 'HOUR' }
const apps = []
let props
function open() {
  props = reactive({ id: 71 })
  const pinia = createPinia().use(privateStoreIsolation)
  const component = { ...ServiceDetailView, render: () => null }
  const app = createRenderer({ createComment: () => ({}), insert() {}, remove() {}, parentNode: () => ({}), nextSibling: () => null })
    .createApp({ setup: () => () => h(component, { id: props.id }) })
  app.use(pinia)
  app.provide(ssrContextKey, {})
  app.mount({})
  apps.push(app)
  const view = app._instance.subTree.component.setupState
  // CouponPicker is not mounted by this fixture; replay its parent's ready callback explicitly.
  const onCouponReady = ready => { view.couponReady = ready }
  return { view, services: useServicesStore(pinia), onCouponReady }
}
beforeEach(() => {
  fixture.auth = reactive({ user: { id: 1 }, sessionGeneration: 1, isAuthenticated: true, isAdmin: false })
  fixture.auth.getSessionContext = () => ({ userId: fixture.auth.user?.id, generation: fixture.auth.sessionGeneration })
  fixture.auth.isCurrentSession = context => context.userId === fixture.auth.user?.id && context.generation === fixture.auth.sessionGeneration
  fixture.get.mockReset().mockResolvedValue({ data: service })
  fixture.post.mockReset().mockResolvedValue({ data: { id: 91 } })
  fixture.navigate.mockReset()
  fixture.query = {}
  const stored = new Map()
  vi.stubGlobal('localStorage', { getItem: key => stored.get(key) || null, setItem: (key, value) => stored.set(key, value), removeItem: key => stored.delete(key) })
  vi.stubGlobal('sessionStorage', { getItem: key => stored.get(key) || null, setItem: (key, value) => stored.set(key, value), removeItem: key => stored.delete(key) })
})
afterEach(() => { apps.splice(0).forEach(app => app.unmount()); vi.unstubAllGlobals() })
function switchAccount(id) {
  clearPrivateSession()
  fixture.auth.user = { id }
  fixture.auth.sessionGeneration += 1
}

describe('public service after a private session changes', () => {
  it('keeps the draft and source when the same account receives a fresh user snapshot', async () => {
    const { view, onCouponReady } = open()
    await vi.waitFor(() => expect(view.service?.id).toBe(71))
    onCouponReady(true)
    Object.assign(view.orderForm, { server: '当前区服', notes: '未提交说明', game_account: '当前账号', game_password: '当前密码' })
    view.sourceOrderId = 91
    fixture.get.mockClear()
    fixture.auth.user = { id: 1, username: '更新后的资料' }
    await nextTick()
    await nextTick()
    expect(view.orderForm).toMatchObject({ server: '当前区服', notes: '未提交说明', game_account: '当前账号', game_password: '当前密码' })
    expect(view.sourceOrderId).toBe(91)
    expect(view.couponReady).toBe(true)
    expect(fixture.get).not.toHaveBeenCalled()
    expect(fixture.post).not.toHaveBeenCalled()
  })
  it('reloads the public service after the real cache reset and lets B deliberately order with B memory', async () => {
    const { view, services, onCouponReady } = open()
    await vi.waitFor(() => expect(view.service?.id).toBe(71))
    onCouponReady(true)
    Object.assign(view.orderForm, { server: 'A区服', notes: 'A私有说明', game_account: 'A账号', game_password: 'A密码' })
    setOrderMemoryEnabled(2, true)
    saveOrderMemory(2, { server: 'B区服' })
    switchAccount(2)
    expect(services.currentService).toBeNull()
    await vi.waitFor(() => expect(view.service?.id).toBe(71))
    expect(view.orderForm).toMatchObject({ server: 'B区服', notes: '', game_account: '', game_password: '' })
    expect(view.couponReady).toBe(false)
    await view.handleOrder()
    expect(fixture.post).not.toHaveBeenCalled()
    expect(fixture.navigate).not.toHaveBeenCalled()
    onCouponReady(true)
    await view.handleOrder()
    expect(fixture.post).toHaveBeenCalledWith('/services/71/order', expect.objectContaining({ server: 'B区服', notes: '', game_account: '', game_password: '', source_order_id: null }))
    expect(fixture.navigate).toHaveBeenCalledWith({ name: 'order-detail', params: { id: 91 } })
  })
  it('ignores an A detail request that returns after B has loaded the current service', async () => {
    let finishA
    fixture.get.mockImplementationOnce(() => new Promise(resolve => { finishA = resolve }))
    const { view } = open()
    switchAccount(2)
    await vi.waitFor(() => expect(view.service?.id).toBe(71))
    finishA({ data: { ...service, title: 'A旧详情', price_per_hour: '99.00' } })
    await nextTick()
    await nextTick()
    expect(view.service.title).toBe('公开服务')
    expect(view.payable).toBe(10)
    expect(fixture.post).not.toHaveBeenCalled()
  })
  it('loads a changed service id and discards the previous service response', async () => {
    let finishOld
    fixture.get.mockImplementationOnce(() => new Promise(resolve => { finishOld = resolve }))
    fixture.get.mockResolvedValueOnce({ data: { ...service, id: 72, title: '当前服务', price_per_hour: '12.00' } })
    const { view } = open()
    props.id = 72
    await vi.waitFor(() => expect(view.service?.id).toBe(72))
    finishOld({ data: { ...service, title: '旧服务' } })
    await nextTick()
    await nextTick()
    expect(view.service.title).toBe('当前服务')
    expect(view.payable).toBe(12)
    expect(fixture.post).not.toHaveBeenCalled()
  })
})
