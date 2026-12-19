import { describe, expect, it } from 'vitest'
import { adminModuleGroups, flattenAdminModules, resolveAdminTab } from '../adminModules'

describe('adminModules and command palette indexing', () => {
  it('flattens role-scoped groups into searchable entries with icons and keywords', () => {
    const financeGroups = adminModuleGroups('FINANCE')
    const financeItems = flattenAdminModules(financeGroups)

    expect(financeItems.some(entry => entry.key === 'payout-batches' && entry.parentLabel === '提现与打款')).toBe(true)
    expect(financeItems.some(entry => entry.key === 'audit')).toBe(false)
    expect(financeItems.every(entry => Boolean(entry.icon) && Boolean(entry.groupLabel))).toBe(true)
  })

  it('keeps super-admin access and preserves resolveAdminTab fallback behavior', () => {
    const superGroups = adminModuleGroups('SUPER_ADMIN')
    const superItems = flattenAdminModules(superGroups)

    expect(superItems.some(entry => entry.key === 'backup' && entry.keywords.includes('backup'))).toBe(true)
    expect(superItems.some(entry => entry.key === 'chat-risk')).toBe(true)
    expect(resolveAdminTab('payout-batches', superGroups)).toBe('payout-batches')
    expect(resolveAdminTab('unknown-tab', superGroups)).toBe('dashboard')
  })
})
