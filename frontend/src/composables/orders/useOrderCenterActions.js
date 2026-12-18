import { ref } from 'vue'
import { isPendingAfterSale } from '@/stores/afterSales'
import { buildAfterSaleAssistMessage } from '@/utils/afterSaleAssist'
import { confirmDialog } from '@/utils/dialog'

/** Quick confirmation, repeat/rebuild navigation and after-sale platform contact. */
export function useOrderCenterActions(context) {
  const { ordersStore, router, afterSalesStore, chatStore } = context

  const confirmingOrderId = ref(null)

  async function quickConfirm(order) {
    if (!await confirmDialog({
      title: '确认完成并结算',
      message: `确认订单 #${order.id} 已按约完成并结算？确认后托管款项将按规则结算。`,
      confirmText: '确认结算',
    })) return
    confirmingOrderId.value = order.id
    try {
      const result = await ordersStore.confirmOrder(order.id)
      if (!result.success) throw new Error(result.error || '确认失败')
      await context.fetchOrders()
    } catch (e) { ordersStore.error = e.message }
    finally { confirmingOrderId.value = null }
  }

  function buyAgain(order) {
    if (order.product_id) router.push({ name: 'boss-product', params: { id: order.product_id } })
    else if (order.service_id) router.push({ name: 'service-detail', params: { id: order.service_id } })
    else repeatOrder(order.id)
  }

  function goToOrder(orderId) {
    router.push({ name: 'order-detail', params: { id: orderId } })
  }

  // 重建 / 续单：把原单 ID 与模式带进创建页预填（见 OrderCreate.vue onMounted）
  function rebuildOrder(orderId) {
    router.push({ path: '/orders/create', query: { recycle: String(orderId), mode: 'rebuild' } })
  }

  // 售后申请入口 / 「售后处理中」撤回弹窗已整体迁到订单详情页操作卡
  // （老板 2026-10-18：按钮放到「重建订单」上方）。列表只保留徽标行的
  // 「售后处理中」只读标记，不再承载任何售后操作。

  // 售后兜底（仅 claims 卡片用）：打手进行中售后 → 「联系平台协助」直达管理员
  // 会话，预填案情。数据源为「我的售后」（role=booster, status=pending），
  // 按 order_id 与报名卡片匹配；金额取售后记录本身。
  function getPendingAfterSale(claim) {
    const orderId = Number(claim.order?.id || claim.order_id)
    if (!orderId) {
      return null
    }
    return afterSalesStore.myAfterSales.find(
      (item) => isPendingAfterSale(item) && Number(item.order_id) === orderId
    ) || null
  }

  const afterSaleAssistLoadingId = ref(null)

  const afterSaleAssistMessage = ref({ type: '', text: '' })

  async function contactPlatformForClaim(claim) {
    const orderId = Number(claim.order?.id || claim.order_id)
    const pending = getPendingAfterSale(claim)
    if (!orderId || !pending || afterSaleAssistLoadingId.value) {
      return
    }
    afterSaleAssistLoadingId.value = orderId
    afterSaleAssistMessage.value = { type: '', text: '' }
    try {
      const result = await chatStore.startAdminConversation({
        presetMessage: buildAfterSaleAssistMessage({ orderId, amount: pending.amount }),
      })
      if (result.success && result.data) {
        router.push({ name: 'chat-detail', params: { id: result.data.id } })
      } else if (result.success) {
        // stale：会话其实已在服务端创建成功，只是本地会话上下文已切换
        afterSaleAssistMessage.value = { type: 'info', text: '会话已创建，请到消息中心查看' }
      } else {
        afterSaleAssistMessage.value = { type: 'error', text: result.error || '联系平台失败，请稍后重试' }
      }
    } catch (err) {
      afterSaleAssistMessage.value = { type: 'error', text: err?.message || '联系平台失败，请稍后重试' }
    } finally {
      afterSaleAssistLoadingId.value = null
    }
  }

  function repeatOrder(orderId) {
    router.push({ path: '/orders/create', query: { recycle: String(orderId), mode: 'repeat' } })
  }

  return {
    confirmingOrderId,
    quickConfirm,
    buyAgain,
    goToOrder,
    rebuildOrder,
    getPendingAfterSale,
    afterSaleAssistLoadingId,
    afterSaleAssistMessage,
    contactPlatformForClaim,
    repeatOrder
  }
}
