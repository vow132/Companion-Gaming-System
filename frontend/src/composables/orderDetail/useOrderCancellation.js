import { computed, ref } from 'vue'
import { CANCEL_PENDING_CLAIM_META, getClaimSettlementMeta } from '@/utils/order'

/** Claim-level cancellation negotiation, compensation and decisions. */
export function useOrderCancellation(context) {
  const { ordersStore, props } = context

  // 取消协商（双方直接同意/拒绝，无管理员）：发起弹窗 + 收件方处理状态
  const cancelRequestModalOpen = ref(false)

  const cancelRequestSubmitting = ref(false)

  const cancelRequestError = ref('')

  const cancelRequestForm = ref({ claim_id: null, reason: '', compensation_amount: '0' })

  const decisionSubmittingId = ref(null)

  const decisionError = ref('')

  const rejectDraft = ref({ requestId: null, reason: '' })

  // ── 取消协商（双方直接同意/拒绝，无管理员）──────────────────────────
  // 契约：POST/GET /orders/{id}/cancel-requests、POST .../{request_id}/decision
  // 发单员从活跃名额里选一个名额发起；打手只能为自己的名额发起。
  // 同意后只取消该名额并按约定金额划转；拒绝后订单/名额状态不变，可重提。
  const activeClaims = computed(() => {
    const claims = Array.isArray(ordersStore.claims) ? ordersStore.claims : []
    return claims.filter((claim) => !claim.dispute_pending && ['CLAIMED', 'DELIVERED'].includes(claim?.status))
  })

  // 打手自己的进行中名额（打手端发起入口固定用它）
  const myNegotiableClaim = computed(() => {
    const claim = context.myClaim.value
    return claim && !claim.dispute_pending && ['CLAIMED', 'DELIVERED'].includes(claim.status) ? claim : null
  })

  const cancelRequests = computed(() => (
    Array.isArray(ordersStore.cancelRequests) ? ordersStore.cancelRequests : []
  ))

  const isCancelRequestPending = (request) => String(request?.status || '').toUpperCase() === 'PENDING'

  const isCancelRequestRejected = (request) => String(request?.status || '').toUpperCase() === 'REJECTED'

  // 被拒绝后的结果文案：发起方看到"对方拒绝了…"，收件方看到"你已拒绝…"
  const cancelRequestRejectedOutcome = (request) => {
    const role = cancelRequestRole(request)
    if (role === 'requester') return '对方拒绝了取消申请'
    if (role === 'recipient') return '你已拒绝该申请'
    return '该申请已被拒绝'
  }

  // 我方在某条协商里的角色：requester=发起方 / recipient=收件方 / ''=与本人无关
  function cancelRequestRole(request) {
    if (!request || !context.currentUser.value) return ''
    const userId = Number(context.currentUser.value.id)
    if (Number(request.requester_id) === userId) return 'requester'
    if (Number(request.recipient_id) === userId) return 'recipient'
    return ''
  }

  // 与本人相关的待处理协商（自己发起的或等自己处理的）
  const myPendingCancelRequest = computed(() => (
    cancelRequests.value.find(
      (request) => isCancelRequestPending(request) && cancelRequestRole(request) !== ''
    ) || null
  ))

  // 名额粒度防重：没有任何待处理协商的活跃名额。一个名额在谈时，
  // 多打手订单的其他名额仍可继续发起、其他打手继续接单。
  const requestableClaims = computed(() => {
    const pendingClaimIds = new Set(
      cancelRequests.value
        .filter((request) => isCancelRequestPending(request))
        .map((request) => Number(request.claim_id))
    )
    return activeClaims.value.filter((claim) => !pendingClaimIds.has(Number(claim.id)))
  })

  // 打手自己的可协商名额：自己的名额没有待处理协商时才能发起
  const myRequestableClaim = computed(() => {
    const claim = myNegotiableClaim.value
    if (!claim || claim.cancel_pending) return null
    const hasPending = cancelRequests.value.some(
      (request) => isCancelRequestPending(request) && Number(request.claim_id) === Number(claim.id)
    )
    return hasPending ? null : claim
  })

  // 本人能否发起：进行中/待确认 + 有可协商名额（按名额防重，不是整单一刀切）
  const canInitiateCancelRequest = computed(() => {
    if (!context.order.value) return false
    if (!['LOCKED', 'DELIVERED'].includes(context.order.value.status)) return false
    if (context.isOwner.value) return requestableClaims.value.length > 0
    return Boolean(myRequestableClaim.value)
  })

  // 取消协商区只对订单参与方展示（发单员 / 有自己的名额的打手）
  const canSeeCancelNegotiation = computed(() => (
    Boolean(context.order.value) && (context.isOwner.value || Boolean(context.myClaim.value))
  ))

  const CANCEL_REQUEST_STATUS_META = {
    PENDING: { label: '待处理', tagClass: 'tag !bg-warning-soft !text-warning' },
    APPROVED: { label: '已同意', tagClass: 'tag !bg-success-soft !text-success' },
    REJECTED: { label: '已拒绝', tagClass: 'tag !bg-danger-soft !text-danger' },
    // 管理员另行取消订单时，旧的待处理协商会被关掉
    CANCELLED: { label: '已关闭', tagClass: 'tag !bg-surface-3 !text-ink-2' },
  }

  function cancelRequestStatusMeta(request) {
    const key = String(request?.status || '').toUpperCase()
    return CANCEL_REQUEST_STATUS_META[key] || {
      label: request?.status || '未知',
      tagClass: 'tag !bg-surface-3 !text-ink-2',
    }
  }

  function cancelRequestRoleLabel(request) {
    const role = String(request?.requester_role || '').toUpperCase()
    if (role.includes('PUBLISHER') || role === 'OWNER') return '发单员'
    if (role.includes('BOOSTER') || role === 'CLAIMANT') return '打手'
    return request?.requester_role || '发起方'
  }

  // 发起方是发单员 → 金额是「从该打手处扣除」；发起方是打手 → 是打手自愿赔偿
  // （扣除顺序统一为 冻结赔付 → 可用余额 → 保证金，无押金打手也可参与）
  const isPublisherCancelRequest = (request) => cancelRequestRoleLabel(request) === '发单员'

  // 名额维度的协商状态：该 claim 最新一条（有待处理则优先展示待处理），
  // 用于报名名单行上标注，发单员一眼看到哪个名额正在谈取消。
  function cancelRequestForClaim(claimId) {
    const rows = cancelRequests.value.filter((request) => Number(request?.claim_id) === Number(claimId))
    if (!rows.length) return null
    return rows.find((request) => isCancelRequestPending(request))
      || rows.reduce((latest, request) => (
        String(request?.created_at || '') > String(latest?.created_at || '') ? request : latest
      ))
  }

  // 报名名单行的主状态徽标：该名额有取消协商挂起时显「申请取消中」
  function claimRowStatusMeta(claim) {
    const request = cancelRequestForClaim(claim.id)
    if (
      request
      && isCancelRequestPending(request)
      && ['CLAIMED', 'DELIVERED'].includes(claim?.status)
    ) {
      return CANCEL_PENDING_CLAIM_META
    }
    return getClaimSettlementMeta(claim, context.now.value)
  }

  // 表单作用的名额：发单员取选中项，打手固定为自己的名额
  const cancelRequestClaim = computed(() => {
    if (context.isOwner.value) {
      const selectedId = Number(cancelRequestForm.value.claim_id)
      return requestableClaims.value.find((claim) => Number(claim.id) === selectedId) || null
    }
    return myNegotiableClaim.value
  })

  // 金额上限：报名名单带了该打手可扣款项（冻结赔付+可用余额+保证金）时才设 max，
  // 其余情况交给后端校验。无押金打手也能靠冻结赔付/可用余额参与赔偿。
  const cancelRequestMaxAmount = computed(() => {
    const available = Number(cancelRequestClaim.value?.booster_compensation_available)
    if (Number.isFinite(available) && available > 0) return available
    const deposit = Number(cancelRequestClaim.value?.booster_deposit_balance)
    return Number.isFinite(deposit) && deposit > 0 ? deposit : null
  })

  function openCancelRequestModal() {
    if (context.actionLoading.value) return
    context.errorMessage.value = ''
    context.successMessage.value = ''
    cancelRequestError.value = ''
    cancelRequestForm.value = {
      claim_id: context.isOwner.value
        ? (requestableClaims.value[0]?.id ?? null)
        : (myRequestableClaim.value?.id ?? myNegotiableClaim.value?.id ?? null),
      reason: '',
      compensation_amount: '0',
    }
    cancelRequestModalOpen.value = true
  }

  async function submitCancelRequest() {
    if (cancelRequestSubmitting.value) return
    const reason = cancelRequestForm.value.reason.trim()
    if (reason.length < 3) {
      cancelRequestError.value = '取消原因至少 3 个字'
      return
    }
    const claimId = Number(cancelRequestForm.value.claim_id)
    if (!Number.isInteger(claimId) || claimId <= 0) {
      cancelRequestError.value = '请选择要取消的接单名额'
      return
    }
    cancelRequestSubmitting.value = true
    cancelRequestError.value = ''
    context.errorMessage.value = ''
    context.successMessage.value = ''
    const result = await ordersStore.createCancelRequest(context.order.value.id, {
      claim_id: claimId,
      reason,
      compensation_amount: Number(cancelRequestForm.value.compensation_amount) || 0,
    })
    if (result.success) {
      cancelRequestModalOpen.value = false
      context.successMessage.value = '取消协商已发起，等待对方处理'
      await loadCancelRequests()
    } else {
      // 保证金不足 / 名额状态不允许等：就地改金额或换名额重试
      cancelRequestError.value = result.error || '发起失败，请稍后重试'
    }
    cancelRequestSubmitting.value = false
  }

  function startRejectCancelRequest(request) {
    rejectDraft.value = { requestId: request.id, reason: '' }
    decisionError.value = ''
  }

  function cancelRejectDraft() {
    rejectDraft.value = { requestId: null, reason: '' }
  }

  async function decideCancelRequest(request, action) {
    if (decisionSubmittingId.value) return
    decisionSubmittingId.value = request.id
    decisionError.value = ''
    context.errorMessage.value = ''
    context.successMessage.value = ''
    try {
      const payload = { action }
      const note = rejectDraft.value.requestId === request.id ? rejectDraft.value.reason.trim() : ''
      if (action === 'reject' && note) {
        payload.decision_reason = note
      }
      const result = await ordersStore.decideCancelRequest(context.order.value.id, request.id, payload)
      if (result.success) {
        rejectDraft.value = { requestId: null, reason: '' }
        if (action === 'approve') {
          context.successMessage.value = '已同意取消，该名额已结束并完成划转'
          // 名额取消会改变订单状态与报名名单：一起刷新。
          // fetchOrder 必须 silent：非静默会把全局 loading 置真，叠加后端广播
          // order_state_changed 触发的静默刷新后请求序号 +1，非静默请求回来时
          // 序号不匹配、loading 永不复位，整页卡死在骨架屏（白屏）。
          await Promise.all([
            ordersStore.fetchOrder(context.order.value.id, { silent: true }),
            context.loadClaims(),
            loadCancelRequests(),
          ])
        } else {
          context.successMessage.value = '已拒绝，订单与名额保持不变'
          await loadCancelRequests()
        }
      } else {
        decisionError.value = result.error || '操作失败，请稍后重试'
      }
    } catch (err) {
      // 兜底：刷新链上任何异常都不能把按钮永久钉在「处理中…」，
      // 且必须给用户可见的原因（decisionError 就地展示在协商记录里）。
      decisionError.value = err?.message || '操作失败，请稍后重试'
    } finally {
      decisionSubmittingId.value = null
    }
  }

  // 取消协商记录：仅订单参与方（发单员 / 已接单打手）会拉，其他人不打扰后端
  async function loadCancelRequests(orderId = context.order.value?.id, loadSeq = context.detailLoadSeq) {
    if (!orderId || !context.currentUser.value || (!context.isOwner.value && !context.myClaim.value)) {
      return { success: true, skipped: true }
    }
    const result = await ordersStore.fetchCancelRequests(orderId)
    if (loadSeq !== context.detailLoadSeq || String(props.id) !== String(orderId)) {
      return { ...result, stale: true }
    }
    return result
  }

  return {
    cancelRequestModalOpen,
    cancelRequestSubmitting,
    cancelRequestError,
    cancelRequestForm,
    decisionSubmittingId,
    decisionError,
    rejectDraft,
    activeClaims,
    myNegotiableClaim,
    cancelRequests,
    isCancelRequestPending,
    isCancelRequestRejected,
    cancelRequestRejectedOutcome,
    cancelRequestRole,
    myPendingCancelRequest,
    requestableClaims,
    myRequestableClaim,
    canInitiateCancelRequest,
    canSeeCancelNegotiation,
    CANCEL_REQUEST_STATUS_META,
    cancelRequestStatusMeta,
    cancelRequestRoleLabel,
    isPublisherCancelRequest,
    cancelRequestForClaim,
    claimRowStatusMeta,
    cancelRequestClaim,
    cancelRequestMaxAmount,
    openCancelRequestModal,
    submitCancelRequest,
    startRejectCancelRequest,
    cancelRejectDraft,
    decideCancelRequest,
    loadCancelRequests
  }
}
