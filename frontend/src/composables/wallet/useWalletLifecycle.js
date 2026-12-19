import { onMounted, onUnmounted } from 'vue'
import { serverNow } from '@/utils/display'

/** Wallet mount, visibility payment recovery and timer cleanup. */
export function useWalletLifecycle(context) {
  const { route, authStore, router, withdrawalSettings } = context



  function installWalletLifecycleEffects() {
    onMounted(() => {
      context.walletMounted = true
      context.fetchInviteRecovery()
      document.addEventListener('visibilitychange', context.resumePaymentCheck)
      // 从接单失败弹窗「去充值」跳转过来：直接打开充值弹层，并清掉 URL 参数避免重进再弹
      if (route.query.recharge === '1' && !authStore.isAdmin) {
        context.checkoutRecharge.value = context.resumeCheckout.value?.productId === Number(route.query.checkout)
        context.openRecharge()
        // 老板端下单余额不足时会带上差额（?amount=），直接预填充值金额
        const amount = Number(route.query.amount)
        if (Number.isFinite(amount) && amount > 0) context.rechargeForm.value.amount = String(Math.ceil(amount))
        router.replace({ query: { ...route.query, recharge: undefined, amount: undefined, checkout: undefined } })
      }
      // 并行拉取：钱包数据与审核中报名单互不依赖，串行会放大远程库延迟
      // 渠道开关单独一路：拉不到（如 403）不阻塞页面，isChannelEnabled 会按默认全开兜底
      // 售后闸门同样单独一路：拉不到只当无进行中售后，不阻塞钱包页
      const initTasks = [
        context.refreshAll(),
        context.fetchReviewClaims(),
        context.fetchRechargeData(),
        context.fetchDepositData(),
        context.fetchAfterSaleGuard(),
      ]
      if (!authStore.isBoss) {
        initTasks.push(withdrawalSettings.fetchChannels())
      }
      Promise.all(initTasks)
      context.countdownTimer = window.setInterval(() => {
        context.now.value = serverNow()
      }, 1000)
    })

    onUnmounted(() => {
      context.walletMounted = false
      clearTimeout(context.paymentPollTimer)
      document.removeEventListener('visibilitychange', context.resumePaymentCheck)
      if (context.countdownTimer) window.clearInterval(context.countdownTimer)
      if (context.withdrawHighlightTimer) window.clearTimeout(context.withdrawHighlightTimer)
    })
  }

  return {
    installWalletLifecycleEffects
  }
}
