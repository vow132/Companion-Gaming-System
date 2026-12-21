import { beforeEach, describe, expect, it } from 'vitest'
import { hallRequestFilters, hallStorageKey, matchesHallPreferences, normalizeHallPreferences, readHallPreferences, saveHallPreferences, shouldAnnounceHallOrder } from '../hallPreferences'

const storage = new Map()
globalThis.localStorage = { getItem: (key) => storage.get(key) ?? null, setItem: (key, value) => storage.set(key, value) }
beforeEach(() => storage.clear())

describe('hall filters and sound preferences', () => {
  it('persists per account, recovers malformed data, and drops unsupported values', () => {
    saveHallPreferences({ priceMin: '50', category: 'FPS', claimMode: 'multi', designatedOnly: true }, 7)
    expect(readHallPreferences(7)).toMatchObject({ priceMin: '50', category: 'FPS', claimMode: 'multi', designatedOnly: true })
    expect(readHallPreferences(8).priceMin).toBe('')
    storage.set(hallStorageKey(7), '{bad')
    expect(readHallPreferences(7)).toEqual(normalizeHallPreferences())
    expect(normalizeHallPreferences({ priceMin: '-1', claimMode: 'any', soundGameIds: [1, '1', -2] })).toMatchObject({ priceMin: '', claimMode: '', soundGameIds: [1] })
  })
  it('maps bounded server filters and retains zero as a valid price', () => {
    expect(hallRequestFilters({ priceMin: '0', priceMax: '100', gameId: '3', category: 'FPS', claimMode: 'single', designatedOnly: true }))
      .toEqual({ price_min: 0, price_max: 100, game_id: 3, category: 'FPS', claim_mode: 'single', designated_only: true })
    expect(hallRequestFilters({})).toEqual({})
  })
  it('filters newly inserted WS cards with inclusive price boundaries', () => {
    const order = { price: '100', game_id: 3, max_claims: 2, designated_booster_id: 7 }
    expect(matchesHallPreferences(order, { priceMin: '100', priceMax: '100', claimMode: 'multi', designatedOnly: true })).toBe(true)
    expect(matchesHallPreferences(order, { priceMin: '101' })).toBe(false)
    expect(matchesHallPreferences(order, { gameId: 4 })).toBe(false)
    expect(matchesHallPreferences(order, { claimMode: 'single' })).toBe(false)
    expect(matchesHallPreferences({ ...order, designated_booster_id: null }, { designatedOnly: true })).toBe(false)
  })
  it('applies sound thresholds and chosen games to both delivery paths without hiding notifications', () => {
    saveHallPreferences({ soundMinimum: '100', soundGameIds: [3] }, 7)
    expect(shouldAnnounceHallOrder({ price: '100', game_id: 3 }, 7)).toBe(true)
    expect(shouldAnnounceHallOrder({ price: '99.99', game_id: 3 }, 7)).toBe(false)
    expect(shouldAnnounceHallOrder({ price: '100', game_id: 4 }, 7)).toBe(false)
    expect(shouldAnnounceHallOrder(undefined, 7)).toBe(false)
    expect(shouldAnnounceHallOrder(undefined, 8)).toBe(true)
  })
})
