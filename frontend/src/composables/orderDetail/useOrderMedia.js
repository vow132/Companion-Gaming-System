import { computed, ref } from 'vue'

/** Order/delivery attachments, gallery preview and display names. */
export function useOrderMedia(context) {
  // 灯箱：订单画廊 / 交付附件各自独立索引
  const orderLightboxVisible = ref(false)

  const orderLightboxIndex = ref(0)

  const deliveryLightboxVisible = ref(false)

  const deliveryLightboxIndex = ref(0)

  const claimPreview = ref([])

  const claimPreviewIndex = ref(0)

  const claimPreviewVisible = ref(false)

  function openClaimPreview(claim, index) {
    claimPreview.value = claim.delivery_attachments || []
    claimPreviewIndex.value = index
    claimPreviewVisible.value = true
  }

  const deliveryAttachments = computed(() => {
    // 优先读自己的报名单（my_claim），老数据回退订单级字段
    const v = context.myClaim.value?.delivery_attachments ?? context.order.value?.delivery_attachments
    return Array.isArray(v) ? v : []
  })

  const deliveryNoteText = computed(() => context.myClaim.value?.delivery_note ?? context.order.value?.delivery_note ?? '')

  const orderAttachments = computed(() => {
    const v = context.order.value?.attachments
    return Array.isArray(v) ? v : []
  })

  // 名额里已保存的交付图数量：交付弹窗"必须上传截图"门禁用它判断
  const myClaimAttachmentsCount = computed(() => {
    const items = context.myClaim.value?.delivery_attachments
    return Array.isArray(items) ? items.length : 0
  })

  function attachmentUrl(attachment) {
    return typeof attachment === 'string' ? attachment : attachment?.url || ''
  }

  function attachmentName(attachment) {
    return typeof attachment === 'string' ? '' : attachment?.name || ''
  }

  function openOrderLightbox(index) {
    orderLightboxIndex.value = index
    orderLightboxVisible.value = true
  }

  function openDeliveryLightbox(index) {
    deliveryLightboxIndex.value = index
    deliveryLightboxVisible.value = true
  }

  return {
    orderLightboxVisible,
    orderLightboxIndex,
    deliveryLightboxVisible,
    deliveryLightboxIndex,
    claimPreview,
    claimPreviewIndex,
    claimPreviewVisible,
    openClaimPreview,
    deliveryAttachments,
    deliveryNoteText,
    orderAttachments,
    myClaimAttachmentsCount,
    attachmentUrl,
    attachmentName,
    openOrderLightbox,
    openDeliveryLightbox
  }
}
