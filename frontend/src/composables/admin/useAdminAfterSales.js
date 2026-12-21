import { ref, unref } from 'vue'
import { formatPrice } from '@/utils/display'

/** After-sale list, evidence previews and adjudication forms. */
export function useAdminAfterSales(context) {
  const { afterSalesStore } = context
  const refundPermissionDetail = '售后退款划账仅限财务或超级管理员处理'
  const canManageFunds = () => unref(context.authStore?.isAdmin)
    && ['SUPER_ADMIN', 'FINANCE'].includes(context.authStore.user?.admin_role)
  const canReviewCase = () => canManageFunds()
    || (unref(context.authStore?.isAdmin) && context.authStore.user?.admin_role === 'SUPPORT')
  function reportPermission(detail) {
    context.message.value = { type: 'error', text: detail }
    return false
  }

  // ── 售后管理 ──
  // 列表/审核统一走 afterSales store；PENDING 三动作：
  // 售后成功=确认弹窗（可裁额，注明扣划划转）、驳回=必填原因、
  // 取消售后=必填原因（仅关案不扣款）；原因空值前端拦截，与驳回提现同口径。
  const afterSaleStatus = ref('PENDING')

  const afterSaleOrderId = ref('')

  const afterSaleSearch = ref('')

  // 展开全文的售后单（原因较长时卡片只显示截断文案）
  const afterSaleReasonDetail = ref(null)

  async function fetchAfterSales(page = 1) {
    await afterSalesStore.fetchAdminAfterSales({
      status: afterSaleStatus.value,
      orderId: afterSaleOrderId.value.trim() || undefined,
      q: afterSaleSearch.value.trim() || undefined,
      page,
    })
  }

  function afterSaleBossName(item) {
    return item?.requester?.username || item?.boss?.username || item?.requester_name || '—'
  }

  function afterSaleBoosterName(item) {
    return item?.booster?.username || item?.booster_name || item?.order?.booster?.username || '—'
  }

  function afterSaleOrderLabel(item) {
    const order = item?.order || {}
    const id = order.id ?? item?.order_id
    return { id: id ?? '—', title: order.title || order.game_name || '售后订单' }
  }

  function afterSaleImageList(item) {
    const images = item?.images
    if (!Array.isArray(images)) return []
    return images
      .map((image) => (typeof image === 'string' ? { url: image } : image))
      .filter((image) => image?.url)
  }

  // 售后凭证：站内灯箱预览（复用订单图片/收款二维码同一个 orderLightbox 实例，
  // 不再 window.open 把图片 URL 当新页面——微信内置浏览器没有标签页，会直接跳出站内）。
  // 单实例语义：每次点击整对象覆盖 {visible, images, index}，不会残留上一层图片。
  function openAfterSaleLightbox(item, index) {
    const images = afterSaleImageList(item)
    if (!images.length) return
    context.orderLightbox.value = { visible: true, images, index }
  }

  function openAfterSaleApproveModal(item) {
    if (!canManageFunds()) return reportPermission(refundPermissionDetail)
    context.modal.value = {
      type: 'after-sale-approve',
      afterSaleId: item.id,
      // amount = 弹窗内的裁定额（默认=申请金额，直接绑输入框，上方扣划文案随之联动）；
      // appliedAmount = 申请金额，只读，用于输入框 max / placeholder / 提交校验
      amount: Number(item.amount) === 0 ? '' : item.amount,
      appliedAmount: item.amount,
      reason: '',
      error: '',
      submitting: false,
    }
  }

  function openAfterSaleRejectModal(item) {
    if (!canReviewCase()) return reportPermission('当前岗位仅可查看售后工单')
    context.modal.value = {
      type: 'after-sale-reject',
      afterSaleId: item.id,
      amount: item.amount,
      reason: '',
      error: '',
      submitting: false,
    }
  }

  // 取消售后：仅关闭案件、不涉及扣款，但必须留原因（与驳回同款必填拦截）
  function openAfterSaleCloseModal(item) {
    if (!canReviewCase()) return reportPermission('当前岗位仅可查看售后工单')
    context.modal.value = {
      type: 'after-sale-close',
      afterSaleId: item.id,
      amount: item.amount,
      reason: '',
      error: '',
      submitting: false,
    }
  }

  async function submitAfterSaleDecision(state) {
    // Recheck the current role: a modal may predate a permission change.
    if (state.type === 'after-sale-approve' && !canManageFunds()) {
      state.error = refundPermissionDetail
      return false
    }
    if (!canReviewCase()) {
      state.error = '当前岗位仅可查看售后工单'
      return false
    }
    if (state.type === 'after-sale-reject' && !state.reason.trim()) {
      state.error = '请填写驳回原因'
      return false
    }
    if (state.type === 'after-sale-close' && !state.reason.trim()) {
      state.error = '请填写取消原因'
      return false
    }
    if (state.type === 'after-sale-approve' && state.amount !== '' && state.amount != null) {
      const amount = Number(state.amount)
      if (!Number.isFinite(amount) || amount <= 0 || amount > Number(state.appliedAmount)) {
        state.error = `裁定额必须大于 0 且不超过申请金额 ${formatPrice(state.appliedAmount)}`
        return false
      }
    }
    state.submitting = true
    const action = state.type === 'after-sale-close' ? 'close' : (state.type === 'after-sale-approve' ? 'approve' : 'reject')
    const result = await afterSalesStore.reviewAfterSale(state.afterSaleId, {
      action,
      reason: state.reason.trim(),
      // Omit amount for a full refund; only an explicit adjudicated amount is sent.
      ...(action === 'approve' && state.amount !== '' && state.amount != null
        ? { amount: Number(state.amount) }
        : {}),
    })
    if (!result.success) {
      state.error = result.error || '操作失败'
      return false
    }
    context.message.value = {
      type: 'success',
      text: action === 'approve' ? '售后申请已通过，款项已划转' : action === 'close' ? '售后申请已取消' : '售后申请已驳回',
    }
    await fetchAfterSales(afterSalesStore.adminAfterSalesPagination.page)
    return true
  }

  return {
    submitAfterSaleDecision,
    afterSaleStatus,
    afterSaleOrderId,
    afterSaleSearch,
    afterSaleReasonDetail,
    fetchAfterSales,
    afterSaleBossName,
    afterSaleBoosterName,
    afterSaleOrderLabel,
    afterSaleImageList,
    openAfterSaleLightbox,
    openAfterSaleApproveModal,
    openAfterSaleRejectModal,
    openAfterSaleCloseModal
  }
}
