import { CANCEL_PENDING_CLAIM_META, getClaimSettlementMeta, getOrderDisplayStatus, getOrderStatusBadgeClass, getOrderStatusLabel, isClaimCancelPending } from '@/utils/order'
import { rawKeyFor } from '@/utils/signedImage'
import { formatPayoutDelay, formatPrice } from '@/utils/display'

/** Published and claimed card display, statuses and unread metadata. */
export function useOrderCenterCards(context) {
  function getClaimSettlementDisplayMeta(claim) {
    // 取消协商挂起：徽标与「接单状态」都改显申请取消中，不再显示进行中
    // （老板 2026-10-07：取消也显示进行中，看不出在谈取消）。
    if (isClaimCancelPending(claim)) {
      return { ...CANCEL_PENDING_CLAIM_META, isPendingReview: false, isPendingSettlement: false }
    }
    const isLegacyCancelledClaim = claim?.order?.status === 'CANCELLED'
      && ['CLAIMED', 'DELIVERED'].includes(claim?.status)
    return getClaimSettlementMeta(
      isLegacyCancelledClaim ? { ...claim, status: 'CANCELLED' } : claim,
    )
  }

  function getOrderUnreadCount(orderId) {
    return Number(context.unreadMap.value[orderId] || 0)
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

  function getMetaLine(order) {
    const pieces = []
    if (order.compensation_amount) pieces.push(`炸单赔偿 ${formatPrice(order.compensation_amount)}`)
    const payoutText = formatPayoutDelay(order)
    if (payoutText) pieces.push(`${payoutText}到账`)
    const { claimed, max } = getClaimMeta(order)
    if (max > 0) pieces.push(`当前情况 ${claimed}/${max}`)
    return pieces.join(' · ')
  }

  // 指定单标签：昵称只取 designated_booster.username，缺失时回退到用户编号，
  // 不展示任何账号信息。
  function getDesignationMeta(order) {
    if (order?.designated_booster_id == null) return ''
    const username = order.designated_booster?.username
    return username
      ? `指定：@${username}`
      : `指定：用户 #${order.designated_booster_id}`
  }

  // 派单卡片meta 行的接单打手段：老板ID 旁边显示哪一个打手接了单
  // （发布人视角 booster 不脱敏；多人接单时为首抢打手 + 总人数）
  function getBoosterMetaText(order) {
    const { claimed } = getClaimMeta(order)
    if (claimed <= 0) return ''
    const name = order.booster?.username || (order.booster_id != null ? `用户 #${order.booster_id}` : '')
    if (!name) return ''
    return claimed > 1 ? `打手 ${name} 共 ${claimed} 人` : `打手 ${name}`
  }

  // 派单卡片状态徽标：名额制下交付只改 claim 状态、订单整体仍是 LOCKED，
  // 所以「有待审核交付的 LOCKED 单」按「待确认」展示（badge-review），
  // 其余状态（含本来就是 DELIVERED 的订单）沿用订单状态本身。
  // 取消协商挂起时优先显「申请取消中」（订单状态此时并未变化）。
  function getPublisherStatusMeta(order) {
    const displayStatus = getOrderDisplayStatus(order)
    if (displayStatus === 'CANCELLING') {
      return {
        label: getOrderStatusLabel('CANCELLING'),
        badgeClass: getOrderStatusBadgeClass('CANCELLING'),
      }
    }
    if (order?.status === 'LOCKED' && Number(order?.pending_review_count || 0) > 0) {
      return { label: '待确认', badgeClass: 'badge-review' }
    }
    return {
      label: getOrderStatusLabel(order?.status),
      badgeClass: getOrderStatusBadgeClass(order?.status),
    }
  }

  function buildSummary(order) {
    if (order.intro) {
      return order.intro.length > 28 ? `${order.intro.slice(0, 28)}...` : order.intro
    }
    const detail = order.ai_tags?.detail || {}
    const requirements = Array.isArray(detail.requirements) ? detail.requirements.filter(Boolean) : []
    const pieces = [
      order.service_type,
      requirements[0],
    ].filter(Boolean)

    if (pieces.length) {
      return pieces.join(' · ')
    }

    const raw = order.description_raw || ''
    return raw.length > 28 ? `${raw.slice(0, 28)}...` : raw
  }

  return {
    getClaimSettlementDisplayMeta,
    getOrderUnreadCount,
    getClaimMeta,
    getAttachment,
    getMetaLine,
    getDesignationMeta,
    getBoosterMetaText,
    getPublisherStatusMeta,
    buildSummary
  }
}
