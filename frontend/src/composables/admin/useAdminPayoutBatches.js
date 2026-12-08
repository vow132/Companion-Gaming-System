import { PAYOUT_CATEGORIES, defaultBatchRemark } from '@/utils/withdrawalCategories'
import { reactive, ref } from 'vue'
import { formatPrice } from '@/utils/display'

/** Batch creation from the selected withdrawal set. */
export function useAdminPayoutBatches(context) {
  const { withdrawalPayoutStore } = context

  // ── 打款批次：提现处理勾选 → 建批 → 「打款批次」页导回执 ──

  const payoutCategoryOptions = PAYOUT_CATEGORIES.map((item) => ({ value: item.value, label: item.label }))

  const showPayoutBatchModal = ref(false)

  const payoutBatchForm = reactive({ category: 'ALIPAY', remark: '' })

  const payoutBatchError = ref('')

  function openPayoutBatchModal() {
    if (!context.selectedWithdrawalIds.value.length) return
    payoutBatchError.value = ''
    // 按当前分类预选（银行卡不参与批量打款，入口已禁用，这里兜底按支付宝）
    payoutBatchForm.category = context.withdrawalChannel.value === 'BANK' ? 'ALIPAY' : context.withdrawalChannel.value
    payoutBatchForm.remark = defaultBatchRemark()
    showPayoutBatchModal.value = true
  }

  function closePayoutBatchModal() {
    if (withdrawalPayoutStore.submitting) return
    showPayoutBatchModal.value = false
  }

  async function submitPayoutBatch() {
    payoutBatchError.value = ''
    if (!context.selectedWithdrawalIds.value.length) {
      payoutBatchError.value = '请先勾选要加入批次的提现'
      return
    }
    const count = context.selectedWithdrawalIds.value.length
    const totalText = formatPrice(context.selectedWithdrawalTotal.value)
    const result = await withdrawalPayoutStore.createBatch({
      ids: [...context.selectedWithdrawalIds.value],
      category: payoutBatchForm.category,
      remark: payoutBatchForm.remark,
    })
    if (!result.success) {
      payoutBatchError.value = context.formatApiError(result.error) || '创建打款批次失败'
      return
    }
    showPayoutBatchModal.value = false
    context.clearWithdrawalSelection()
    context.message.value = { type: 'success', text: `已创建打款批次：${count} 笔，合计 ${totalText}` }
    context.selectModule('payout-batches')
  }

  return {
    payoutCategoryOptions,
    showPayoutBatchModal,
    payoutBatchForm,
    payoutBatchError,
    openPayoutBatchModal,
    closePayoutBatchModal,
    submitPayoutBatch
  }
}
