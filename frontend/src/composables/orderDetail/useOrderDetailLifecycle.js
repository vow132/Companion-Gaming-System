import { onBeforeUnmount, onMounted, watch } from 'vue'
import { serverNow } from '@/utils/display'

/** Route snapshot loading, stale-response guards, broadcasts and clock teardown. */
export function useOrderDetailLifecycle(context) {
  const { ordersStore, props, chatStore } = context

  async function loadDetail(orderId) {
    const loadSeq = ++context.detailLoadSeq
    context.resetReviewForm()
    context.reviewsLoadSeq += 1
    context.reviews.value = []
    context.errorMessage.value = ''
    context.successMessage.value = ''
    context.showPayoutModal.value = false
    // 换单先复位「一单一裁」判据：否则上一单的已裁定态会短暂禁用新单的售后按钮
    context.afterSaleApproved.value = false

    // 命中缓存（详情快照或列表卡片）就先把页面铺满再静默补全：跨境链路上详情
    // 请求要 1-2 秒，整页骨架屏在老板眼里就是「点开一片白」。
    const primed = ordersStore.primeOrderDetail(orderId)
    if (!primed) {
      ordersStore.clearCurrentOrder()
    }
    context.detailGone.value = false
    context.detailLoading.value = !primed

    let result
    try {
      result = await ordersStore.fetchOrder(orderId, primed ? { silent: true } : {})
      if (loadSeq !== context.detailLoadSeq || String(props.id) !== String(orderId) || result.stale) {
        return
      }
      if (!result.success) {
        // 403/404 是权威的"此单对你已不可见"（被抢走/下架/名额满）：丢掉大厅
        // 缓存预填的陈旧快照，整页切到"已接走"态，别留一个还能点的接手按钮。
        if (result.status === 403 || result.status === 404) {
          ordersStore.clearCurrentOrder()
          context.detailGone.value = true
        }
        return
      }

      await Promise.all([
        context.fetchReviews(orderId, loadSeq),
        context.loadClaims(orderId, loadSeq),
      ])
      if (loadSeq !== context.detailLoadSeq || String(props.id) !== String(orderId)) {
        return
      }
      // 报名名单就绪后再拉协商记录：myClaim 的回退来源此时才可用
      await context.loadCancelRequests(orderId, loadSeq)
      // 售后「一单一裁」判据：不阻塞首屏（骨架屏不等它），失败按可申请处理，
      // 后端 create 校验仍是最终权威。
      if (loadSeq === context.detailLoadSeq) {
        context.refreshAfterSaleGate(orderId).catch(() => {})
      }
    } finally {
      // 只有最新一次加载能收起骨架，避免慢响应把新页面的骨架提前关掉
      if (loadSeq === context.detailLoadSeq) {
        context.detailLoading.value = false
      }
    }
  }

  // 手机解锁/切回应用时定时器刚从冻结中恢复：立刻校准时钟基准，别让接单
  // 按钮因为 displayTime 落后而多禁用一两秒（禁用条件本身是时间差计算）。
  function handleDetailVisibility() {
    if (document.visibilityState === 'visible') {
      context.now.value = serverNow()
    }
  }

  function installOrderDetailLifecycleEffects() {
    watch(
      () => props.id,
      (orderId) => {
        // 换单时清掉上一单的本地等待补时，避免把闸门禁用态带到另一张单上。
        context.acceptGateOverrideUntil.value = 0
        // 换单时关闭上一单的悬浮聊天窗，避免浮窗仍指向旧订单会话。
        context.chatFloatingOpen.value = false
        loadDetail(orderId).catch(() => {})
      },
      { immediate: true }
    )
    
    // 订单状态广播（别人抢单/取消/派单/名额变化）：详情页快照原本只在挂载时
    // 拉一次，停留再久也不会更新，用户就会拿着过期数据点「接手订单」然后吃一个
    // "订单已被抢走"。这里订阅 WS 事件静默刷新（不切全局 loading，避免整页骨架屏）。
    watch(() => chatStore.lastOrderStateChange, (change) => {
      if (!change) return
      if (Number(change.order_id) !== Number(props.id)) return
      if (!context.order.value) return
      ordersStore.fetchOrder(props.id, { silent: true }).then((result) => {
        if (result.success && !result.stale) {
          context.loadClaims()
          // 售后结案（管理员裁定 / 打手同意退款）也是订单状态变化：重算一单一裁判据
          context.refreshAfterSaleGate(props.id).catch(() => {})
        }
      }).catch(() => {})
    })
    
    onMounted(() => {
      if (!context.claimCountdownTimer) {
        context.claimCountdownTimer = window.setInterval(() => {
          context.now.value = serverNow()
        }, 1000)
      }
      document.addEventListener('visibilitychange', handleDetailVisibility)
      window.addEventListener('focus', handleDetailVisibility)
    })
    
    onBeforeUnmount(() => {
      context.detailLoadSeq += 1
      context.reviewsLoadSeq += 1
      ordersStore.clearCurrentOrder()
      document.removeEventListener('visibilitychange', handleDetailVisibility)
      window.removeEventListener('focus', handleDetailVisibility)
      if (context.claimCountdownTimer) {
        window.clearInterval(context.claimCountdownTimer)
        context.claimCountdownTimer = null
      }
    })
  }

  return {
    loadDetail,
    handleDetailVisibility,
    installOrderDetailLifecycleEffects
  }
}
