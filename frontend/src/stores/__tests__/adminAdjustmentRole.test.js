import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useAdminUsersStore } from '../adminUsers'

const api = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }))
const confirmDialog = vi.hoisted(() => vi.fn())
vi.mock('@/utils/api', () => ({ default: api }))
vi.mock('@/utils/dialog', () => ({ confirmDialog }))
beforeEach(() => {
  setActivePinia(createPinia())
  api.get.mockReset()
  api.post.mockReset().mockResolvedValue({ data: { success: true } })
  confirmDialog.mockReset().mockResolvedValue(true)
})
afterEach(() => vi.unstubAllGlobals())
function preview(role, deposit = 0) {
  api.get.mockResolvedValue({ data: { id: 3, role, username: '测试', wallet: { available: 100, deposit_balance: deposit } } })
}
describe('admin deposit adjustment role guard', () => {
  it('reuses the form request key so a network retry cannot create another approval', async () => {
    preview('BOOSTER', 10)
    const store = useAdminUsersStore()
    await store.confirmAdjustment(3, 20, '修正保证金', 'deposit', 'same-form-key')
    await store.confirmAdjustment(3, 20, '修正保证金', 'deposit', 'same-form-key')
    expect(api.post).toHaveBeenNthCalledWith(1, '/admin/users/3/adjust-deposit', { delta: 20, remark: '修正保证金' }, { headers: { 'Idempotency-Key': 'same-form-key' } })
    expect(api.post).toHaveBeenNthCalledWith(2, '/admin/users/3/adjust-deposit', { delta: 20, remark: '修正保证金' }, { headers: { 'Idempotency-Key': 'same-form-key' } })
  })
  it('does not offer confirmation or send a positive deposit adjustment for customers', async () => {
    preview('USER')
    const result = await useAdminUsersStore().confirmAdjustment(3, 20, '测试', 'deposit')
    expect(result.success).toBe(false)
    expect(result.error).toContain('只有打手')
    expect(confirmDialog).not.toHaveBeenCalled()
    expect(api.post).not.toHaveBeenCalled()
    expect(api.get).toHaveBeenCalledWith('/admin/users/3/balance')
  })
  it('allows a verified booster deposit adjustment after showing its concrete balance change', async () => {
    preview('BOOSTER', 10)
    expect((await useAdminUsersStore().confirmAdjustment(3, 20, '修正保证金', 'deposit')).success).toBe(true)
    expect(confirmDialog).toHaveBeenCalledWith(expect.objectContaining({ message: expect.stringContaining('¥10.00 → 预计 ¥30.00') }))
    expect(api.post).toHaveBeenCalledWith('/admin/users/3/adjust-deposit', { delta: 20, remark: '修正保证金' })
  })
  it('allows correction of historical customer deposits but never an overdraw', async () => {
    preview('USER', 10)
    expect((await useAdminUsersStore().confirmAdjustment(3, -5, '历史纠正', 'deposit')).success).toBe(true)
    api.post.mockClear()
    expect((await useAdminUsersStore().confirmAdjustment(3, -20, '过量纠正', 'deposit')).success).toBe(false)
    expect(api.post).not.toHaveBeenCalled()
  })
  it('returns cancelled without sending request when dialog is dismissed', async () => {
    preview('BOOSTER', 10)
    confirmDialog.mockResolvedValueOnce(false)
    const result = await useAdminUsersStore().confirmAdjustment(3, 20, '取消调整', 'deposit')
    expect(result).toEqual({ success: false, cancelled: true })
    expect(api.post).not.toHaveBeenCalled()
  })
})
