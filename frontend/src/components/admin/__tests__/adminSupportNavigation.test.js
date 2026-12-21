import { describe, expect, it } from 'vitest'
import { adminModuleGroups, flattenAdminModules, resolveAdminTab } from '../adminModules'

describe('customer service navigation scope', () => {
  it('shows only customer service, read-only orders, after-sales, chat risk and users', () => {
    const groups = adminModuleGroups('SUPPORT')
    const keys = flattenAdminModules(groups).map(item => item.key)
    expect(new Set(keys)).toEqual(new Set(['support', 'orders', 'afterSales', 'chat-risk', 'users']))
    expect(resolveAdminTab('payment', groups)).toBe('support')
    expect(resolveAdminTab('wallet-adjust', groups)).toBe('support')
  })
  it('makes independent fund review and export tools visible to financial admins', () => {
    const keys = flattenAdminModules(adminModuleGroups('FINANCE')).map(item => item.key)
    expect(keys).toContain('fund-reviews')
    expect(keys).toContain('exports')
    expect(keys).not.toContain('support')
  })
})
