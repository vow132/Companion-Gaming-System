import { ref } from 'vue'
import { formatPrice } from '@/utils/display'
import { createFundRequestKey } from '@/utils/fundRequestKey'

/** Role-scoped wallet adjustment validation and submission. */
export function useAdminWalletAdjustments(context) {
  const { adminUsers } = context

  const adjustForm = ref({ user_id: '', amount: '', reason: '', requestKey: createFundRequestKey() })

  const adjustMessage = ref({ type: '', text: '' })

  // ── 钱包调账 ──

  async function submitAdjust() {
    if (context.submittingKey.value === 'wallet-adjust') return
    adjustMessage.value = { type: '', text: '' }

    const userId = Number(adjustForm.value.user_id)
    const amount = Number(adjustForm.value.amount)

    if (!adjustForm.value.user_id || !Number.isInteger(userId) || userId <= 0) {
      adjustMessage.value = { type: 'error', text: '请输入有效的用户 ID' }
      return
    }
    if (adjustForm.value.amount === '' || !Number.isFinite(amount) || amount === 0) {
      adjustMessage.value = { type: 'error', text: '金额不能为 0（正数充值、负数扣减）' }
      return
    }
    if (!adjustForm.value.reason.trim()) {
      adjustMessage.value = { type: 'error', text: '请填写调账原因' }
      return
    }

    context.submittingKey.value = 'wallet-adjust'
    const result = await adminUsers.confirmAdjustment(userId, amount, adjustForm.value.reason.trim(), 'balance', adjustForm.value.requestKey)
    if (result.cancelled) { context.submittingKey.value = ''; return }
    if (result.success) {
      adjustMessage.value = {
        type: 'success',
        text: result.data?.approval_id ? result.data.message : `用户 #${userId} 调账成功（${amount > 0 ? '+' : ''}${formatPrice(amount)}）`,
      }
      adjustForm.value = { user_id: '', amount: '', reason: '', requestKey: createFundRequestKey() }
    } else {
      adjustMessage.value = { type: 'error', text: result.error || '调账失败' }
    }
    context.submittingKey.value = ''
  }

  // ── 错误信息格式化（后端 detail 可能是字符串，也可能是 422 校验数组）──

  function formatApiError(value) {
    if (Array.isArray(value)) {
      return value
        .map((item, index) => `${index + 1}. ${item?.msg || JSON.stringify(item)}`)
        .join('；')
    }
    return value
  }

  return {
    adjustForm,
    adjustMessage,
    submitAdjust,
    formatApiError
  }
}
