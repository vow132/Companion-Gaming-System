import { createRenderer, ssrContextKey } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import AdminOperationalAlerts from '../AdminOperationalAlerts.vue'

const mocks = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn(), post: vi.fn() }))
vi.mock('@/utils/api', () => ({ default: mocks }))
let app
const event = { id: 4, status: 'OPEN', title: '超时无人接单' }
beforeEach(() => {
  mocks.get.mockReset().mockImplementation(async path => ({ data: path.endsWith('/settings') ? {
    unclaimed_enabled: true, unclaimed_minutes: 10, risk_enabled: true, minimum_sample: 10,
    cancellation_rate: '30.00', refund_rate: '20.00', dispute_count: 3,
  } : path.endsWith('/metrics') ? { items: [{ subject_id: 2, sample_count: 3, low_sample: true }], total: 1, metric_scope: { sample: '订单去重' } }
    : path.endsWith('/actions') ? { items: [{ action: 'TRIGGERED', actor_name: null }], total: 1 }
      : path.endsWith('/orders') ? { items: [{ id: 8, cancelled: true }], total: 1 } : { items: [event], total: 1 } }))
  mocks.put.mockReset().mockResolvedValue({ data: {} })
  mocks.post.mockReset().mockResolvedValue({ data: { created: 1, reopened: 0, recovered: 2 } })
})
afterEach(() => app?.unmount())
async function open(waitForList = true) {
  const renderer = createRenderer({ createComment: () => ({}), insert() {}, remove() {} })
  app = renderer.createApp({ ...AdminOperationalAlerts, render: () => null })
  app.provide(ssrContextKey, {})
  app.mount({})
  if (waitForList) await vi.waitFor(() => expect(app._instance.setupState.alerts).toHaveLength(1))
  return app._instance.setupState
}
describe('operational alert handling', () => {
  it('retries the stored settings and cannot save defaults after their initial read fails', async () => {
    const get = mocks.get.getMockImplementation()
    mocks.get.mockImplementation(async (...args) => {
      if (args[0].endsWith('/settings')) throw { message: '阈值读取失败' }
      return get(...args)
    })
    const view = await open(false)
    await vi.waitFor(() => expect(view.error).toContain('阈值读取失败'))
    await view.run(view.saveSettings)
    expect(mocks.put).not.toHaveBeenCalled()
    mocks.get.mockImplementation(async (...args) => {
      const result = await get(...args)
      if (args[0].endsWith('/settings')) result.data.unclaimed_minutes = 25
      return result
    })
    await view.run(view.load)
    expect(view.settings.unclaimed_minutes).toBe(25)
    expect(view.alerts).toHaveLength(1)
    expect(view.error).toBe('')
  })
  it('loads persisted thresholds, exact samples and low-sample markers', async () => {
    const view = await open()
    expect(view.settings.cancellation_rate).toBe('30.00')
    expect(view.metrics[0].low_sample).toBe(true)
    expect(view.scope.sample).toBe('订单去重')
    view.settings.unclaimed_minutes = '25'
    await view.saveSettings()
    expect(mocks.put).toHaveBeenCalledWith('/admin/operational-alerts/settings', expect.objectContaining({ unclaimed_minutes: 25, cancellation_rate: 30 }))
  })
  it('records a manual close reason and reloads the persisted list', async () => {
    const view = await open()
    await view.showHistory(event)
    expect(view.history[0].action).toBe('TRIGGERED')
    view.action = 'CLOSE'
    view.note = '  已联系发布人  '
    await view.handle()
    expect(mocks.post).toHaveBeenCalledWith('/admin/operational-alerts/4/handle', { action: 'CLOSE', note: '已联系发布人' })
    expect(view.selected).toBeNull()
  })
  it('shows scan recovery counts and retains an actionable API error', async () => {
    const view = await open()
    await view.run(view.scan)
    expect(view.notice).toContain('恢复 2')
    mocks.post.mockRejectedValueOnce({ message: '预警已经恢复，请刷新' })
    await view.showHistory(event)
    view.note = '复核'
    await view.run(view.handle)
    expect(view.error).toContain('已经恢复')
    expect(view.selected.id).toBe(4)
  })
})
