import { computed, ref, watch } from 'vue'
import { getClaimSettlementMeta } from '@/utils/order'
import { boosterFeeBreakdown, formatDateTime, formatFeeRate, payoutDelayInfo } from '@/utils/display'
import api from '@/utils/api'

/** Publisher claim review, fixed payout, rejection and commission calculation. */
export function useOrderSettlement(context) {
  const { ordersStore, props } = context

  // ── 发布人审核（人人可发单模式：交付由发单用户自己审核打款，管理员兜底）──
  // 命名避开既有「订单评价」的 reviewForm/submitReview
  const ownerClaims = computed(() => ordersStore.claims)

  const pendingReviewCount = computed(() => ownerClaims.value.filter((claim) => getClaimSettlementMeta(claim).isPendingReview).length)

  const pendingSettlementCount = computed(() => ownerClaims.value.filter((claim) => getClaimSettlementMeta(claim).isPendingSettlement).length)

  const showPayoutModal = ref(false)

  // 审核固定结账金额（老板 2026-10-12：审核时不能调节结单多少钱，只能固定
  // 结账钱）：弹窗不再收集金额/扣除/备注，只按固定净额确认。
  const payoutForm = ref({ claimId: null })

  const payoutSubmitting = ref(false)

  const showRejectionModal = ref(false)

  const rejectionForm = ref({ claimId: null, reason: '' })

  const rejectionSubmitting = ref(false)

  const rejectionError = ref('')

  function claimBoosterName(claim) {
    return claim?.booster_nickname || (claim?.booster_id != null ? `用户 #${claim.booster_id}` : '打手')
  }

  // 服务费拆分：后端按有效费率回显（分位四舍五入，与结算同口径）；费率 0 时不展示
  // 到账时效是否为「没填 → 默认 3 天」：是则在数值后标注「默认」，让用户分得清
  // 「我自己填了 3 天」和「我没填、系统按 3 天算」。
  function payoutDelayIsDefault(o) {
    return payoutDelayInfo(o).isDefault
  }

  const myCommission = ref(null)

  const serviceFeeView = computed(() => {
    if (context.viewRole.value === 'booster') {
      const claim = context.myClaim.value
      const settled = claim?.status === 'SETTLED' ||
        (!claim && context.order.value?.status === 'COMPLETED' && context.isAssignedBooster.value)
      if (settled || claim?.approved_at || claim?.approved_payout_amount != null) {
        return {
          label: settled ? '结算金额' : '审核确定金额',
          net: claim?.approved_payout_amount,
          hint: settled ? '查看钱包流水' : '待核对',
          settled,
        }
      }
      if (claim?.status === 'CANCELLED' || context.order.value?.status === 'CANCELLED') return null
      const estimate = boosterFeeBreakdown(context.order.value, myCommission.value)
      const label = Number(context.order.value?.max_claims) > 1 ? '每人预计到手' : '预计到手'
      if (!estimate) return { label, hint: '服务费待确认' }
      return {
        ...estimate, label,
        free: estimate.ratePercent === 0,
        rate: formatFeeRate(estimate.ratePercent),
      }
    }
    const fee = Number(context.order.value?.service_fee_amount ?? 0)
    if (!(fee > 0)) return null
    return {
      label: '预计到手',
      rate: formatFeeRate(context.order.value?.service_fee_rate),
      fee,
      net: Number(context.order.value?.net_amount ?? 0),
    }
  })

  async function openPayoutModal(claim) {
    const orderId = context.order.value.id
    payoutForm.value = { claimId: claim.id, loading: true }
    showPayoutModal.value = true
    try {
      const { data } = await api.get(`/orders/${orderId}/claims/${claim.id}/review-preview`)
      if (context.order.value?.id === orderId && payoutForm.value.claimId === claim.id) {
        payoutForm.value = { claimId: claim.id, net: data.net_amount, fee: data.fee_amount, delayedHours: data.delay_hours }
      }
    } catch (err) {
      if (context.order.value?.id === orderId && payoutForm.value.claimId === claim.id) {
        payoutForm.value = { claimId: claim.id, error: err.message || '结算预览加载失败，请重新打开。' }
      }
    }
  }

  async function submitPayout() {
    if (payoutSubmitting.value || payoutForm.value.net == null || payoutForm.value.claimId == null) {
      return
    }
    payoutSubmitting.value = true
    context.errorMessage.value = ''
    // 固定结账：不带 amount/deduction/note，服务端按「订单报酬-服务费」的
    // 固定净额结算（非管理员审核服务端同样忽略这些字段，双保险）。
    const payload = { action: 'approve' }
    try {
      const result = await ordersStore.reviewClaim(context.order.value.id, payoutForm.value.claimId, payload)
      if (result.success) {
        showPayoutModal.value = false
        const approvedClaim = result.data
        if (approvedClaim?.status === 'DELIVERED' && approvedClaim.approved_at) {
          context.successMessage.value = approvedClaim.settlement_due_at
            ? `已审核通过，预计 ${formatDateTime(approvedClaim.settlement_due_at)} 自动结算`
            : '已审核通过，报酬将自动结算'
        } else {
          context.successMessage.value = '已审核通过，报酬已结算并计入对方钱包'
        }
        await Promise.all([ordersStore.fetchOrder(context.order.value.id), ordersStore.fetchClaims(context.order.value.id)])
      } else {
        context.errorMessage.value = result.error || '审核失败，请稍后重试'
      }
    } finally {
      // 必须复位：没有 finally 时，任何 await 链上的异常/挂起都会把按钮
      // 永久钉在"提交中..."（叠加防重入 guard，只能刷新页面）。
      payoutSubmitting.value = false
    }
  }

  function openRejectionModal(claim) {
    rejectionForm.value = { claimId: claim.id, reason: '' }
    rejectionError.value = ''
    showRejectionModal.value = true
  }

  async function submitRejection() {
    if (rejectionSubmitting.value || rejectionForm.value.claimId == null) return
    const reason = rejectionForm.value.reason.trim()
    if (reason.length < 3) {
      rejectionError.value = '请填写至少 3 个字符的驳回原因'
      return
    }
    rejectionSubmitting.value = true
    rejectionError.value = ''
    try {
      const result = await ordersStore.reviewClaim(
        context.order.value.id,
        rejectionForm.value.claimId,
        { action: 'reject', reason },
      )
      if (result.success) {
        showRejectionModal.value = false
        context.successMessage.value = '已驳回交付，打手可按原因重新上传并提交'
        await Promise.all([ordersStore.fetchOrder(context.order.value.id), ordersStore.fetchClaims(context.order.value.id)])
      } else {
        rejectionError.value = result.error || '驳回失败，请稍后重试'
      }
    } finally {
      rejectionSubmitting.value = false
    }
  }

  // 报名名单：发布人/管理员侧用于审核面板（人人可发单模式自审）。
  // 打手侧不请求：后端只允许发布人/管理员读名单，打手会稳定 403，
  // 而打手的按钮态靠订单响应里的 my_claim / booster_id 就够。
  async function loadClaims(orderId = context.order.value?.id, loadSeq = context.detailLoadSeq) {
    if (!orderId || !context.currentUser.value || (!context.isOwner.value && !context.isAdmin.value)) {
      return { success: true, skipped: true }
    }
    const result = await ordersStore.fetchClaims(orderId)
    if (loadSeq !== context.detailLoadSeq || String(props.id) !== String(orderId)) {
      return { ...result, stale: true }
    }
    return result
  }

  function installOrderSettlementEffects() {
    watch(context.isBooster, async (enabled) => {
      if (enabled) myCommission.value = await api.get('/me/commission').then((r) => r.data).catch(() => null)
      else myCommission.value = null
    }, { immediate: true })
  }

  return {
    ownerClaims,
    pendingReviewCount,
    pendingSettlementCount,
    showPayoutModal,
    payoutForm,
    payoutSubmitting,
    showRejectionModal,
    rejectionForm,
    rejectionSubmitting,
    rejectionError,
    claimBoosterName,
    payoutDelayIsDefault,
    myCommission,
    serviceFeeView,
    openPayoutModal,
    submitPayout,
    openRejectionModal,
    submitRejection,
    loadClaims,
    installOrderSettlementEffects
  }
}
