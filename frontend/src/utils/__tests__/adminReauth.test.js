import { afterEach, describe, expect, it, vi } from 'vitest'
import { adminReauthState, cancelAdminReauth, requestAdminReauth, submitAdminReauth } from '../adminReauth'
import { adminModuleGroups, resolveAdminTab } from '@/components/admin/adminModules'

afterEach(cancelAdminReauth)
describe('admin second verification', () => {
  it('shares one verification dialog across concurrent blocked actions', async () => {
    const verify = vi.fn().mockResolvedValue({ expires_at: 'later' })
    const first = requestAdminReauth(verify)
    const second = requestAdminReauth(verify)
    expect(second).toBe(first)
    await submitAdminReauth('Password1')
    expect(await first).toBe(true)
    expect(verify).toHaveBeenCalledOnce()
    expect(adminReauthState.open).toBe(false)
    expect(adminReauthState).not.toHaveProperty('password')
  })
  it('keeps failed verification open for correction and cancellation never authorizes actions', async () => {
    const pending = requestAdminReauth(vi.fn().mockRejectedValue({ message: '密码错误' }))
    await submitAdminReauth('wrong')
    expect(adminReauthState.open).toBe(true)
    expect(adminReauthState.error).toBe('密码错误')
    cancelAdminReauth()
    expect(await pending).toBe(false)
  })
})
describe('admin module permissions', () => {
  it('preserves deep links and exposes the new risk and tip modules to super admins', () => {
    const groups = adminModuleGroups('SUPER_ADMIN')
    expect(groups.flatMap(group => group.items).map(item => item.key)).toEqual(expect.arrayContaining(['chat-risk', 'operational-alerts', 'order-tips']))
    expect(resolveAdminTab('storage', groups)).toBe('storage')
    expect(resolveAdminTab('payment', groups)).toBe('payment')
    expect(resolveAdminTab('afterSales', groups)).toBe('afterSales')
  })
  it('keeps finance away from account/operations and operators away from money/secrets', () => {
    const finance = adminModuleGroups('FINANCE')
    const operator = adminModuleGroups('OPERATOR')
    expect(resolveAdminTab('withdrawals', finance)).toBe('withdrawals')
    expect(resolveAdminTab('users', finance)).toBe('dashboard')
    expect(resolveAdminTab('afterSales', operator)).toBe('afterSales')
    expect(resolveAdminTab('afterSales', finance)).toBe('afterSales')
    expect(resolveAdminTab('wallet-adjust', operator)).toBe('dashboard')
    expect(resolveAdminTab('storage', operator)).toBe('dashboard')
  })
  it('uses POST for stateful payout export and recognizes x-admin-reauth headers on binary errors', async () => {
    const { readFileSync } = await import('node:fs')
    const payoutSource = readFileSync(new URL('../../stores/withdrawalPayout.js', import.meta.url), 'utf8')
    const apiSource = readFileSync(new URL('../api.js', import.meta.url), 'utf8')
    expect(payoutSource).toMatch(/api\.post\(`\/admin\/withdrawals\/payout-batches\/\$\{id\}\/export\.xls`/)
    expect(apiSource).toContain("x-admin-reauth")
    expect(apiSource).toContain('instanceof ArrayBuffer')
  })
})
