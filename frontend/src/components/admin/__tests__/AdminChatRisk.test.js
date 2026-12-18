import { createRenderer, ssrContextKey } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import AdminChatRisk from '../AdminChatRisk.vue'

const api = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn(), patch: vi.fn() }))
vi.mock('@/utils/api', () => ({ default: api }))
const apps = []
const event = { id: 4, revision: 1, status: 'PENDING' }
const configuration = { enabled: true, reminder_enabled: true, contact_terms: ['微信'], steering_terms: ['私下'] }
beforeEach(() => {
  api.get.mockReset().mockImplementation(async path => ({ data: path.endsWith('/settings') ? configuration
    : path.endsWith('/decisions') ? { items: [{ id: 1, status: 'ALLOWED', reason: '正常履约' }] }
      : { items: [event], page: 1, pages: 1, total: 1 } }))
  api.put.mockReset().mockResolvedValue({ data: configuration })
  api.patch.mockReset().mockResolvedValue({ data: { ...event, revision: 2, status: 'ALLOWED' } })
})
afterEach(() => apps.splice(0).forEach(app => app.unmount()))
function open() {
  const app = createRenderer({ createComment: () => ({}), insert() {}, remove() {} })
    .createApp({ ...AdminChatRisk, render: () => null })
  app.provide(ssrContextKey, {})
  app.mount({})
  apps.push(app)
  return app._instance.setupState
}

describe('chat risk review controls', () => {
  it('keeps the conflicting review visible after refreshing the current revision', async () => {
    const view = open()
    await vi.waitFor(() => expect(view.items).toHaveLength(1))
    view.reasons[4] = '已核实为正常履约'
    api.patch.mockRejectedValueOnce({ status: 409, message: '记录已被其他运营处理，请刷新后再操作' })
    api.get.mockResolvedValueOnce({ data: { items: [{ ...event, revision: 2 }], page: 1, pages: 1, total: 1 } })
    await view.review(view.items[0], 'ALLOWED')
    expect(view.items[0].revision).toBe(2)
    expect(view.error).toContain('其他运营处理')
    expect(view.feedback).toBe('')
  })
  it('does not overwrite stored rules when the initial settings request fails', async () => {
    api.get.mockImplementation(async path => {
      if (path.endsWith('/settings')) throw { message: '规则暂时无法读取' }
      return { data: { items: [], page: 1, pages: 0, total: 0 } }
    })
    const view = open()
    await vi.waitFor(() => expect(view.error).toContain('规则暂时无法读取'))
    await view.saveSettings()
    expect(api.put).not.toHaveBeenCalled()
    expect(view.error).toContain('读取')
  })
  it('requires a reason before allowing a false positive and preserves the decision history', async () => {
    const view = open()
    await vi.waitFor(() => expect(view.items).toHaveLength(1))
    await view.review(event, 'ALLOWED')
    expect(view.error).toContain('处理原因')
    expect(api.patch).not.toHaveBeenCalled()
    view.reasons[4] = '  正常履约  '
    await view.review(event, 'ALLOWED')
    expect(api.patch).toHaveBeenCalledWith('/admin/moderation/chat-risk/events/4', {
      status: 'ALLOWED', reason: '正常履约', expected_revision: 1,
    })
    expect(view.feedback).toContain('未自动处罚')
    await view.showHistory(event)
    expect(view.histories[4][0].reason).toBe('正常履约')
  })
})
