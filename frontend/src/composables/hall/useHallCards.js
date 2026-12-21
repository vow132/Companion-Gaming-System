import { computed, ref } from 'vue'
import { boosterFeeBreakdown, formatCount, formatPayoutDelay, formatPrice, getAcceptWaitMeta, serverNow } from '@/utils/display'
import { getHallOrderDisplayBadgeClass, getHallOrderDisplayStatus } from '@/utils/order'
import { rawKeyFor } from '@/utils/signedImage'
import api from '@/utils/api'
import { matchesHallPreferences } from '@/utils/hallPreferences'

/** Claimability, card metadata, prices, wait labels and permission presentation. */
export function useHallCards(context) {
  const { ordersStore, authStore, siteStore, chatStore, router } = context

  // 抢单倒计时：每秒刷新 now，与 accept_available_at 求差得到剩余等待秒数
  // now 必须用服务器校准时间（serverNow），设备本地时钟偏差会误导显示
  const now = ref(serverNow())

  function getAcceptWaitMetaFor(order) {
    // 被发单人拉黑的订单不展示倒计时（服务端也不会再下发等待字段），
    // 徽标另行提示「发单人已限制」。
    if (!isOrderClaimable(order) || order.my_claim || order.accept_blocked) {
      return { remaining: 0, total: 0, state: 'available' }
    }
    return getAcceptWaitMeta(order, now.value)
  }

  function getAcceptWaitLabel(order) {
    const { remaining, total } = getAcceptWaitMetaFor(order)
    if (remaining <= 0) return ''
    return total > 0
      ? `接单等待：剩余 ${remaining} 秒（配置等待 ${total} 秒）`
      : `接单等待：剩余 ${remaining} 秒`
  }

  // 卡片等待区展示：pending（服务端还没算好）优先于剩余秒数；
  // pending 时绝不能显示「无需等待」（旧版把 null 当无需等待就是该 bug）。
  function getAcceptWaitView(order) {
    const meta = getAcceptWaitMetaFor(order)
    if (meta.state === 'pending') {
      return { pending: true, label: '等待时间加载中' }
    }
    if (meta.remaining > 0) {
      return { pending: false, label: getAcceptWaitLabel(order) }
    }
    return { pending: false, label: '' }
  }

  const orders = computed(() => ordersStore.orders)

  const hasHallOrders = computed(() => ordersStore.hasOrdersForContext('hall', context.hallRequestOptions.value))

  function isOrderClaimable(order) {
    if (!order || !['PENDING', 'LOCKED'].includes(order.status) || order.claim_status !== 'OPEN' || order.is_archived) return false
    if (Number(order.claimed_count ?? 0) >= Number(order.max_claims ?? 0)) return false
    if (!order.deadline) return true
    const deadline = new Date(order.deadline)
    return !Number.isNaN(deadline.getTime()) && deadline.getTime() > serverNow()
  }

  // 大厅固定只显示「可抢」订单：非可抢/历史订单请到「我的订单」等专用页面查看。
  const visibleCards = computed(() => orders.value.filter(isOrderClaimable)
    .filter((order) => matchesHallPreferences(order, context.appliedHallPreferences.value)).map(order => ({
    order,
    price: getCardPrice(order),
  })))

  function getOrderDisplayStatus(order) {
    return getHallOrderDisplayStatus(order)
  }

  function getOrderDisplayBadgeClass(order) {
    return getHallOrderDisplayBadgeClass(order)
  }

  function getPublisherNickname(order) {
    return order?.publisher_nickname || order?.user?.username || ''
  }

  const loading = computed(() => ordersStore.loading)

  const error = computed(() => ordersStore.error)

  const isAuthenticated = computed(() => authStore.isAuthenticated)

  // 发单门禁：无权限时不展示发布入口，改为申请引导或联系管理员提示。
  const canPublish = computed(() => authStore.canPublish)

  const publishApplyEnabled = computed(() => siteStore.settings.publish_permission_apply_enabled !== false)

  const isAdmin = computed(() => authStore.isAdmin)

  // 指定单徽标：目标本人看到「指定给我」，发布人/管理员（及其他可见者）看到「指定单」。
  // 只比较订单上的指定人 id，不展示任何账号信息。
  const currentUserId = computed(() => authStore.user?.id ?? null)

  function getDesignationBadgeLabel(order) {
    if (order?.designated_booster_id == null) return ''
    const isForCurrentUser = currentUserId.value != null
      && Number(order.designated_booster_id) === Number(currentUserId.value)
    return isForCurrentUser ? '指定给我' : '指定单'
  }

  const unreadMap = computed(() => {
    return chatStore.conversations.reduce((result, conversation) => {
      const orderId = Number(conversation.order?.id || conversation.order_id || 0)
      if (!orderId) {
        return result
      }
      result[orderId] = Number(result[orderId] || 0) + Number(conversation.unread_count || 0)
      return result
    }, {})
  })

  // 顶部统计条：大数字（24px semibold tabular-nums，文档 5 节统计卡标准）。
  //
  // 数字一律取服务端全量口径（/orders/hall-digest 随摘要下发），**不能**在
  // 当前页数组上 filter：大厅一页只有 20 条，翻页/筛选都会让数字跳变，
  // 而且「进行中」会把手上的待审核交付一起算进去（老板 2026-10-19 报的就是这个）。
  // 摘要还没回来时显示「—」，绝不显示 0 冒充真实数字。
  const hallStats = computed(() => {
    const stats = ordersStore.hallStats
    const pick = (value) => (value == null ? '—' : formatCount(value))
    return [
      { key: 'pending', label: '待接单', value: pick(stats?.pending_count), tone: 'text-ink-1' },
      { key: 'locked', label: '进行中', value: pick(stats?.active_count), tone: 'text-primary' },
      { key: 'review', label: '待审核', value: pick(stats?.pending_review_count), tone: 'text-warning' },
      { key: 'done', label: '今日完成', value: pick(stats?.completed_today), tone: 'text-success' },
    ]
  })

  function getOrderUnreadCount(orderId) {
    return Number(unreadMap.value[orderId] || 0)
  }

  function getClaimMeta(order) {
    const claimed = Number(order.claimed_count ?? order.accepted_count ?? 0)
    const max = Number(order.max_claims ?? order.max_boosters ?? 0)
    const safeClaimed = Number.isNaN(claimed) ? 0 : claimed
    const safeMax = Number.isNaN(max) ? 0 : max
    return { claimed: safeClaimed, max: safeMax, remaining: safeMax ? Math.max(0, safeMax - safeClaimed) : null }
  }

  function getAttachment(order) {
    const attachments = order.attachments || order.attachment_urls || []
    const first = Array.isArray(attachments) ? attachments[0] : attachments
    const url = typeof first === 'string' ? first : first?.url || ''
    return rawKeyFor(url)?.startsWith('/uploads/orders/') ? url : ''
  }

  // 打手分成档位（/me/commission）：按全局费率收费的订单，结算时用打手自己的档位费率
  const myCommission = ref(null)

  async function loadMyCommission() {
    if (!authStore.isBooster) return
    try {
      myCommission.value = (await api.get('/me/commission')).data
    } catch {
      myCommission.value = null
    }
  }

  function getCardPrice(order) {
    // price 是每个名额的价格，平台托管总额才需要再乘 max_claims。
    const multiple = getClaimMeta(order).max > 1
    const grossLabel = multiple ? '每人订单金额' : '订单金额'
    const gross = order.price == null ? '—' : formatPrice(order.price)
    if (!authStore.isBooster) return { label: grossLabel, value: gross }

    const estimate = boosterFeeBreakdown(order, myCommission.value)
    if (!estimate) {
      return { label: grossLabel, value: gross, detail: '服务费待确认' }
    }
    return {
      label: multiple ? '每人预计到手' : '预计到手',
      value: formatPrice(estimate.net),
      detail: estimate.ratePercent === 0 ? '免服务费' : `${grossLabel} ${gross} · 服务费 ${formatPrice(estimate.fee)}`,
    }
  }

  // 元信息拆成独立 chip：炸单赔偿 / 到账时效 / 当前情况各自换行也不互相截断。
  // tone 只影响底色，文案与卡片原先单行拼接的片段一一对应。
  function getMetaChips(order) {
    const chips = []
    if (order.compensation_amount) {
      chips.push({
        key: 'compensation',
        label: `炸单赔偿 ${formatPrice(order.compensation_amount)}`,
        tone: 'compensation',
      })
    }
    const payoutText = formatPayoutDelay(order)
    if (payoutText) {
      chips.push({ key: 'payout', label: `${payoutText}到账`, tone: 'payout' })
    }
    const { claimed, max } = getClaimMeta(order)
    if (max > 0) {
      chips.push({ key: 'claims', label: `当前情况 ${claimed}/${max}`, tone: 'claims' })
    }
    return chips
  }

  function getMetaChipClass(chip) {
    // 当前情况是接单决策的关键数字，用更实的底色；其余两条保持中性，避免卡片内颜色过多。
    if (chip?.tone === 'claims') return 'tag tabular-nums !bg-surface-3 !text-ink-1'
    return 'tag tabular-nums !bg-surface-3 !text-ink-2'
  }

  function isFullOrder(order) {
    const { claimed, max } = getClaimMeta(order)
    if (order.claim_status === 'FULL') return true
    if (max > 0 && claimed >= max) return true
    return false
  }

  // 摘要块：多行描述压成一行规范空白，超长按字符截断补「…」。
  // 卡片上再用 2 行 line-clamp 收尾，保证摘要最多占两行、不与相邻元素相挤。
  const SUMMARY_MAX_CHARS = 88

  function clampSummary(text) {
    const normalized = String(text || '').replace(/\s+/g, ' ').trim()
    if (!normalized) return ''
    if (normalized.length <= SUMMARY_MAX_CHARS) return normalized
    return `${normalized.slice(0, SUMMARY_MAX_CHARS).trimEnd()}…`
  }

  function buildSummary(order) {
    if (order.intro) {
      return clampSummary(order.intro)
    }
    const detail = order.ai_tags?.detail || {}
    const requirements = Array.isArray(detail.requirements) ? detail.requirements.filter(Boolean) : []
    const pieces = [
      order.service_type,
      requirements[0],
    ].filter(Boolean)

    if (pieces.length) {
      return clampSummary(pieces.join(' · '))
    }

    return clampSummary(order.description_raw)
  }

  function goToOrder(orderId) {
    router.push({ name: 'order-detail', params: { id: orderId } })
  }

  return {
    now,
    getAcceptWaitMetaFor,
    getAcceptWaitLabel,
    getAcceptWaitView,
    orders,
    hasHallOrders,
    isOrderClaimable,
    visibleCards,
    getOrderDisplayStatus,
    getOrderDisplayBadgeClass,
    getPublisherNickname,
    loading,
    error,
    isAuthenticated,
    canPublish,
    publishApplyEnabled,
    isAdmin,
    currentUserId,
    getDesignationBadgeLabel,
    unreadMap,
    hallStats,
    getOrderUnreadCount,
    getClaimMeta,
    getAttachment,
    myCommission,
    loadMyCommission,
    getCardPrice,
    getMetaChips,
    getMetaChipClass,
    isFullOrder,
    SUMMARY_MAX_CHARS,
    clampSummary,
    buildSummary,
    goToOrder
  }
}
