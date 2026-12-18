// 只记住主动选择的常用字段；账号、密码、图片、金额、优惠券与指定达人不进入本机记忆。
const textLimits = { boss_contact: 64, server: 50, service_type: 100 }
function key(userId) {
  return Number.isSafeInteger(Number(userId)) && Number(userId) > 0 ? `order.memory.${Number(userId)}` : null
}
function legacyKey(userId) { return `publish_boss_contact:${Number(userId)}` }

export function cleanOrderMemory(fields = {}) {
  const result = {}
  if (Number.isSafeInteger(fields.game_id) && fields.game_id > 0) result.game_id = fields.game_id
  for (const [field, limit] of Object.entries(textLimits)) {
    if (typeof fields[field] === 'string' && fields[field].trim() && fields[field].trim().length <= limit) result[field] = fields[field].trim()
  }
  return result
}

export function readOrderMemory(userId) {
  const storageKey = key(userId)
  const empty = { enabled: false, fields: {} }
  if (!storageKey) return empty
  try {
    const raw = localStorage.getItem(storageKey)
    if (raw) {
      const saved = JSON.parse(raw)
      return saved?.enabled === true ? { enabled: true, fields: cleanOrderMemory(saved.fields) } : empty
    }
    // 已使用旧老板 ID 记忆的账号保留行为；新账号需主动开启。
    const legacy = localStorage.getItem(legacyKey(userId))
    return legacy ? { enabled: true, fields: cleanOrderMemory({ boss_contact: legacy }) } : empty
  } catch { return empty }
}

export function setOrderMemoryEnabled(userId, enabled) {
  const storageKey = key(userId)
  if (!storageKey) return false
  const previous = readOrderMemory(userId)
  try {
    localStorage.setItem(storageKey, JSON.stringify({ enabled: Boolean(enabled), fields: enabled ? previous.fields : {} }))
    if (!enabled) localStorage.removeItem(legacyKey(userId))
    return true
  } catch { return false }
}

export function saveOrderMemory(userId, fields) {
  const storageKey = key(userId)
  const previous = readOrderMemory(userId)
  if (!storageKey || !previous.enabled) return false
  try {
    localStorage.setItem(storageKey, JSON.stringify({ enabled: true, fields: cleanOrderMemory({ ...previous.fields, ...fields }) }))
    // 新版保存后移除旧入口，关闭或清除不会再恢复历史值。
    localStorage.removeItem(legacyKey(userId))
    return true
  } catch { return false }
}

export function clearOrderMemory(userId) { return setOrderMemoryEnabled(userId, false) }

export function applyOrderMemory(userId, form) {
  const memory = readOrderMemory(userId)
  if (!memory.enabled) return false
  for (const [field, value] of Object.entries(memory.fields)) {
    if (Object.hasOwn(form, field) && (form[field] === '' || form[field] == null)) form[field] = value
  }
  return true
}
