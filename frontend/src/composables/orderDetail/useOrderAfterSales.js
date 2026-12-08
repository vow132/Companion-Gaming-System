import { computed, ref } from 'vue'

/** Publisher eligibility, withdrawal and booster refund completion refresh. */
export function useOrderAfterSales(context) {
  const { ordersStore, router, authStore, afterSalesStore } = context

  // 售后兜底：打手视角且本单有进行中售后时，展示「售后处理中」入口，
  // 打开弹窗查看案情并处理（同意退款 / 联系平台协助，弹窗内自行拉取售后数据）。
  const showAfterSaleAssist = computed(() => (
    context.isBooster.value && !context.isOwner.value && context.order.value?.after_sale_pending === true
  ))

  // 售后处理中弹窗（打手侧）
  const showAfterSaleModal = ref(false)

  // 同意退款成功：静默刷新订单详情（after_sale_pending 等标记由接口重算）。
  // fetchOrder 必须 silent：非静默会把全局 loading 置真，叠加后端广播
  // order_state_changed 触发的静默刷新后请求序号 +1，非静默请求回来时
  // 序号不匹配、loading 永不复位，整页卡死在骨架屏（白屏）。
  function onAfterSaleAccepted({ nonMonetary }) {
    const orderId = context.order.value?.id
    if (orderId != null) {
      ordersStore.fetchOrder(orderId, { silent: true }).catch(() => {})
    }
    context.successMessage.value = nonMonetary ? '服务诉求已处理，售后结案' : '已同意退款，款项已划给老板，售后结案'
  }

  // ── 老板侧售后入口（原「我的派单」列表卡片迁入，2026-10-18）──────────────
  // 一单一裁：已有 APPROVED 售后的订单不能再发起（后端 400），但列表/详情接口
  // 只给 after_sale_pending（仅 PENDING），无法区分「从没申请过」与「已裁定过」。
  // 这里按需补拉一次该单售后记录（复用既有 GET /orders/{id}/after-sales），
  // 避免老板点进申请页、填完表单才被拒。拉不到时按「无已裁定售后」处理，
  // 后端那层校验仍是最终权威。
  const afterSaleApproved = ref(false)

  const otherAfterSaleEligible = ref(false)

  // 售后处理中弹窗（老板侧）：查看案情 / 撤回售后
  const showAfterSaleStatusModal = ref(false)

  // 售后申请：已完成或已取消单可发起（路由见 router/index.js afterSaleApply）。
  // 已取消但从未被接单的订单不在此处额外拦截：是否能申请由后端判定并以
  // 400 提示为准，避免前端规则与后端分成/责任口径不一致。
  function returnToOrderList() {
    const back = window.history.state?.back
    if (typeof back === 'string' && back.startsWith('/') && !back.startsWith('//')
        && ['orders', 'boss-orders', 'hall'].includes(router.resolve(back).name)) {
      router.back()
      return
    }
    router.push({ name: authStore.isBoss ? 'boss-orders' : 'orders' })
  }

  function goToAfterSaleApply(orderId) {
    router.push({ name: 'afterSaleApply', params: { id: orderId } })
  }

  async function refreshAfterSaleGate(orderId = context.order.value?.id) {
    // 非老板、非已完成/已取消没有售后入口；PENDING 与 APPROVED 互斥，进行中时无需再拉
    const status = context.order.value?.status
    otherAfterSaleEligible.value = false
    if (!context.isOwner.value || orderId == null || (status !== 'COMPLETED' && status !== 'CANCELLED')) {
      afterSaleApproved.value = false
      return
    }
    const multiple = Number(context.order.value?.max_claims) > 1 || status === 'CANCELLED'
    if (context.order.value?.after_sale_pending && !multiple) {
      afterSaleApproved.value = false
      return
    }
    const result = await afterSalesStore.fetchOrderAfterSales(orderId)
    // 期间换单/换号：丢弃不属于当前订单的结果
    if (String(context.order.value?.id) !== String(orderId)) return
    if (!result.success) return
    const cases = result.data || []
    if (multiple) {
      const claims = Number(ordersStore.claimsOrderId) === Number(orderId)
        ? { success: true, data: ordersStore.claims } : await ordersStore.fetchClaims(orderId)
      if (String(context.order.value?.id) !== String(orderId) || !claims.success) return
      const active = (claims.data || []).filter((c) => ['SETTLED', 'CANCELLED'].includes(c.status) || status === 'CANCELLED')
      const resolved = new Set(cases.filter((item) => (item.status === 'APPROVED' && Number(item.amount) > 0) || item.status === 'PENDING').map((item) => item.booster_id))
      otherAfterSaleEligible.value = active.some((c) => !resolved.has(c.booster_id))
      if (active.length) {
        afterSaleApproved.value = !context.order.value.after_sale_pending && !otherAfterSaleEligible.value
        return
      }
    }
    afterSaleApproved.value = !context.order.value.after_sale_pending && cases.some((item) => item.status === 'APPROVED' && Number(item.amount) > 0)
  }

  // 撤回成功：售后由 PENDING 转 CLOSED，需同时刷新订单标记与「已裁定」判据
  function onAfterSaleWithdrawn() {
    const orderId = context.order.value?.id
    if (orderId == null) return
    ordersStore.fetchOrder(orderId, { silent: true })
      .then(() => refreshAfterSaleGate(orderId))
      .catch(() => {})
  }

  return {
    showAfterSaleAssist,
    showAfterSaleModal,
    onAfterSaleAccepted,
    afterSaleApproved,
    otherAfterSaleEligible,
    showAfterSaleStatusModal,
    returnToOrderList,
    goToAfterSaleApply,
    refreshAfterSaleGate,
    onAfterSaleWithdrawn
  }
}
