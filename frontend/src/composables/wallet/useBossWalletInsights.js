import { ref } from 'vue'
import api from '@/utils/api'

function toArray(payload) {
  if (Array.isArray(payload)) return payload
  if (Array.isArray(payload?.items)) return payload.items
  return []
}

function toCount(payload) {
  const value = Number(payload?.total ?? 0)
  return Number.isFinite(value) && value > 0 ? value : 0
}

/** Club Boss wallet perks overview (coupons, invite rebates, escrow orders, support). */
export function useBossWalletInsights(context) {
  const { authStore, chatStore, router } = context

  const bossInsights = ref({
    unusedCoupons: 0,
    claimableCoupons: 0,
    invited: 0,
    rewarded: 0,
    activeOrders: 0,
    pendingConfirm: 0,
    loaded: false,
  })
  const bossInsightsLoading = ref(false)
  const supportLoading = ref(false)
  const supportError = ref('')

  async function fetchBossInsights() {
    if (!authStore.isBoss) return
    const session = authStore.getSessionContext?.()
    bossInsightsLoading.value = true
    try {
      const [couponsRes, centerRes, inviteRes, pendingRes, lockedRes, deliveredRes] = await Promise.all([
        api.get('/marketing/coupons').catch(() => null),
        api.get('/marketing/coupon-center').catch(() => null),
        api.get('/marketing/invite').catch(() => null),
        api.get('/orders/', { params: { mine_published: true, status: 'PENDING', page_size: 1 } }).catch(() => null),
        api.get('/orders/', { params: { mine_published: true, status: 'LOCKED', page_size: 1 } }).catch(() => null),
        api.get('/orders/', { params: { mine_published: true, status: 'DELIVERED', page_size: 1 } }).catch(() => null),
      ])

      if (session && authStore.isCurrentSession && !authStore.isCurrentSession(session, { requireSameToken: false })) return

      const coupons = toArray(couponsRes?.data)
      const unusedCoupons = coupons.filter((item) => item?.status === 'UNUSED').length

      const center = toArray(centerRes?.data)
      const claimableCoupons = center.filter((item) => {
        const claimed = Number(item?.claimed ?? 0)
        const limit = Number(item?.per_user_limit ?? 0)
        const remaining = item?.remaining == null ? null : Number(item.remaining)
        return claimed < limit && (remaining == null || remaining > 0)
      }).length

      const invite = inviteRes?.data || {}
      const invited = Number(invite.invited ?? 0) || 0
      const rewarded = Number(invite.rewarded ?? 0) || 0

      const pendingCount = toCount(pendingRes?.data)
      const lockedCount = toCount(lockedRes?.data)
      const deliveredCount = toCount(deliveredRes?.data)

      bossInsights.value = {
        unusedCoupons,
        claimableCoupons,
        invited,
        rewarded,
        activeOrders: pendingCount + lockedCount + deliveredCount,
        pendingConfirm: deliveredCount,
        loaded: true,
      }
    } finally {
      bossInsightsLoading.value = false
    }
  }

  async function contactClubSupport() {
    if (supportLoading.value) return
    supportError.value = ''
    supportLoading.value = true
    try {
      const result = await chatStore.startAdminConversation({
        presetMessage: '你好，我想咨询俱乐部钱包充值或余额相关问题。',
      })
      if (result?.success && result.data) {
        router.push({ name: 'chat-detail', params: { id: result.data.id } })
      } else if (result?.success) {
        supportError.value = '会话已创建，请前往消息中心查看。'
      } else {
        supportError.value = result?.error || '暂时无法联系客服，请稍后重试。'
      }
    } catch (err) {
      supportError.value = err?.message || '暂时无法联系客服，请稍后重试。'
    } finally {
      supportLoading.value = false
    }
  }

  return {
    bossInsights,
    bossInsightsLoading,
    supportLoading,
    supportError,
    fetchBossInsights,
    contactClubSupport,
  }
}
