export function maskAuditSession(value) {
  if (!value) return '未记录'
  const session = String(value)
  if (session.length <= 4) return '已脱敏'
  return session.length > 12 ? `${session.slice(0, 6)}…${session.slice(-4)}` : `${session.slice(0, 2)}…${session.slice(-2)}`
}

export function auditValue(value, field = '') {
  if (/password|secret|token|private_key|credential|api_key/i.test(field) && value != null) return '[已脱敏]'
  if (value === undefined) return '未记录'
  if (typeof value === 'string') return value
  return JSON.stringify(value, null, 2) ?? String(value)
}

export function auditTargets(value) {
  if (!value || typeof value !== 'object' || !Object.keys(value).length) return '未记录'
  return Object.entries(value).map(([key, id]) => `${key}: ${Array.isArray(id) ? id.join(', ') : auditValue(id)}`).join(' · ')
}

export function auditChanges(entry) {
  if (!Array.isArray(entry?.changes)) return []
  return entry.changes.filter(change => change && typeof change === 'object' && (change.table || change.fields || change.action)).map((change, index) => {
    const fields = change.fields || {}
    return {
      key: index,
      table: change.table || '变更对象',
      ids: Array.isArray(change.id) ? change.id.join(', ') || '未记录' : auditValue(change.id),
      action: { create: '新增', update: '修改', delete: '删除' }[change.action] || change.action || '变更',
      fields: Object.entries(fields).map(([field, values]) => ({ field, before: auditValue(values?.before, field), after: auditValue(values?.after, field) })),
    }
  })
}
