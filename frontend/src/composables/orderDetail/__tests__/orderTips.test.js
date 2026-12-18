import { effectScope, nextTick, ref } from 'vue'
import { describe, expect, it, vi } from 'vitest'
import { readFileSync } from 'node:fs'
import { compileScript, compileTemplate, parse } from '@vue/compiler-sfc'

vi.mock('@/utils/api', () => ({ default: { get: vi.fn(), post: vi.fn() } }))
import { tipAmount, useOrderTips } from '../useOrderTips'
import { useOrderDetailNavigation } from '../useOrderDetailNavigation'
import { usePurchaseIntent } from '@/utils/purchaseIntent'

let buyer = 40
function setup(client) {
  buyer += 1
  const order = ref({ id: buyer, user_id: buyer, status: 'COMPLETED', booster_id: 2 })
  const user = ref({ id: buyer, role: 'USER' })
  const scope = effectScope()
  const tips = scope.run(() => useOrderTips(order, user, client))
  return { tips, order, user, scope }
}
function apiClient() {
  return { get: vi.fn(async path => ({ data: path.endsWith('tip-eligibility')
    ? { can_tip: true, recipients: [{ id: 2, name: '完成达人' }] }
    : { items: [{ id: 1, amount: '10.00' }], total: 1 } })), post: vi.fn() }
}

