import { createRenderer, ssrContextKey } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ServiceCardManager from '../ServiceCardManager.vue'

const fixture = vi.hoisted(() => ({ store: { fetchMyServices: vi.fn(), updateService: vi.fn(), createService: vi.fn() }, games: { fetchGames: vi.fn(), getGameById: vi.fn() }, post: vi.fn() }))
vi.mock('@/stores/services', () => ({ useServicesStore: () => fixture.store }))
vi.mock('@/stores/games', () => ({ useGamesStore: () => fixture.games }))
vi.mock('@/utils/api', () => ({ default: { post: fixture.post } }))
let app
function open() {
  const renderer = createRenderer({ createComment: () => ({}), insert() {}, remove() {} })
  app = renderer.createApp({ ...ServiceCardManager, render: () => null })
  app.provide(ssrContextKey, {})
  app.mount({})
  return app._instance.setupState
}
beforeEach(() => {
  fixture.store.fetchMyServices.mockReset().mockResolvedValue({ success: true })
  fixture.store.updateService.mockReset().mockResolvedValue({ success: true })
  fixture.store.createService.mockReset().mockResolvedValue({ success: true })
  fixture.games.fetchGames.mockReset().mockResolvedValue({ success: true })
  fixture.post.mockReset()
})
afterEach(() => app?.unmount())

describe('service card editor uploads', () => {
  it('can resave an existing service whose optional description is null', async () => {
    const view = open()
    view.edit({ id: 8, game_id: 1, title: '陪玩', description: null, service_type: '陪玩', price_per_hour: 12, price_unit: 'ORDER', cover_url: null, tags: [] })
    await view.save()
    expect(fixture.store.updateService).toHaveBeenCalledWith(8, expect.objectContaining({ description: null, title: '陪玩' }))
  })
  it('keeps a pending cover on its current service and clears the input to allow the same file to be retried', async () => {
    const view = open()
    view.edit({ id: 8, description: null, tags: [] })
    let complete
    fixture.post.mockImplementationOnce(() => new Promise(resolve => { complete = resolve }))
    const input = { files: [new File(['image'], 'cover.png', { type: 'image/png' })], value: 'cover.png' }
    const pending = view.uploadCover({ target: input })
    view.edit({ id: 9, description: null, tags: [] })
    expect(view.editingId).toBe(8)
    complete({ data: { url: '/uploaded-cover.png' } })
    await pending
    expect(view.form.cover_url).toBe('/uploaded-cover.png')
    expect(input.value).toBe('')
    expect(fixture.post.mock.calls[0][1]).toBeInstanceOf(FormData)
    fixture.post.mockRejectedValueOnce({ message: '上传失败' })
    input.value = 'cover.png'
    await view.uploadCover({ target: input })
    expect(input.value).toBe('')
    expect(view.coverBusy).toBe(false)
  })
})
