import { ref } from 'vue'

/** Shared modal lifecycle; each business domain validates and submits its action. */
export function useAdminFeedback(context) {
  const message = ref({ type: '', text: '' })
  const submittingKey = ref('')
  const modal = ref(null)

  function messageClass(type) {
    if (type === 'success') return 'message-success'
    if (type === 'error') return 'message-error'
    return 'message-info'
  }

  function closeModal() { modal.value = null }

  function modalTitle() {
    if (modal.value?.type === 'assign') return '订单派单'
    if (modal.value?.type === 'reject') return '驳回提现'
    if (modal.value?.type === 'mark-paid') return '标记已打款'
    if (modal.value?.type === 'after-sale-approve') return '通过售后申请'
    if (modal.value?.type === 'after-sale-reject') return '驳回售后申请'
    if (modal.value?.type === 'after-sale-close') return '取消售后'
    return ''
  }

  async function submitModal() {
    const state = modal.value
    if (!state || state.submitting) return
    state.error = ''
    const submit = state.type === 'assign'
      ? context.submitAssignment
      : ['reject', 'mark-paid'].includes(state.type)
        ? context.submitWithdrawalDecision
        : ['after-sale-approve', 'after-sale-reject', 'after-sale-close'].includes(state.type)
          ? context.submitAfterSaleDecision
          : null
    if (!submit) return
    try {
      if (await submit(state)) closeModal()
    } catch (error) {
      state.error = error.message || '操作失败，请重试'
    } finally {
      state.submitting = false
    }
  }

  return { message, submittingKey, modal, messageClass, closeModal, modalTitle, submitModal }
}