describe('balance tip behavior', () => {
  it('starts a fresh request after a reload leaves an old opaque intent behind', async () => {
    const { tips, order, user, scope } = setup(apiClient())
    const old = usePurchaseIntent(user.value.id, 'tip', order.value.id, '10.00', '10.00').intent_id
    await tips.start(); tips.review()
    expect(tips.snapshot.value.payload.idempotency_key).not.toBe(old)
    scope.stop()
  })

  it('cancels a confirmed request and creates a new key when reopened', async () => {
    const { tips, scope } = setup(apiClient())
    await tips.start(); tips.review()
    const old = tips.snapshot.value.payload.idempotency_key
    tips.cancel()
    expect(tips.open.value).toBe(false)
    expect(tips.snapshot.value).toBeNull()
    await tips.start(); tips.review()
    expect(tips.snapshot.value.payload.idempotency_key).not.toBe(old)
    scope.stop()
  })

  it('keeps an uncertain request while closing and reopening the dialog', async () => {
    const client = apiClient()
    client.post.mockRejectedValue({ status: 500 })
    const { tips, scope } = setup(client)
    await tips.start(); tips.review(); await tips.submit()
    const old = tips.snapshot.value
    tips.cancel(); await tips.start()
    expect(tips.snapshot.value).toBe(old)
    expect(tips.confirming.value).toBe(true)
    scope.stop()
  })

  it.each([429, 409])('keeps the same request uncertain after a 500 followed by %s', async status => {
    const client = apiClient()
    client.post.mockRejectedValueOnce({ status: 500 }).mockRejectedValueOnce({ status })
      .mockResolvedValueOnce({ data: { amount: '10.00' } })
    const { tips, scope } = setup(client)
    await tips.start(); tips.review()
    const frozen = tips.snapshot.value
    await tips.submit(); await tips.submit()
    expect(tips.uncertain.value).toBe(true)
    expect(tips.conflict.value).toBe(false)
    tips.edit(); tips.cancel()
    expect(tips.snapshot.value).toBe(frozen)
    await tips.start(); await tips.submit()
    expect(client.post.mock.calls.map(([, payload]) => payload.idempotency_key))
      .toEqual([frozen.payload.idempotency_key, frozen.payload.idempotency_key, frozen.payload.idempotency_key])
    expect(tips.uncertain.value).toBe(false)
    scope.stop()
  })

  it('offers a reset after an idempotency conflict and changes the next key', async () => {
    const client = apiClient()
    client.post.mockRejectedValue({ status: 409, message: '请求已提交' })
    const { tips, scope } = setup(client)
    await tips.start(); tips.review()
    const old = tips.snapshot.value.payload.idempotency_key
    await tips.submit()
    expect(tips.conflict.value).toBe(true)
    tips.edit(); tips.review()
    expect(tips.snapshot.value.payload.idempotency_key).not.toBe(old)
    scope.stop()
  })

  it('routes catalog reorders through current product or service checkout and preserves their source', () => {
    const context = { router: { push: vi.fn() }, ordersStore: {}, errorMessage: ref(''), order: ref({
      id: 12, order_source: 'PRODUCT', product_id: 3, sku_id: 4, booster_id: 5,
    }) }
    const navigation = useOrderDetailNavigation(context)
    navigation.repeatOrder(12)
    expect(context.router.push).toHaveBeenLastCalledWith({ name: 'boss-checkout', params: { id: 3 },
      query: { source_order_id: '12', sku: '4', booster: '5' } })
    navigation.rebuildOrder(12)
    expect(context.router.push).toHaveBeenLastCalledWith({ name: 'boss-checkout', params: { id: 3 },
      query: { source_order_id: '12', sku: '4', mode: 'rebuild' } })
    context.order.value = { id: 12, order_source: 'SERVICE', service_id: 8 }
    navigation.repeatOrder(12)
    expect(context.router.push).toHaveBeenLastCalledWith({ name: 'service-detail', params: { id: 8 },
      query: { source_order_id: '12' } })
    navigation.rebuildOrder(12)
    expect(context.router.push).toHaveBeenLastCalledWith({ name: 'service-detail', params: { id: 8 },
      query: { source_order_id: '12', mode: 'rebuild' } })
    context.order.value = { id: 12, order_source: 'CUSTOM' }
    navigation.repeatOrder(12)
    expect(context.router.push).toHaveBeenLastCalledWith({ path: '/orders/create', query: { recycle: '12', mode: 'repeat' } })
    context.router.push.mockClear()
    context.order.value = { id: 12, order_source: 'PRODUCT', product_id: null }
    navigation.repeatOrder(12)
    expect(context.router.push).not.toHaveBeenCalled()
    expect(context.errorMessage.value).toContain('重新选择')
  })
  it('validates cents and the 0.01–500 range without exponent or fractional cent input', () => {
    expect(tipAmount('0.01')).toBe('0.01')
    expect(tipAmount('500')).toBe('500.00')
    expect(tipAmount('10.2')).toBe('10.20')
    for (const bad of ['', '0', '-1', '500.01', '0.001', '1e2', 'NaN', 'Infinity']) expect(tipAmount(bad)).toBeNull()
  })

  it('freezes recipient, amount and key and suppresses a second submit while pending', async () => {
    const client = apiClient()
    let resolve
    client.post.mockImplementation(() => new Promise(done => { resolve = done }))
    const { tips, scope } = setup(client)
    await tips.start(); tips.review()
    const first = tips.submit()
    tips.amount.value = '30.00'; tips.recipientId.value = '9'
    await tips.submit()
    expect(client.post).toHaveBeenCalledTimes(1)
    expect(client.post.mock.calls[0][1]).toMatchObject({ amount: '10.00', recipient_id: 2 })
    resolve({ data: { amount: '10.00' } })
    await first
    expect(tips.success.value).toContain('达人已到账')
    expect(tips.open.value).toBe(false)
    scope.stop()
  })

  it('retries the exact request on an uncertain network result and prevents editing it', async () => {
    const client = apiClient()
    client.post.mockRejectedValueOnce({ message: 'Network Error' }).mockResolvedValueOnce({ data: { amount: '10.00' } })
    const { tips, scope } = setup(client)
    await tips.start(); tips.review()
    const before = tips.snapshot.value
    await tips.submit()
    expect(tips.uncertain.value).toBe(true)
    expect(tips.error.value).toContain('不会重复扣款')
    tips.edit()
    expect(tips.snapshot.value).toBe(before)
    await tips.submit()
    expect(client.post.mock.calls[0][1]).toEqual(client.post.mock.calls[1][1])
    expect(tips.snapshot.value).toBeNull()
    scope.stop()
  })

  it('shows a server rejection and allows correcting a definitively failed request', async () => {
    const client = apiClient()
    client.post.mockRejectedValue({ status: 400, message: '余额不足，资金操作已取消' })
    const { tips, scope } = setup(client)
    await tips.start(); tips.review(); await tips.submit()
    expect(tips.error.value).toContain('余额不足')
    expect(tips.uncertain.value).toBe(false)
    tips.edit()
    expect(tips.confirming.value).toBe(false)
    expect(tips.snapshot.value).toBeNull()
    scope.stop()
  })

  it('uses the latest server eligibility before opening a new tip', async () => {
    const client = apiClient()
    client.get.mockImplementation(async path => ({ data: path.endsWith('tip-eligibility')
      ? { can_tip: false, reason: '订单售后处理中', recipients: [] } : { items: [], total: 0 } }))
    const { tips, scope } = setup(client)
    await tips.start()
    expect(tips.open.value).toBe(false)
    expect(tips.error.value).toContain('售后')
    expect(tips.canReview.value).toBe(false)
    scope.stop()
  })

  it('clears order and account state and discards an older history response', async () => {
    const client = apiClient()
    const pending = []
    client.get.mockImplementation(() => new Promise(resolve => pending.push(resolve)))
    const { tips, order, user, scope } = setup(client)
    tips.error.value = '上一单错误'; tips.success.value = '上一笔打赏'; tips.open.value = true
    order.value = { id: 999, user_id: 999, status: 'COMPLETED' }; user.value = { id: 999, role: 'USER' }
    await nextTick()
    expect(tips.history.value).toEqual([])
    expect(tips.error.value).toBe('')
    expect(tips.success.value).toBe('')
    expect(tips.open.value).toBe(false)
    pending[0]({ data: { can_tip: true, recipients: [{ id: 2 }] } })
    pending[1]({ data: { items: [{ id: 'old' }], total: 1 } })
    await Promise.resolve(); await Promise.resolve()
    expect(tips.history.value).toEqual([])
    scope.stop()
  })

  it('does not expose an unrelated user history panel', () => {
    const client = apiClient(), scope = effectScope()
    const tips = scope.run(() => useOrderTips(ref({ id: 8, user_id: 1, booster_id: 2 }), ref({ id: 3, role: 'USER' }), client))
    expect(tips.visible.value).toBe(false)
    expect(client.get).not.toHaveBeenCalled()
    scope.stop()
  })

  it('compiles the responsive customer and admin panels and explains the zero fee and refund rule', () => {
    for (const path of ['../../../components/order/OrderTipsPanel.vue', '../../../components/admin/AdminOrderTips.vue']) {
      const source = readFileSync(new URL(path, import.meta.url), 'utf8')
      const { descriptor, errors } = parse(source)
      expect(errors).toEqual([])
      const script = compileScript(descriptor, { id: path })
      const template = compileTemplate({ source: descriptor.template.content, id: path, filename: path,
        compilerOptions: { bindingMetadata: script.bindings } })
      expect(template.errors).toEqual([])
      expect(source).toContain('min-h-11')
      expect(source).toContain('服务费')
    }
    const panel = readFileSync(new URL('../../../components/order/OrderTipsPanel.vue', import.meta.url), 'utf8')
    expect(panel).toContain('达人到账金额')
    expect(panel).toContain('¥0.00')
    expect(panel).toContain('原订单退款不会自动退回打赏')
    expect(panel).toContain('不使用优惠券')
    expect(panel).toContain('role="dialog"')
    expect(panel).toContain('role="alert"')
  })
})
