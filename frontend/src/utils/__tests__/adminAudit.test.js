import { describe, expect, it } from 'vitest'
import { auditChanges, auditTargets, auditValue, maskAuditSession } from '../adminAudit'
describe('structured audit presentation', () => {
  it('preserves numeric, null and textual before/after values without interpolating HTML', () => {
    const changes = auditChanges({ changes: [{ table: 'wallets', id: [2], action: 'update', fields: { available: { before: 10, after: 20 }, note: { before: null, after: '<script>text</script>' } } }] })
    expect(changes[0]).toMatchObject({ table: 'wallets', ids: '2', action: '修改' })
    expect(changes[0].fields).toEqual([{ field: 'available', before: '10', after: '20' }, { field: 'note', before: 'null', after: '<script>text</script>' }])
    expect(auditValue(undefined)).toBe('未记录')
  })
  it('does not expose session credentials or sensitive legacy audit values', () => {
    const sid = 'session-1234567890-sensitive'
    expect(maskAuditSession(sid)).not.toBe(sid)
    expect(maskAuditSession('1234')).toBe('已脱敏')
    expect(auditValue('secret-value', 'api_key')).toBe('[已脱敏]')
  })
  it('shows every named target and handles historical records without diffs', () => {
    expect(auditTargets({ user_id: 2, order_id: [3, 4] })).toBe('user_id: 2 · order_id: 3, 4')
    expect(auditChanges({ changes: null })).toEqual([])
    expect(auditTargets(null)).toBe('未记录')
  })
})
