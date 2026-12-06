import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useAdminUsersStore } from '../adminUsers'

const api = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }))
vi.mock('@/utils/api', () => ({ default: api }))
beforeEach(() => {
  setActivePinia(createPinia())
  api.get.mockReset()
  api.post.mockReset().mockResolvedValue({ data: { success: true } })
  vi.stubGlobal('window', { confirm: vi.fn().mockReturnValue(true) })
})
afterEach(() => vi.unstubAllGlobals())
function preview(role, deposit = 0) {
  api.get.mockResolvedValue({ data: { id: 3, role, username: '测试', wallet: { available: 100, deposit_balance: deposit } } })
}
describe('admin deposit adjustment role guard', () => {
  it('does not offer confirmation or send a positive deposit adjustment for customers', async () => {
    preview('USER')
    const result = await useAdminUsersStore().confirmAdjustment(3, 20, '测试', 'deposit')
    expect(result.success).toBe(false)
    expect(result.error).toContain('只有打手')
    expect(window.confirm).not.toHaveBeenCalled()
    expect(api.post).not.toHaveBeenCalled()
    expect(api.get).toHaveBeenCalledWith('/admin/users/3/balance')
  })
  it('allows a verified booster deposit adjustment after showing its concrete balance change', async () => {
    preview('BOOSTER', 10)
    expect((await useAdminUsersStore().confirmAdjustment(3, 20, '修正保证金', 'deposit')).success).toBe(true)
    expect(window.confirm).toHaveBeenCalledWith(expect.stringContaining('¥10.00 → 预计 ¥30.00'))
    expect(api.post).toHaveBeenCalledWith('/admin/users/3/adjust-deposit', { delta: 20, remark: '修正保证金' })
  })
  it('allows correction of historical customer deposits but never an overdraw', async () => {
    preview('USER', 10)
    expect((await useAdminUsersStore().confirmAdjustment(3, -5, '历史纠正', 'deposit')).success).toBe(true)
    api.post.mockClear()
    expect((await useAdminUsersStore().confirmAdjustment(3, -20, '过量纠正', 'deposit')).success).toBe(false)
    expect(api.post).not.toHaveBeenCalled()
  })
})
