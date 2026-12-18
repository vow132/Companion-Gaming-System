import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { checkoutDraft, clearCheckoutDraft, saveCheckoutDraft, setCheckoutTrade } from '../checkoutDraft'

describe('商品结算充值草稿', () => {
  beforeEach(() => {
    const storage = new Map()
    vi.stubGlobal('sessionStorage', {
      getItem: (key) => storage.get(key) ?? null,
      setItem: (key, value) => storage.set(key, value),
      removeItem: (key) => storage.delete(key),
    })
    vi.useFakeTimers()
  })
  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  it('仅恢复当前用户的非敏感字段和本次支付单号', () => {
    saveCheckoutDraft(8, 31, { sku_id: 14, quantity: 2, game_account: 'account', game_password: 'secret' }, 1)
    setCheckoutTrade(9, 'other-user')
    expect(checkoutDraft(9)).toBeNull()
    expect(checkoutDraft(8).tradeNo).toBeUndefined()
    setCheckoutTrade(8, 'payment-1')
    expect(checkoutDraft(8)).toMatchObject({ productId: 31, couponId: 1, tradeNo: 'payment-1' })
    expect(checkoutDraft(8).form).toEqual({ sku_id: 14, quantity: 2 })
    clearCheckoutDraft()
    expect(checkoutDraft(8)).toBeNull()
  })

  it('充值和主动查单后保留续单来源，切换用户不会恢复该来源', () => {
    saveCheckoutDraft(8, 31, { sku_id: 14, quantity: 2, game_password: 'secret' }, null, 72)
    setCheckoutTrade(8, 'payment-repeat')
    expect(checkoutDraft(8)).toMatchObject({ sourceOrderId: 72, productId: 31, tradeNo: 'payment-repeat' })
    expect(checkoutDraft(8).form).not.toHaveProperty('game_password')
    expect(checkoutDraft(9)).toBeNull()
  })

  it('30 分钟后的旧订单和无效商品 ID 不能用于回跳', () => {
    saveCheckoutDraft(8, 31, {}, null)
    vi.advanceTimersByTime(30 * 60 * 1000)
    expect(checkoutDraft(8)).toBeNull()
    saveCheckoutDraft(8, '//external.example', {}, null)
    expect(checkoutDraft(8)).toBeNull()
  })
})
