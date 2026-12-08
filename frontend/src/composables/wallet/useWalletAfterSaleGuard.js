import { computed, ref } from 'vue'
import { buildAfterSaleAssistMessage } from '@/utils/afterSaleAssist'

/** After-sale withdrawal guard and administrator contact. */
export function useWalletAfterSaleGuard(context) {
  const { authStore, afterSalesStore, chatStore, router } = context

  // 售后进行中冻结提现：打手有 PENDING 售后时禁用提交。
  // 双保险：列表拉到的进行中售后 + 提交时后端返回同样文案（列表竞态未刷新到）。
  const afterSaleBlockedByServer = ref(false)

  const afterSaleWithdrawBlocked = computed(() =>
    !authStore.isAdmin
    && (afterSalesStore.hasPendingBoosterAfterSale || afterSaleBlockedByServer.value)
  )

  async function fetchAfterSaleGuard() {
    // 管理员无打手提现场景，/after-sales/mine 对管理员无意义，跳过
    if (!authStore.isBooster) return
    await afterSalesStore.fetchMyAfterSales({ role: 'booster', status: 'pending' })
  }

  // 售后兜底：暂时联系不上发单人时，从冻结提示条直达平台管理员会话，
  // 预填售后案情（金额取自进行中售后记录）。与 store 的
  // hasPendingBoosterAfterSale 同判据：PENDING 即进行中。
  const pendingAfterSale = computed(() => (
    afterSalesStore.myAfterSales.find((item) => item?.status === 'PENDING') || null
  ))

  const afterSaleAssistLoading = ref(false)

  async function contactPlatformForAfterSale() {
    const pending = pendingAfterSale.value
    if (!pending || afterSaleAssistLoading.value) {
      return
    }
    afterSaleAssistLoading.value = true
    try {
      const result = await chatStore.startAdminConversation({
        presetMessage: buildAfterSaleAssistMessage({ orderId: pending.order_id, amount: pending.amount }),
      })
      if (result.success && result.data) {
        router.push({ name: 'chat-detail', params: { id: result.data.id } })
      } else if (result.success) {
        // stale：会话其实已在服务端创建成功，只是本地会话上下文已切换
        context.withdrawMessage.value = { type: 'info', text: '会话已创建，请到消息中心查看' }
      } else {
        context.withdrawMessage.value = { type: 'error', text: result.error || '联系平台失败，请稍后重试' }
      }
    } catch (err) {
      context.withdrawMessage.value = { type: 'error', text: err?.message || '联系平台失败，请稍后重试' }
    } finally {
      afterSaleAssistLoading.value = false
    }
  }

  return {
    afterSaleBlockedByServer,
    afterSaleWithdrawBlocked,
    fetchAfterSaleGuard,
    pendingAfterSale,
    afterSaleAssistLoading,
    contactPlatformForAfterSale
  }
}
