import { createRenderer, ssrContextKey } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import BlacklistView from '../BlacklistView.vue'
const fixture = vi.hoisted(() => ({
  auth: { isBooster: true, canPublish: false },
  store: { items: [], pagination: { page: 1, pages: 1, total: 0 }, lookupResult: null, submitting: false, fetchMine: vi.fn(), remove: vi.fn() },
}))
vi.mock('@/stores/auth', () => ({ useAuthStore: () => fixture.auth }))
vi.mock('@/stores/blacklist', () => ({ BLACKLIST_BLOCK_NOTICE: '说明', useBlacklistStore: () => fixture.store }))
let app
function open() {
  const renderer = createRenderer({ createComment: () => ({}), insert() {}, remove() {} })
  app = renderer.createApp({ ...BlacklistView, render: () => null })
  app.provide(ssrContextKey, {})
  app.mount({})
  return app._instance.setupState
}
beforeEach(() => {
  fixture.store.fetchMine.mockReset().mockResolvedValue({ success: true })
  fixture.store.remove.mockReset().mockResolvedValue({ success: true })
  vi.stubGlobal('window', { confirm: vi.fn().mockReturnValue(true) })
})
afterEach(() => { app?.unmount(); vi.unstubAllGlobals() })
describe('booster blacklist access without publishing permission', () => {
  it('loads the blacklist and supports unblocking a publisher', async () => {
    const view = open()
    expect(fixture.store.fetchMine).toHaveBeenCalledWith(1, 20)
    await view.unblock({ blocked_user_id: 3, username: '老板' })
    expect(fixture.store.remove).toHaveBeenCalledWith(3)
    expect(window.confirm).toHaveBeenCalledWith(expect.stringContaining('该老板可再次向你发指定单'))
  })
})
