import { beforeEach, describe, expect, it, vi } from 'vitest'
import { applyOrderMemory, clearOrderMemory, readOrderMemory, saveOrderMemory, setOrderMemoryEnabled } from '../orderMemory'

let stored
beforeEach(() => {
  stored = new Map()
  vi.stubGlobal('localStorage', { getItem: key => stored.get(key) ?? null, setItem: (key, value) => stored.set(key, value), removeItem: key => stored.delete(key) })
})

describe('本机开单记忆', () => {
  it('requires opt-in and never saves credentials or a past payment choice', () => {
    expect(saveOrderMemory(1, { boss_contact: 'id1' })).toBe(false)
    setOrderMemoryEnabled(1, true)
    saveOrderMemory(1, { game_id: 7, service_type: ' 陪玩 ', boss_contact: ' id1 ', server: '微信区', game_password: 'secret', game_account: 'account', notes: 'private', coupon_id: 1, price: 100, designated_booster_id: 9, attachments: ['private'] })
    expect(readOrderMemory(1)).toEqual({ enabled: true, fields: { game_id: 7, service_type: '陪玩', boss_contact: 'id1', server: '微信区' } })
    expect(JSON.stringify([...stored.values()])).not.toContain('secret')
  })
  it('isolates users and refuses anonymous saves', () => {
    setOrderMemoryEnabled(1, true)
    saveOrderMemory(1, { boss_contact: 'first' })
    expect(readOrderMemory(2).fields).toEqual({})
    expect(setOrderMemoryEnabled(null, true)).toBe(false)
  })
  it('keeps original order and current user input ahead of memory', () => {
    setOrderMemoryEnabled(1, true)
    saveOrderMemory(1, { boss_contact: 'saved', game_id: 7, server: 'QQ区' })
    const form = { boss_contact: 'original-order', game_id: null, server: '', sku_id: 5 }
    applyOrderMemory(1, form)
    expect(form).toEqual({ boss_contact: 'original-order', game_id: 7, server: 'QQ区', sku_id: 5 })
  })
  it('migrates legacy memory and clears both sources without resurrecting it', () => {
    stored.set('publish_boss_contact:1', 'legacy')
    expect(readOrderMemory(1).fields.boss_contact).toBe('legacy')
    expect(clearOrderMemory(1)).toBe(true)
    expect(stored.has('publish_boss_contact:1')).toBe(false)
    expect(readOrderMemory(1)).toEqual({ enabled: false, fields: {} })
  })
  it('turning off memory clears saved values and prevents future saves', () => {
    setOrderMemoryEnabled(1, true)
    saveOrderMemory(1, { boss_contact: 'id' })
    setOrderMemoryEnabled(1, false)
    expect(saveOrderMemory(1, { boss_contact: 'new' })).toBe(false)
    expect(readOrderMemory(1).fields).toEqual({})
  })
  it('handles corrupted or blocked storage without blocking ordering', () => {
    stored.set('order.memory.1', 'bad-json')
    expect(readOrderMemory(1).enabled).toBe(false)
    vi.stubGlobal('localStorage', { getItem() { throw Error('blocked') }, setItem() { throw Error('blocked') } })
    expect(readOrderMemory(1).fields).toEqual({})
    expect(setOrderMemoryEnabled(1, true)).toBe(false)
    expect(clearOrderMemory(1)).toBe(false)
  })
  it('removes cleared fields and validates fields loaded from storage', () => {
    setOrderMemoryEnabled(1, true)
    saveOrderMemory(1, { server: 'old', boss_contact: 'x'.repeat(65), game_id: -5 })
    saveOrderMemory(1, { server: '' })
    expect(readOrderMemory(1).fields).toEqual({})
  })
})
