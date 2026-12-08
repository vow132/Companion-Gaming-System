import { computed, ref } from 'vue'

/** Delivery modal, attachment deletion, completion confirmation and disputes. */
export function useOrderDelivery(context) {
  const { ordersStore } = context

  const confirmSuccess = ref(false)

  const showDeliverModal = ref(false)

  // 发起争议：正式弹窗替代 window.prompt（移动端 prompt 体验差且样式不统一）
  const showDisputeModal = ref(false)

  const disputeForm = ref({ reason: '' })

  const deletingDeliveryAttachmentIndex = ref(null)

  // 可提交结束汇报：报名单进行中；老数据回退接单人 + 订单进行中
  const canDeliver = computed(() => {
    if (context.isOwner.value || !['PENDING', 'LOCKED'].includes(context.order.value?.status)) return false
    if (context.myClaim.value) return context.myClaim.value.status === 'CLAIMED' && !context.myClaim.value.dispute_pending && !context.myClaimCancelPending.value
    return context.isAssignedBooster.value && context.isLocked.value
  })

  function openDeliverModal() {
    context.errorMessage.value = ''
    context.successMessage.value = ''
    showDeliverModal.value = true
  }

  function onDeliverSuccess() {
    context.successMessage.value = '汇报已提交，等待订单发布人审核'
    // 刷新报名名单（不切换全局 loading，避免骨架屏闪断）；my_claim 随订单数据更新
    context.loadClaims()
  }

  async function handleDeleteDeliveryAttachment(index) {
    if (deletingDeliveryAttachmentIndex.value != null || !Number.isInteger(Number(index))) return
    const attachmentIndex = Number(index)
    if (attachmentIndex < 0 || attachmentIndex >= context.deliveryAttachments.value.length) return

    deletingDeliveryAttachmentIndex.value = attachmentIndex
    context.errorMessage.value = ''
    context.successMessage.value = ''
    try {
      const result = await ordersStore.deleteDeliverAttachment(context.order.value.id, attachmentIndex)
      if (result.success) {
        context.successMessage.value = '交付附件已删除'
      } else {
        context.errorMessage.value = result.error || '删除交付附件失败，请稍后重试'
      }
    } finally {
      deletingDeliveryAttachmentIndex.value = null
    }
  }

  async function handleConfirm() {
    context.actionLoading.value = true
    context.errorMessage.value = ''
    context.successMessage.value = ''
    const result = await ordersStore.confirmOrder(context.order.value.id)
    if (result.success) {
      context.successMessage.value = '已确认完成！'
      confirmSuccess.value = true
      window.setTimeout(() => { confirmSuccess.value = false }, 1500)
      await context.fetchReviews()
    } else {
      context.errorMessage.value = result.error
    }
    context.actionLoading.value = false
  }

  const disputeClaims = computed(() => {
    const claims = context.isOwner.value ? context.activeClaims.value : [context.myClaim.value]
    return claims.filter(c => c && ['CLAIMED', 'DELIVERED'].includes(c.status) && !c.dispute_pending && !c.cancel_pending)
  })

  async function handleDispute() {
    disputeForm.value = { claim_id: disputeClaims.value[0]?.id, reason: '' }
    showDisputeModal.value = true
  }

  async function submitDispute() {
    if (context.actionLoading.value) {
      return
    }
    context.actionLoading.value = true
    context.errorMessage.value = ''
    context.successMessage.value = ''
    const result = await ordersStore.disputeOrder(context.order.value.id, disputeForm.value.reason, disputeForm.value.claim_id)
    if (result.success) {
      showDisputeModal.value = false
      await ordersStore.fetchOrder(context.order.value.id)
      if (context.isOwner.value) await ordersStore.fetchClaims(context.order.value.id)
      context.successMessage.value = '已申请平台介入，平台会尽快处理'
    } else {
      context.errorMessage.value = result.error
    }
    context.actionLoading.value = false
  }

  return {
    confirmSuccess,
    showDeliverModal,
    showDisputeModal,
    disputeForm,
    deletingDeliveryAttachmentIndex,
    canDeliver,
    openDeliverModal,
    onDeliverSuccess,
    handleDeleteDeliveryAttachment,
    handleConfirm,
    disputeClaims,
    handleDispute,
    submitDispute
  }
}
