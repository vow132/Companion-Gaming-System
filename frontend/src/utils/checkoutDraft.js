// 同一标签页从支付网关返回时恢复商品结算，目的地只由商品 ID 构造。
const key = 'product-checkout-draft'
const lifetime = 30 * 60 * 1000

export function saveCheckoutDraft(userId, productId, form, couponId, sourceOrderId = null) {
  const { sku_id, quantity, designated_booster_id, boss_contact, server, notes } = form
  try {
    sessionStorage.setItem(key, JSON.stringify({
      userId, productId, couponId, sourceOrderId, expiresAt: Date.now() + lifetime,
      form: { sku_id, quantity, designated_booster_id, boss_contact, server, notes },
    }))
  } catch { /* 浏览器禁用存储时，仍能充值 */ }
}

export function checkoutDraft(userId) {
  try {
    const draft = JSON.parse(sessionStorage.getItem(key))
    if (draft?.userId === userId && Number.isSafeInteger(draft.productId) && draft.productId > 0 && draft.expiresAt > Date.now()) return draft
  } catch { /* 草稿损坏或不可用 */ }
  return null
}

export function setCheckoutTrade(userId, tradeNo) {
  const draft = checkoutDraft(userId)
  if (draft) {
    try { sessionStorage.setItem(key, JSON.stringify({ ...draft, tradeNo })) } catch { /* 存储不可用 */ }
  }
}

export function clearCheckoutDraft() {
  try { sessionStorage.removeItem(key) } catch { /* 存储不可用 */ }
}
