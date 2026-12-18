import { createRenderer, nextTick, ssrContextKey } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import WorkAvailabilityPanel from '../WorkAvailabilityPanel.vue'

const mocks = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn(), refresh: vi.fn() }))
vi.mock('@/utils/api', () => ({ default: { get: mocks.get, put: mocks.put } }))
vi.mock('@/stores/auth', () => ({ useAuthStore: () => ({ fetchCurrentUser: mocks.refresh }) }))
const current = (patch = {}) => ({ auto_enabled: false, manual_status: 'AVAILABLE', effective_status: 'AVAILABLE',
  reason: 'MANUAL', regular_hours: [{ weekday: 0, start: '09:00', end: '18:00' }], ...patch })
let app
async function open() {
  const renderer = createRenderer({ createComment: () => ({}), insert() {}, remove() {} })
  app = renderer.createApp({ ...WorkAvailabilityPanel, render: () => null })
  app.provide(ssrContextKey, {})
  app.mount({})
  await vi.waitFor(() => expect(app._instance.setupState.state).toBeTruthy())
  return app._instance.setupState
}
beforeEach(() => {
  mocks.get.mockReset().mockResolvedValue({ data: current() })
  mocks.put.mockReset().mockResolvedValue({ data: current({ auto_enabled: true, effective_status: 'RESTING', reason: 'OUTSIDE_SCHEDULE' }) })
  mocks.refresh.mockReset().mockResolvedValue({ success: true })
})
afterEach(() => { app?.unmount(); vi.useRealTimers() })

describe('work availability', () => {
  it('shows the server-effective state after enabling automatic mode', async () => {
    const view = await open()
    await view.save({ auto_enabled: true })
    expect(mocks.put).toHaveBeenCalledWith('/work-availability', { auto_enabled: true })
    expect(view.state.effective_status).toBe('RESTING')
    expect(view.state.reason).toBe('OUTSIDE_SCHEDULE')
    expect(mocks.refresh).toHaveBeenCalledOnce()
  })
  it('refreshes effective status without erasing the unsaved hours draft', async () => {
    const view = await open()
    view.hours[0].start = '10:00'
    mocks.get.mockResolvedValueOnce({ data: current({ effective_status: 'RESTING' }) })
    await view.load()
    expect(view.state.effective_status).toBe('RESTING')
    expect(view.hours[0].start).toBe('10:00')
  })
  it('ignores an older poll that completes after a successful save', async () => {
    const view = await open()
    let release
    mocks.get.mockImplementationOnce(() => new Promise(resolve => { release = resolve }))
    const request = view.load()
    await view.save({ auto_enabled: true })
    release({ data: current() })
    await request
    expect(view.state.auto_enabled).toBe(true)
    expect(view.state.effective_status).toBe('RESTING')
  })
  it('saves crossing-week schedules and uses the validated server response', async () => {
    const view = await open()
    view.hours = [{ weekday: '6', start: '23:00', end: '02:00' }]
    mocks.put.mockResolvedValueOnce({ data: current({ regular_hours: [{ weekday: 6, start: '23:00', end: '02:00' }] }) })
    await view.saveHours()
    await vi.waitFor(() => expect(view.busy).toBe(false))
    expect(mocks.put).toHaveBeenCalledWith('/work-availability', { regular_hours: [{ weekday: 6, start: '23:00', end: '02:00' }] })
    expect(view.hours[0].weekday).toBe(6)
  })
  it('keeps the saved state and draft after server validation fails', async () => {
    const view = await open()
    view.hours[0].end = '09:00'
    mocks.put.mockRejectedValueOnce({ message: '时段开始和结束时间不能相同' })
    await view.save({ auto_enabled: true })
    expect(view.state.auto_enabled).toBe(false)
    expect(view.hours[0].end).toBe('09:00')
    expect(view.error).toContain('开始和结束')
  })
  it('does not apply an old load after unmounting', async () => {
    const view = await open()
    let release
    mocks.get.mockImplementationOnce(() => new Promise(resolve => { release = resolve }))
    const request = view.load()
    app.unmount()
    release({ data: current({ effective_status: 'RESTING' }) })
    await request
    await nextTick()
    expect(view.state.effective_status).toBe('AVAILABLE')
  })
})
