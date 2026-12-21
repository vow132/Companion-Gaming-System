import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, disposePinia, setActivePinia } from 'pinia'
import { computed, ref } from 'vue'

const apiGet = vi.fn()
vi.mock('@/utils/api', () => ({ default: { get: (...args) => apiGet(...args), put: vi.fn(), post: vi.fn() } }))
vi.mock('@/utils/newOrderChime', () => ({ playNewOrderOnceForOrders: vi.fn() }))
vi.mock('@/utils/orderFlowTiming', () => ({ measureOrderFlowStage: (_flow, _stage, action) => action() }))
import { useOrdersStore } from '@/stores/orders'
import { attachPageDomain } from '@/composables/shared/pageDomains'
import { useHallDigest } from '@/composables/hall/useHallDigest'
import { useHallSynchronization } from '@/composables/hall/useHallSynchronization'

const storage = new Map()
globalThis.localStorage = { getItem: (key) => storage.get(key) ?? null, setItem: (key, value) => storage.set(key, value), removeItem: (key) => storage.delete(key) }
let pinia
beforeEach(() => {
  apiGet.mockReset()
  storage.clear()
  pinia = createPinia()
  setActivePinia(pinia)
  vi.stubGlobal('document', { visibilityState: 'visible' })
})
afterEach(() => { disposePinia(pinia); vi.unstubAllGlobals() })

describe('filtered hall reconciles against the global digest', () => {
  it('clears an old list digest and skips both subsequent full fetches for a static filtered hall', async () => {
    const store = useOrdersStore()
    store.setHallDigest({ count: 20, max_updated_at: '2026-12-20T00:00:00Z', earliest_deadline: null })
    const items = Array.from({ length: 5 }, (_, index) => ({ id: index + 1, price: '100' }))
    apiGet.mockImplementation(async (path) => path === '/orders/' ? {
      data: { items, page: 1, page_size: 25, total: 5, pages: 1,
        hall_count: 5, hall_max_updated_at: '2026-12-21T01:00:00Z', hall_earliest_deadline: null, hall_sort_mode: 'NEWEST' },
    } : { status: 200, data: { count: 100, max_updated_at: '2026-12-21T02:00:00Z', earliest_deadline: null,
      hall_sort_mode: 'NEWEST', stats_included: false } })
    const context = {
      ordersStore: store, chatStore: { socketStatus: 'connected' }, siteStore: {}, notificationsStore: {},
      isAuthenticated: ref(true), hallRecentClaimsVisible: ref(false),
      orders: computed(() => store.orders),
      hallRequestOptions: ref({ page: 1, pageSize: 25, slim: true, hallFilters: { price_min: 100 } }),
    }
    attachPageDomain(context, useHallDigest(context))
    attachPageDomain(context, useHallSynchronization(context))
    context.lastHallStatsRefreshAt = Date.now()
    await context.silentRefresh()
    expect(store.hallDigest).toBeNull()
    expect(context.hallDigestBaseline).toBe('100|2026-12-21T02:00:00Z||NEWEST')
    expect(store.orders).toHaveLength(5)
    await context.silentRefresh()
    await context.silentRefresh()
    expect(apiGet.mock.calls.filter(([path]) => path === '/orders/')).toHaveLength(1)
    expect(apiGet.mock.calls.filter(([path]) => path === '/orders/hall-digest')).toHaveLength(3)
    expect(apiGet.mock.calls[0][1].params).toMatchObject({ price_min: 100, pageSize: 25 })
  })
  it('retains the zero-extra-request list digest path for an unfiltered hall', async () => {
    const store = useOrdersStore()
    apiGet.mockResolvedValueOnce({ data: { items: [], page: 1, page_size: 25, total: 0, pages: 0,
      hall_count: 0, hall_max_updated_at: null, hall_earliest_deadline: null } })
    await store.refreshOrdersContext('hall', { page: 1, pageSize: 25, hallFilters: {} })
    expect(store.hallDigest?.count).toBe(0)
  })
})
