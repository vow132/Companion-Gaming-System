

import { confirmDialog } from '@/utils/dialog'

/** Rebuild/repeat and cancellation navigation. */
export function useOrderDetailNavigation(context) {
  const { router, ordersStore } = context

  // 重建 / 续单：带原单 ID 与模式进创建页预填（见 OrderCreate.vue）
  function rebuildOrder(orderId) {
    navigateFromOrder(orderId, 'rebuild')
  }

  function repeatOrder(orderId) {
    navigateFromOrder(orderId, 'repeat')
  }

  function navigateFromOrder(orderId, mode) {
    const original = context.order.value
    if (!original || Number(original.id) !== Number(orderId)) return
    if (original.order_source === 'PRODUCT') {
      if (!original.product_id) { context.errorMessage.value = '原商品已不可用，请从商品列表重新选择。'; return }
      router.push({ name: 'boss-checkout', params: { id: original.product_id }, query: {
        source_order_id: String(original.id),
        ...(mode === 'rebuild' ? { mode: 'rebuild' } : {}),
        ...(original.sku_id ? { sku: String(original.sku_id) } : {}),
        ...(mode === 'repeat' && original.booster_id ? { booster: String(original.booster_id) } : {}),
      } })
      return
    }
    if (original.order_source === 'SERVICE') {
      if (!original.service_id) { context.errorMessage.value = '原服务已不可用，请从达人服务中重新选择。'; return }
      router.push({ name: 'service-detail', params: { id: original.service_id }, query: { source_order_id: String(original.id), ...(mode === 'rebuild' ? { mode: 'rebuild' } : {}) } })
      return
    }
    router.push({ path: '/orders/create', query: { recycle: String(orderId), mode } })
  }

  async function handleCancel() {
    if (!await confirmDialog({
      title: '取消订单',
      message: '确定取消这条订单吗？',
      confirmText: '确认取消',
      tone: 'danger',
    })) {
      return
    }
    context.actionLoading.value = true
    context.errorMessage.value = ''
    context.successMessage.value = ''
    const result = await ordersStore.cancelOrder(context.order.value.id)
    if (result.success) {
      context.successMessage.value = '已取消'
    } else {
      context.errorMessage.value = result.error
    }
    context.actionLoading.value = false
  }

  return {
    rebuildOrder,
    repeatOrder,
    handleCancel
  }
}
