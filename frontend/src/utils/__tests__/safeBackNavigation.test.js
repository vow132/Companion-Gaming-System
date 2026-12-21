import { describe, expect, it, vi } from 'vitest'
import { bossBackFallback, navigateSafelyBack, safeBackTarget } from '../safeBackNavigation'

function setup() {
  const routes = { '/me': 'boss-me', '/orders?tab=published': 'orders', '/login': 'login', '/orders/12': 'order-detail' }
  const router = { back: vi.fn(), replace: vi.fn(), resolve: vi.fn(path => ({ name: routes[path], fullPath: path, matched: routes[path] ? [{ path }] : [] })) }
  const route = { name: 'order-detail', params: { id: 12 }, fullPath: '/orders/12' }
  return { router, route }
}

describe('safe Boss back navigation', () => {
  it('returns to the internal previous tab and preserves its query', () => {
    const { router, route } = setup()
    navigateSafelyBack(router, route, { back: '/orders?tab=published' })
    expect(router.back).toHaveBeenCalledOnce()
    expect(router.replace).not.toHaveBeenCalled()
  })
  it.each([null, 'https://example.com', '//example.com', '/\\example.com', '/unknown', '/login', '/orders/12'])(
    'uses the parent fallback for unsafe or missing history %s', (back) => {
      const { router, route } = setup()
      expect(safeBackTarget(router, route, { back })).toBeNull()
      navigateSafelyBack(router, route, { back })
      expect(router.back).not.toHaveBeenCalled()
      expect(router.replace).toHaveBeenCalledWith({ name: 'orders', query: { tab: 'published' } })
    },
  )
  it('maps deep product, wallet and message links to their parent', () => {
    expect(bossBackFallback({ name: 'boss-checkout', params: { id: 3 } })).toEqual({ name: 'boss-product', params: { id: 3 } })
    expect(bossBackFallback({ name: 'wallet' })).toEqual({ name: 'boss-me' })
    expect(bossBackFallback({ name: 'chat-detail' })).toEqual({ name: 'message-center' })
  })
})
