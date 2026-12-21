import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, disposePinia, setActivePinia } from 'pinia'
const apiGet = vi.fn()
vi.mock('@/utils/api', () => ({ default: { get: (...args) => apiGet(...args), put: vi.fn(), post: vi.fn() } }))
vi.mock('@/utils/newOrderChime', () => ({ playNewOrderOnceForOrders: vi.fn() }))
import { useOrdersStore } from '@/stores/orders'

const storage = new Map()
globalThis.localStorage = { getItem: (key) => storage.get(key) ?? null, setItem: (key, value) => storage.set(key, value), removeItem: (key) => storage.delete(key) }
let pinia
beforeEach(() => { apiGet.mockReset(); storage.clear(); pinia = createPinia(); setActivePinia(pinia) })
afterEach(() => disposePinia(pinia))
const response = (page, items) => ({ data: { items, page, page_size: 25, total: 150, pages: 6 } })

describe('bounded hall pagination', () => {
  it('loads orders past the old 100-order cap and preserves server filters across pages', async () => {
    const store = useOrdersStore()
    apiGet.mockResolvedValueOnce(response(5, [{ id: 101, price: '100' }]))
    const filters = { price_min: 50, game_id: 3, claim_mode: 'multi', designated_only: true }
    await store.refreshOrdersContext('hall', { page: 5, pageSize: 25, slim: true, hallFilters: filters })
    expect(apiGet.mock.calls[0][1].params).toEqual({ page: 5, pageSize: 25, slim: 1, ...filters })
    expect(store.orders.map((order) => order.id)).toEqual([101])
    expect(store.pagination.page).toBe(5)
    expect(store.pagination.pages).toBe(6)
    expect(store.applyNewOrderCard({ id: 151, price: '100', game_id: 3, max_claims: 2, designated_booster_id: 4 })).toBe(false)
    apiGet.mockResolvedValueOnce(response(4, [{ id: 76, price: '100' }]))
    await store.refreshOrdersContext('hall', { page: 4, pageSize: 25, slim: true, hallFilters: filters })
    expect(store.orders.map((order) => order.id)).toEqual([76])
    expect(store.pagination.page).toBe(4)
  })
  it('does not insert a new WS order into a filtered first page when it does not match', async () => {
    const store = useOrdersStore()
    apiGet.mockResolvedValueOnce(response(1, [{ id: 1, price: '100' }]))
    await store.refreshOrdersContext('hall', { page: 1, pageSize: 25, hallFilters: { price_min: 100, game_id: 3 } })
    expect(store.applyNewOrderCard({ id: 2, price: '99.99', game_id: 3 })).toBe(false)
    expect(store.applyNewOrderCard({ id: 3, price: '100', game_id: 4 })).toBe(false)
    expect(store.applyNewOrderCard({ id: 4, price: '100', game_id: 3 })).toBe(true)
    expect(store.orders.map((order) => order.id)).toEqual([4, 1])
  })
})
