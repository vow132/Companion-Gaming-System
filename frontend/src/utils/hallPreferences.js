/** Shared between hall cards and both new-order sound paths. */
export const HALL_PAGE_SIZE = 25
export const GAME_CATEGORIES = [
  ['MOBA', 'MOBA'], ['FPS', '射击'], ['RPG', '角色扮演'], ['RACING', '竞速'], ['CARD', '卡牌'],
  ['SPORTS', '体育'], ['STRATEGY', '策略'], ['FIGHTING', '格斗'], ['SURVIVAL', '生存'], ['RHYTHM', '音游'],
]
const categoryValues = new Set(GAME_CATEGORIES.map(([value]) => value))
export const hallStorageKey = (userId = 0) => `hall-preferences-v1:${Number(userId) || 0}`
const amount = (value) => value !== '' && value != null && Number.isFinite(Number(value)) && Number(value) >= 0 ? String(Number(value)) : ''
export function normalizeHallPreferences(value = {}) {
  return {
    priceMin: amount(value.priceMin), priceMax: amount(value.priceMax),
    gameId: Number(value.gameId) > 0 ? String(Number(value.gameId)) : '',
    category: categoryValues.has(value.category) ? value.category : '',
    claimMode: ['single', 'multi'].includes(value.claimMode) ? value.claimMode : '',
    designatedOnly: value.designatedOnly === true,
    soundMinimum: amount(value.soundMinimum),
    soundGameIds: [...new Set((Array.isArray(value.soundGameIds) ? value.soundGameIds : [])
      .map(Number).filter((id) => Number.isSafeInteger(id) && id > 0))],
  }
}
export function readHallPreferences(userId = 0) {
  try { return normalizeHallPreferences(JSON.parse(localStorage.getItem(hallStorageKey(userId)) || '{}')) }
  catch { return normalizeHallPreferences() }
}
export function saveHallPreferences(value, userId = 0) {
  try { localStorage.setItem(hallStorageKey(userId), JSON.stringify(normalizeHallPreferences(value))) }
  catch { /* Private browsing or quota exhaustion does not prevent using filters. */ }
}
export function hallRequestFilters(preferences) {
  const p = normalizeHallPreferences(preferences)
  const params = {}
  if (p.priceMin !== '') params.price_min = Number(p.priceMin)
  if (p.priceMax !== '') params.price_max = Number(p.priceMax)
  if (p.gameId) params.game_id = Number(p.gameId)
  if (p.category) params.category = p.category
  if (p.claimMode) params.claim_mode = p.claimMode
  if (p.designatedOnly) params.designated_only = true
  return params
}
export function isFilteredHallRequest(params) {
  return ['game_name', 'q', 'status', 'boss_contact', 'price_min', 'price_max', 'game_id', 'category', 'claim_mode', 'designated_only']
    .some((key) => params[key] !== undefined && params[key] !== null && params[key] !== '' && params[key] !== false)
}
export function matchesHallPreferences(order, preferences) {
  const p = normalizeHallPreferences(preferences)
  const price = Number(order?.price)
  if (p.priceMin !== '' && (!Number.isFinite(price) || price < Number(p.priceMin))) return false
  if (p.priceMax !== '' && (!Number.isFinite(price) || price > Number(p.priceMax))) return false
  if (p.gameId && Number(order?.game_id) !== Number(p.gameId)) return false
  // API filters category; WS cards may lack the game relation. In that case wait for reconciliation.
  const category = order?.game?.category || order?.game_category
  if (p.category && category && category !== p.category) return false
  if (p.claimMode === 'single' && Number(order?.max_claims) !== 1) return false
  if (p.claimMode === 'multi' && Number(order?.max_claims) <= 1) return false
  if (p.designatedOnly && !order?.designated_booster_id && !order?.is_designated) return false
  return true
}
export function shouldAnnounceHallOrder(order, userId = 0) {
  const p = readHallPreferences(userId)
  if (p.soundMinimum !== '' && Number(p.soundMinimum) > 0 &&
      (!Number.isFinite(Number(order?.price)) || Number(order.price) < Number(p.soundMinimum))) return false
  if (p.soundGameIds.length && !p.soundGameIds.includes(Number(order?.game_id))) return false
  return true
}
