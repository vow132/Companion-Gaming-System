import { computed, ref, watch } from 'vue'
import api from '@/utils/api'
import { usePurchaseIntent, completePurchase } from '@/utils/purchaseIntent'

export function tipAmount(value) {
  const text = String(value ?? '').trim()
  if (!/^\d+(\.\d{1,2})?$/.test(text)) return null
  const cents = Math.round(Number(text) * 100)
  return Number.isSafeInteger(cents) && cents >= 1 && cents <= 50000 ? (cents / 100).toFixed(2) : null
}

/** Server-authoritative recipients, isolated history, and frozen retry payload. */
export function useOrderTips(order, user, client = api) {
  const gate = ref(null), history = ref([]), total = ref(0), page = ref(1), loading = ref(false)
  const loadError = ref(''), error = ref(''), success = ref(''), open = ref(false), confirming = ref(false)
  const submitting = ref(false), recipientId = ref(''), amount = ref('10.00'), snapshot = ref(null), uncertain = ref(false), conflict = ref(false)
  let generation = 0
  const isOwner = computed(() => Number(order.value?.user_id) === Number(user.value?.id))
  const visible = computed(() => Boolean(order.value && user.value && (isOwner.value || user.value.role === 'ADMIN' ||
    Number(order.value.booster_id) === Number(user.value.id) || order.value.my_claim)))
  const canReview = computed(() => !submitting.value && gate.value?.can_tip && tipAmount(amount.value) !== null &&
    gate.value.recipients.some(item => Number(item.id) === Number(recipientId.value)))

  async function load(nextPage = page.value) {
    if (!visible.value) return
    const seq = ++generation, id = order.value.id
    loading.value = true
    loadError.value = ''
    const results = await Promise.allSettled([client.get(`/orders/${id}/tip-eligibility`),
      client.get(`/orders/${id}/tips`, { params: { page: nextPage, page_size: 20 } })])
    if (seq !== generation) return
    if (results[0].status === 'fulfilled') gate.value = results[0].value.data
    else { gate.value = null; loadError.value = results[0].reason?.message || '打赏资格加载失败，请重试。' }
    if (results[1].status === 'fulfilled') {
      history.value = results[1].value.data.items || []
      total.value = results[1].value.data.total || 0
      page.value = nextPage
    } else loadError.value = results[1].reason?.message || '打赏记录加载失败，请重试。'
    loading.value = false
  }
  async function start() {
    error.value = ''; success.value = ''
    if (snapshot.value && uncertain.value) { open.value = true; confirming.value = true; return }
    completePurchase(user.value.id, 'tip', order.value.id)
    conflict.value = false
    await load()
    if (!gate.value?.can_tip) { error.value = gate.value?.reason || loadError.value || '当前不能打赏。'; return }
    recipientId.value = String(gate.value.recipients[0]?.id || '')
    confirming.value = false; snapshot.value = null; open.value = true
  }
  function review() {
    if (!canReview.value) { error.value = '请选择该单已完成服务的达人，金额为 0.01–500 元且最多两位小数。'; return }
    const value = tipAmount(amount.value), buyer = user.value.id, orderId = order.value.id
    const intent = usePurchaseIntent(buyer, 'tip', orderId, value, value)
    snapshot.value = { orderId, buyer, name: gate.value.recipients.find(item => Number(item.id) === Number(recipientId.value)).name,
      payload: { recipient_id: Number(recipientId.value), amount: value, idempotency_key: intent.intent_id } }
    confirming.value = true; error.value = ''
  }
  function edit() {
    if (submitting.value || uncertain.value) return
    if (snapshot.value) completePurchase(snapshot.value.buyer, 'tip', snapshot.value.orderId)
    snapshot.value = null; confirming.value = false; error.value = ''; conflict.value = false
  }
  function cancel() {
    if (submitting.value) return
    open.value = false
    if (uncertain.value) return
    completePurchase(user.value.id, 'tip', order.value.id)
    snapshot.value = null; confirming.value = false; error.value = ''; conflict.value = false
  }
  async function submit() {
    if (submitting.value || !snapshot.value) return
    const frozen = snapshot.value
    submitting.value = true; error.value = ''
    try {
      const { data } = await client.post(`/orders/${frozen.orderId}/tips`, frozen.payload)
      if (snapshot.value !== frozen || Number(user.value?.id) !== Number(frozen.buyer)) return
      completePurchase(frozen.buyer, 'tip', frozen.orderId)
      snapshot.value = null; uncertain.value = false; open.value = false
      success.value = `已打赏 ${frozen.name} ¥${Number(data.amount).toFixed(2)}，达人已到账。`
      await load(1)
      return data
    } catch (failure) {
      if (snapshot.value !== frozen) return
      uncertain.value = uncertain.value || !failure.status || failure.status >= 500
      conflict.value = !uncertain.value && failure.status === 409
      error.value = uncertain.value ? '打赏结果暂未确认，请重试同一笔打赏；重复请求不会重复扣款。' :
        (conflict.value ? `${failure.message || '该请求已提交。'} 请先核对打赏记录，再重置请求发起新打赏。` :
          (failure.message || '打赏失败，请重新核对订单和余额。'))
    } finally {
      if (snapshot.value === frozen || !snapshot.value) submitting.value = false
    }
  }
  watch(() => [order.value?.id, user.value?.id], () => {
    generation += 1; gate.value = null; history.value = []; total.value = 0; page.value = 1
    open.value = false; confirming.value = false; submitting.value = false; uncertain.value = false; conflict.value = false; snapshot.value = null
    error.value = ''; success.value = ''; loadError.value = ''; loading.value = false
    if (visible.value) load(1)
  }, { immediate: true })
  watch(() => [order.value?.status, order.value?.after_sale_pending, order.value?.my_claim?.status], () => load())
  return { gate, history, total, page, loading, loadError, error, success, open, confirming, submitting,
    recipientId, amount, snapshot, uncertain, conflict, isOwner, visible, canReview, load, start, review, edit, cancel, submit }
}
