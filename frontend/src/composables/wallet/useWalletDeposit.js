import { computed, ref } from 'vue'
import { formatPrice } from '@/utils/display'

/** Booster deposit transfer and return eligibility. */
export function useWalletDeposit(context) {
  const { walletStore, authStore } = context

  // A customer can retain funds from a former booster role. The wallet response
  // already contains this balance; route them to the return-only deposit flow.
  const canReturnHistoricalDeposit = computed(() =>
    authStore.user?.role === 'USER' && context.balanceReady.value && Number(walletStore.wallet?.deposit_balance || 0) > 0,
  )

  // ── 保证金：可用余额转入保证金，按门槛匹配阶梯权益 ──
  const depositOverview = computed(() => walletStore.depositOverview)

  const depositForm = ref({ amount: '' })

  const depositError = ref('')

  const depositMessage = ref({ type: '', text: '' })

  const submittingDeposit = ref(false)

  // 保证金模式未开启但有余额时也要展示卡片，保证用户能把钱转回去
  const showDepositCard = computed(
    () => Boolean(depositOverview.value?.enabled) || Number(depositOverview.value?.deposit_balance || 0) > 0
  )

  const depositWaitText = computed(() => {
    const seconds = depositOverview.value?.wait_seconds
    if (seconds == null) return '—'
    return Number(seconds) === 0 ? '立即可接' : `${seconds} 秒`
  })

  const depositSettleText = computed(() => {
    const raw = depositOverview.value?.settle_hours
    // 留空（null）= 该档不承诺时长，按订单到账时效；不能当 0 显成「立即结算」
    if (raw == null || raw === '') return '按订单时效'
    const hours = Number(raw)
    if (!Number.isFinite(hours) || hours < 0) return '—'
    if (hours === 0) return '立即结算'
    if (hours < 24) return `${hours} 小时`
    if (hours % 24 === 0) return `${hours / 24} 天`
    return `${hours} 小时`
  })

  const depositTierText = computed(() => {
    const threshold = depositOverview.value?.current_threshold
    return threshold == null ? '—' : `≥ ${formatPrice(threshold)}`
  })

  async function submitDepositTransfer() {
    depositMessage.value = { type: '', text: '' }
    if (!authStore.isBooster || depositOverview.value?.return_only) {
      depositError.value = '历史保证金只能退回，当前账号不能转入保证金'
      return
    }
    const amount = Number(depositForm.value.amount)
    if (!depositForm.value.amount || !Number.isFinite(amount) || amount <= 0) {
      depositError.value = '请输入要转入的保证金金额'
      return
    }
    if (depositOverview.value && amount > Number(depositOverview.value.available_balance)) {
      depositError.value = '转入金额不能超过可用余额'
      return
    }
    depositError.value = ''
    submittingDeposit.value = true
    const result = await walletStore.transferToDeposit(amount)
    submittingDeposit.value = false
    if (!result.success) {
      depositMessage.value = { type: 'error', text: result.error || '转入保证金失败' }
      return
    }
    depositMessage.value = { type: 'success', text: '保证金已转入并冻结' }
    depositForm.value.amount = ''
    await Promise.all([walletStore.fetchDepositOverview(), walletStore.fetchWallet(), walletStore.fetchTransactions({ page: 1 }), context.fetchReviewClaims()])
  }

  async function fetchDepositData() {
    // 保证金只对打手开放，管理员接口返回 403
    if (!authStore.isBooster) return
    await walletStore.fetchDepositOverview()
  }

  const depositReturnForm = ref({ amount: '' })

  const depositReturnError = ref('')

  const submittingDepositReturn = ref(false)

  const hasDepositBalance = computed(() => Number(depositOverview.value?.deposit_balance || 0) > 0)

  async function submitDepositReturn() {
    depositMessage.value = { type: '', text: '' }
    const amount = Number(depositReturnForm.value.amount)
    if (!depositReturnForm.value.amount || !Number.isFinite(amount) || amount <= 0) {
      depositReturnError.value = '请输入要转回的保证金金额'
      return
    }
    if (amount > Number(depositOverview.value?.deposit_balance || 0)) {
      depositReturnError.value = '转回金额不能超过保证金余额'
      return
    }
    if (!depositOverview.value?.can_return) {
      depositReturnError.value = depositOverview.value?.return_block_reason || '当前不能转回余额'
      return
    }
    depositReturnError.value = ''
    submittingDepositReturn.value = true
    const result = await walletStore.transferFromDeposit(amount)
    submittingDepositReturn.value = false
    if (!result.success) {
      depositReturnError.value = result.error || '转回余额失败'
      return
    }
    depositMessage.value = { type: 'success', text: '保证金已转回可用余额' }
    depositReturnForm.value.amount = ''
    await Promise.all([walletStore.fetchDepositOverview(), walletStore.fetchWallet(), walletStore.fetchTransactions({ page: 1 }), context.fetchReviewClaims()])
  }

  return {
    canReturnHistoricalDeposit,
    depositOverview,
    depositForm,
    depositError,
    depositMessage,
    submittingDeposit,
    showDepositCard,
    depositWaitText,
    depositSettleText,
    depositTierText,
    submitDepositTransfer,
    fetchDepositData,
    depositReturnForm,
    depositReturnError,
    submittingDepositReturn,
    hasDepositBalance,
    submitDepositReturn
  }
}
