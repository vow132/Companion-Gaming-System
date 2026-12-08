import { computed, ref } from 'vue'
import api from '@/utils/api'

/** Optional invitation repayment, scoped to the current authenticated session. */
export function useInviteRecovery(context) {
  const { walletStore, authStore } = context

  const inviteRecoveryDue = ref(0)

  const inviteRecoveryBusy = ref(false)

  const inviteRecoveryError = ref('')

  const inviteRecoveryPayment = computed(() => {
    if (walletStore.walletError || walletStore.walletLoading) return 0
    const balance = Number(walletStore.wallet?.available_balance)
    if (!Number.isFinite(balance) || balance <= 0) return 0
    return Math.min(Math.round(inviteRecoveryDue.value * 100), Math.round(balance * 100)) / 100
  })

  async function fetchInviteRecovery() {
    if (authStore.isAdmin) return
    const context = authStore.getSessionContext()
    try {
      const { data } = await api.get('/marketing/invite/recovery')
      if (!authStore.isCurrentSession(context)) return
      const due = Number(data?.recovery_due)
      if (Number.isFinite(due) && due >= 0) inviteRecoveryDue.value = due
    } catch {
      // This optional explanation must not block balance and transaction loading.
    }
  }

  async function repayInviteRecovery() {
    if (inviteRecoveryBusy.value || inviteRecoveryPayment.value <= 0) return
    const context = authStore.getSessionContext()
    inviteRecoveryBusy.value = true
    inviteRecoveryError.value = ''
    try {
      const { data } = await api.post('/marketing/invite/recovery', { amount: inviteRecoveryPayment.value })
      if (!authStore.isCurrentSession(context)) return
      const due = Number(data?.recovery_due)
      if (Number.isFinite(due) && due >= 0) inviteRecoveryDue.value = due
      await Promise.all([walletStore.fetchWallet(), walletStore.fetchTransactions({ page: 1 }), walletStore.fetchQuota(), fetchInviteRecovery()])
    } catch (error) {
      if (authStore.isCurrentSession(context)) inviteRecoveryError.value = error.message || '偿还失败，请刷新余额后重试'
    } finally {
      inviteRecoveryBusy.value = false
    }
  }

  return {
    inviteRecoveryDue,
    inviteRecoveryBusy,
    inviteRecoveryError,
    inviteRecoveryPayment,
    fetchInviteRecovery,
    repayInviteRecovery
  }
}
