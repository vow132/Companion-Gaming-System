import { createApp } from 'vue'
import { createPinia, defineStore } from 'pinia'
import { describe, it, expect } from 'vitest'
import { clearPrivateSession, privateStoreIsolation } from '../privateSession'
import { completePurchase, serviceAmount, usePurchaseIntent } from '../purchaseIntent'

describe('老板购买', () => {
  it('按订单或半小时计价，边界与服务端人民币分相同', () => {
    expect(serviceAmount('0.10', 3, 'HOUR')).toBe(0.30)
    expect(serviceAmount('1.01', 1.5, 'HOUR')).toBe(1.52)
    expect(serviceAmount('1.03', 1.5, 'HOUR')).toBe(1.54)
    expect(serviceAmount('3.50', 4, 'ORDER')).toBe(3.50)
  })
  it('重试复用单次下单编号，第二个账号和下一笔购买分别独立', () => {
    const first = usePurchaseIntent(11, 'product', 20, 10, 20)
    expect(first).toMatchObject({ unit_price: '10.00', payable: '20.00' })
    expect(usePurchaseIntent(11, 'product', 20, 10, 20).intent_id).toBe(first.intent_id)
    expect(usePurchaseIntent(12, 'product', 20, 10, 20).intent_id).not.toBe(first.intent_id)
    completePurchase(11, 'product', 20)
    expect(usePurchaseIntent(11, 'product', 20, 10, 20).intent_id).not.toBe(first.intent_id)
  })
  it('清空已加载的老板订单、钱包余额和缓存状态', () => {
    const pinia = createPinia().use(privateStoreIsolation)
    createApp({}).use(pinia)
    const wallet = defineStore('wallet', { state: () => ({ balance: null, transactions: [] }) })(pinia)
    const orders = defineStore('orders', { state: () => ({ detail: null }) })(pinia)
    wallet.balance = '654.32'
    wallet.transactions.push({ id: 99 })
    orders.detail = { id: 100, contact: 'private' }
    clearPrivateSession()
    expect(wallet.balance).toBeNull()
    expect(wallet.transactions).toEqual([])
    expect(orders.detail).toBeNull()
    orders.$dispose()
    wallet.$dispose()
  })
})
