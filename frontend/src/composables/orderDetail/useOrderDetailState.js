import { computed, ref } from 'vue'
import { getClaimSettlementMeta, getOrderStatusBadgeClass, getOrderStatusLabel, getOrderStatusMeta, getHumanStatusLabel, getHumanStatusSubtitle } from '@/utils/order'
import { formatDateTime, formatDueCountdown, formatOrderPrice, formatPrice, formatShortDate } from '@/utils/display'
import { getGameImage } from '@/data/gameImages'

/** Detail snapshot, permissions, role/status presentation and local feedback. */
export function useOrderDetailState(context) {
  const { authStore, siteStore, ordersStore } = context

  // 发单/接单权限：管理员不受限；未返回字段时默认放行（兼容旧响应）。
  const canPublish = computed(() => authStore.canPublish)

  const canAccept = computed(() => authStore.canAccept)

  const publishApplyEnabled = computed(() => siteStore.settings.publish_permission_apply_enabled !== false)

  const errorMessage = ref('')

  const successMessage = ref('')

  const actionLoading = ref(false)

  let detailLoadSeq = 0

  const order = computed(() => ordersStore.currentOrder)

  // 详情页骨架屏只认自己的请求：store 的全局 loading 会被列表刷新/动作请求改写，
  // 一旦它被别的请求提前复位，整页会在数据回来前闪成空白或「订单不存在」。
  const detailLoading = ref(false)

  // 403/404：订单对本用户已不可见（被抢走/下架/名额满）。此时要丢掉大厅缓存
  // 预填的陈旧快照，整页切到"已接走"态，而不是留一个还能点的接手按钮。
  const detailGone = ref(false)

  // 只有「没有任何订单可渲染」时才把 store 错误当成页面级加载失败展示；
  // 有内容时局部错误走 errorMessage，别把整页替换掉。
  const detailError = computed(() => (order.value ? '' : ordersStore.error || ''))

  const currentUser = computed(() => authStore.user)

  const isBooster = computed(() => authStore.isBooster)

  const isOwner = computed(() => order.value?.user_id === currentUser.value?.id)

  const isAssignedBooster = computed(() => order.value?.booster_id === currentUser.value?.id)

  const isAdmin = computed(() => authStore.isAdmin)

  const canManageFunds = computed(() => !authStore.isAdmin || ['SUPER_ADMIN', 'FINANCE'].includes(authStore.user?.admin_role || 'OPERATOR'))

  const statusMeta = computed(() => getOrderStatusMeta(viewCancelPending.value ? 'CANCELLING' : order.value?.status))

  const viewRole = computed(() => isAssignedBooster.value || (isBooster.value && !isOwner.value) ? 'booster' : 'owner')

  const humanStatusLabel = computed(() => getHumanStatusLabel(order.value?.status, order.value?.service_type, viewRole.value))

  const humanStatusSubtitle = computed(() => {
    // 打手视角有报名单时，副标题按 my_claim.status 描述审核流
    if (myClaim.value && viewRole.value === 'booster' && !isOwner.value) {
      const claim = myClaim.value
      if (['CLAIMED', 'DELIVERED'].includes(claim.status)) {
        if (claim.dispute_pending || order.value?.status === 'DISPUTED') return '平台正在处理争议，处理结果将显示在订单中'
        if (myClaimCancelPending.value) return '该名额正在协商取消，可在下方查看或回应申请'
      }
      const map = {
        CLAIMED: myClaim.value.delivery_rejection_reason
          ? '交付被驳回，请查看原因并重新上传后提交'
          : '完成后点击「提交结单」提交汇报',
        DELIVERED: myClaim.value.approved_at
          ? `审核已通过，${myClaim.value.settlement_due_at ? `预计 ${formatDateTime(myClaim.value.settlement_due_at)} 自动入账` : '等待自动入账'}`
          : (myClaim.value.settlement_paused
            ? '协商/争议处理中，到账倒计时已暂停'
            : (formatDueCountdown(myClaim.value.settlement_due_at, context.now.value)
              ? `已提交汇报，还需 ${formatDueCountdown(myClaim.value.settlement_due_at, context.now.value)} 自动入账钱包`
              : '已提交汇报，等待订单发布人通过审核')),
        SETTLED: '报酬已结算，已计入钱包余额',
      }
      return map[myClaim.value.status] ?? ''
    }
    return getHumanStatusSubtitle(order.value?.status, order.value?.service_type, viewRole.value)
  })

  const isPending = computed(() => order.value?.status === 'PENDING')

  // 统计卡只显示已填写的参数：未填服务/区服直接不渲染，节省 UI
  const detailStats = computed(() => {
    const o = order.value || {}
    const items = []
    if (o.service_type) items.push({ icon: 'S', label: '服务', value: o.service_type })
    if (o.server) items.push({ icon: 'R', label: '区服', value: o.server })
    items.push({ icon: '$', label: '金额', value: formatOrderPrice(o), valueClass: 'text-price' })
    // 发单人自己看：用过优惠券时写明平台补贴了多少（打手按原价结算，不展示给打手）
    if (isOwner.value && Number(o.coupon_discount) > 0) {
      items.push({ icon: '券', label: '优惠券', value: `平台补贴 -${formatPrice(o.coupon_discount)}`, valueClass: 'text-success' })
    }
    items.push({ icon: 'T', label: '发布时间', value: formatShortDate(o.created_at) })
    return items
  })

  const isLocked = computed(() => order.value?.status === 'LOCKED')

  const isDelivered = computed(() => order.value?.status === 'DELIVERED')

  const isBoostOrder = computed(() => order.value?.service_type === '代练')

  const heroStyle = computed(() => {
    const visual = getGameImage(order.value?.game_name)
    // 刮层走主题变量：亮色白纱 / 暗色黑纱，语义文字在两态都可读
    return {
      backgroundImage: visual.hero
        ? `linear-gradient(115deg, var(--scrim-strong) 0%, var(--scrim-mid) 60%, var(--scrim-soft) 100%), url('${visual.hero}')`
        : 'var(--surface-3)',
      backgroundPosition: 'center',
      backgroundSize: 'cover',
    }
  })

  const deadlineRemaining = computed(() => {
    const d = order.value?.deadline
    if (!d) return ''
    const t = new Date(d)
    if (Number.isNaN(t.getTime())) return formatDateTime(d)
    const diff = t.getTime() - context.now.value
    if (diff <= 0) return `已截止 ${formatDateTime(d)}`
    const h = Math.floor(diff / 3600000)
    const days = Math.floor(h / 24)
    if (days >= 1) return `剩余 ${days}天${h % 24}小时`
    if (h >= 1) return `剩余 ${h}小时`
    const mins = Math.max(1, Math.floor(diff / 60000))
    return `剩余 ${mins}分钟`
  })

  const isDeadlineOverdue = computed(() => {
    const d = order.value?.deadline
    if (!d) return false
    const t = new Date(d)
    return !Number.isNaN(t.getTime()) && t.getTime() <= context.now.value
  })

  // 我的报名单：订单序列化附带 my_claim；老数据回退到报名名单里自己的那条
  const myClaim = computed(() => {
    if (order.value?.my_claim) return order.value.my_claim
    if (!order.value || !currentUser.value) return null
    const orderId = Number(order.value.id)
    return ordersStore.claims.find((claim) =>
      (claim?.order_id == null || Number(claim.order_id) === orderId) &&
      Number(claim?.booster_id) === Number(currentUser.value.id)
    ) || null
  })

  // 我的报名单是否已提交汇报（DELIVERED/SETTLED）；无报名单时回退订单级 DELIVERED
  const isClaimDelivered = computed(() => {
    if (myClaim.value) return ['DELIVERED', 'SETTLED'].includes(myClaim.value.status)
    return isDelivered.value
  })

  // 一键复制老板ID（接单打手加好友用）
  const bossContactCopied = ref(false)

  async function copyBossContact() {
    const text = order.value?.boss_contact
    if (!text) return
    try {
      await navigator.clipboard.writeText(text)
    } catch {
      const el = document.createElement('textarea')
      el.value = text
      document.body.appendChild(el)
      el.select()
      document.execCommand('copy')
      document.body.removeChild(el)
    }
    bossContactCopied.value = true
    window.setTimeout(() => { bossContactCopied.value = false }, 2000)
  }

  // 取消协商挂起中的展示状态（老板 2026-10-07：申请取消后要自动显示「申请取消中」，
  // 不能仍显示进行中）。订单级用服务端 cancel_pending 标记 + 本地已加载协商兜底
  // （发起申请后不刷新订单也要立刻变色）；名额级只看自己的名额。
  const orderCancelPending = computed(() => (
    Boolean(order.value?.cancel_pending) || context.cancelRequests.value.some(context.isCancelRequestPending)
  ))

  const myClaimCancelPending = computed(() => {
    if (!myClaim.value) return false
    return Boolean(myClaim.value.cancel_pending) || context.cancelRequests.value.some(
      (request) => context.isCancelRequestPending(request) && Number(request.claim_id) === Number(myClaim.value.id)
    )
  })

  // 发单员看订单级（任一名额在谈取消），打手看自己的名额
  const viewCancelPending = computed(() => (
    isOwner.value ? orderCancelPending.value : myClaimCancelPending.value
  ))

  // 打手自己的状态标签按 my_claim.status 显示
  const heroStatusClass = computed(() => {
    if (viewCancelPending.value && ['LOCKED', 'DELIVERED'].includes(order.value?.status)) {
      return getOrderStatusBadgeClass('CANCELLING')
    }
    if (myClaim.value && viewRole.value === 'booster' && !isOwner.value) {
      return getClaimSettlementMeta(myClaim.value, context.now.value).tagClass
    }
    return getOrderStatusBadgeClass(order.value?.status)
  })

  const heroStatusLabel = computed(() => {
    if (viewCancelPending.value && ['LOCKED', 'DELIVERED'].includes(order.value?.status)) {
      return getOrderStatusLabel('CANCELLING')
    }
    if (myClaim.value && viewRole.value === 'booster' && !isOwner.value) {
      return getClaimSettlementMeta(myClaim.value, context.now.value).label
    }
    return humanStatusLabel.value
  })

  // 已报名：当前用户是接单人（booster_id），或出现在报名名单（claims）里
  const hasClaimed = computed(() => {
    if (!order.value || !currentUser.value) {
      return false
    }
    if (myClaim.value) return myClaim.value.status !== 'CANCELLED'
    if (isAssignedBooster.value) {
      return true
    }
    const orderId = Number(order.value.id)
    return ordersStore.claims.some((claim) => {
      if (claim?.order_id != null && Number(claim.order_id) !== orderId) return false
      return Number(claim?.booster_id) === Number(currentUser.value.id)
    })
  })

  // 接手订单弹窗正文用的订单标题（标题缺省时回退游戏名）
  const claimSubject = computed(() => {
    if (!order.value) return ''
    return order.value.title || order.value.game_name || '代练订单'
  })

  function compactSummary() {
    const detail = order.value?.ai_tags?.detail || {}
    const requirements = Array.isArray(detail.requirements) ? detail.requirements.filter(Boolean) : []
    const items = [
      detail.role,
      requirements[0],
      order.value?.description_raw,
    ].filter(Boolean)

    const summary = items[0] || ''
    return summary.length > 36 ? `${summary.slice(0, 36)}...` : summary
  }

  return {
    canPublish,
    canAccept,
    publishApplyEnabled,
    errorMessage,
    successMessage,
    actionLoading,
    get detailLoadSeq() { return detailLoadSeq },
    set detailLoadSeq(value) { detailLoadSeq = value },
    order,
    detailLoading,
    detailGone,
    detailError,
    currentUser,
    isBooster,
    isOwner,
    isAssignedBooster,
    isAdmin,
    canManageFunds,
    statusMeta,
    viewRole,
    humanStatusLabel,
    humanStatusSubtitle,
    isPending,
    detailStats,
    isLocked,
    isDelivered,
    isBoostOrder,
    heroStyle,
    deadlineRemaining,
    isDeadlineOverdue,
    myClaim,
    isClaimDelivered,
    bossContactCopied,
    copyBossContact,
    orderCancelPending,
    myClaimCancelPending,
    viewCancelPending,
    heroStatusClass,
    heroStatusLabel,
    hasClaimed,
    claimSubject,
    compactSummary
  }
}
