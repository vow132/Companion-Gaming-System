import { computed, ref } from 'vue'
import { formatPrice, serverNow } from '@/utils/display'
import { TRANSACTION_TYPE_META } from '@/stores/wallet'

/** Balances and transaction/withdrawal/recharge pagination. */
export function useWalletLedger(context) {
  const { walletStore, authStore } = context

  // 到账倒计时按秒跳动：now 用服务器校准时间（设备本地时钟可能偏差数秒）
  const now = ref(serverNow())

  let countdownTimer = null

  function balanceText(field) {
    const value = walletStore.wallet?.[field]
    return value == null ? '—' : formatPrice(value)
  }

  const balanceReady = computed(() => walletStore.wallet != null && !walletStore.walletError && !walletStore.walletLoading)

  // 统计卡＝白卡同款，仅数字颜色区分语义（文档 5 节：可用余额/提现=ink-1、冻结=warning、收入=success）
  // 老板只下单不接单：无「累计收入/累计提现」，展示老板视角的「托管中/累计消费/累计充值」
  const statCards = computed(() => (
    authStore.isBoss
      ? [
          { label: '可用余额', field: 'available_balance', valueClass: 'text-ink-1' },
          { label: '订单托管中', field: 'frozen_balance', valueClass: 'text-warning' },
          { label: '累计消费', field: 'total_spent', valueClass: 'text-ink-1' },
          { label: '累计充值', field: 'total_recharged', valueClass: 'text-success' },
        ]
      : [
          { label: '可用余额', field: 'available_balance', valueClass: 'text-ink-1' },
          { label: '冻结金额', field: 'frozen_balance', valueClass: 'text-warning' },
          { label: '累计收入', field: 'total_income', valueClass: 'text-success' },
          { label: '累计提现', field: 'total_withdrawn', valueClass: 'text-ink-1' },
        ]
  ))

  const txCategory = ref('all')

  const txCategoryOptions = computed(() => (
    authStore.isBoss
      ? [
          { value: 'all', label: '全部' },
          { value: 'spend', label: '点单消费' },
          { value: 'recharge', label: '充值入账' },
          { value: 'refund', label: '退款与退回' },
        ]
      : [
          { value: 'all', label: '全部' },
          { value: 'income', label: '接单收入' },
          { value: 'withdraw', label: '提现' },
          { value: 'recharge', label: '充值' },
        ]
  ))

  function setTxCategory(category) {
    if (txCategory.value === category) return
    txCategory.value = category
    walletStore.fetchTransactions({ page: 1, category })
  }

  const transactions = computed(() => walletStore.transactions)

  const transactionsPagination = computed(() => walletStore.transactionsPagination)

  const myWithdrawals = computed(() => walletStore.myWithdrawals)

  const myWithdrawalsPagination = computed(() => walletStore.myWithdrawalsPagination)

  const myRecharges = computed(() => walletStore.myRecharges)

  const myRechargesPagination = computed(() => walletStore.myRechargesPagination)

  function messageClass(type) {
    if (type === 'success') return 'message-success'
    if (type === 'error') return 'message-error'
    return 'message-info'
  }

  function transactionDirection(item) {
    const meta = TRANSACTION_TYPE_META[item.type]
    const amount = Number(item.amount ?? 0)
    if (!meta || meta.direction === 'auto') {
      return amount >= 0 ? 'in' : 'out'
    }
    return meta.direction
  }

  function transactionAmountText(item) {
    const amount = Math.abs(Number(item.amount ?? 0))
    return `${transactionDirection(item) === 'in' ? '+' : '-'}${formatPrice(amount)}`
  }

  function transactionAmountClass(item) {
    return transactionDirection(item) === 'in' ? 'text-success' : 'text-danger'
  }

  function handleTransactionsPage(page) {
    if (page < 1 || page > transactionsPagination.value.pages || page === transactionsPagination.value.page) {
      return
    }
    walletStore.fetchTransactions({ page, category: txCategory.value })
  }

  function handleWithdrawalsPage(page) {
    if (page < 1 || page > myWithdrawalsPagination.value.pages || page === myWithdrawalsPagination.value.page) {
      return
    }
    walletStore.fetchMyWithdrawals({ page })
  }

  async function refreshAll() {
    const tasks = [
      walletStore.fetchMyRecharges({ page: 1 }),
      context.checkCheckoutPayment(),
      walletStore.fetchWallet(),
      walletStore.fetchTransactions({ page: 1, category: txCategory.value }),
    ]
    if (authStore.isBoss) {
      tasks.push(context.fetchBossInsights?.())
    } else {
      tasks.push(
        walletStore.fetchMyWithdrawals({ page: 1 }),
        walletStore.fetchQuota(),
      )
    }
    await Promise.all(tasks)
  }

  return {
    now,
    get countdownTimer() { return countdownTimer },
    set countdownTimer(value) { countdownTimer = value },
    balanceText,
    balanceReady,
    statCards,
    txCategory,
    txCategoryOptions,
    setTxCategory,
    transactions,
    transactionsPagination,
    myWithdrawals,
    myWithdrawalsPagination,
    myRecharges,
    myRechargesPagination,
    messageClass,
    transactionDirection,
    transactionAmountText,
    transactionAmountClass,
    handleTransactionsPage,
    handleWithdrawalsPage,
    refreshAll
  }
}
