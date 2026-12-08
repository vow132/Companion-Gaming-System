

/** Rebuild/repeat and cancellation navigation. */
export function useOrderDetailNavigation(context) {
  const { router, ordersStore } = context

  // 重建 / 续单：带原单 ID 与模式进创建页预填（见 OrderCreate.vue）
  function rebuildOrder(orderId) {
    router.push({ path: '/orders/create', query: { recycle: String(orderId), mode: 'rebuild' } })
  }

  function repeatOrder(orderId) {
    router.push({ path: '/orders/create', query: { recycle: String(orderId), mode: 'repeat' } })
  }

  async function handleCancel() {
    if (!window.confirm('确定取消这条订单吗？')) {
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
