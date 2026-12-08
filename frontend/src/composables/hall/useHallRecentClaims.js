import { computed, ref } from 'vue'
import api from '@/utils/api'
import { formatCount, formatShortDate } from '@/utils/display'

/** Today's claims, expansion and throttled requests. */
export function useHallRecentClaims(context) {
  const { siteStore } = context

  // ── 今日已接单（大厅底部区块） ──
  // 全站开关：管理员在站点设置里控制所有人可见性（默认开）；开关关闭或未登录时不渲染。
  // 数据：GET /orders/recent-claims（登录可用），挂载拉一次 + silentRefresh 节流兜底。
  // 断线时大厅轮询压到 2s，这里至少 15s 才刷一次，避免双倍请求；失败静默不打扰大厅。
  const hallRecentClaimsVisible = computed(
    () => siteStore.settings.hall_recent_claims_enabled !== false && context.isAuthenticated.value,
  )

  // 收起时完全隐藏列表，只保留标题/查看按钮；查询 1 条即可拿 total。
  // 查看后最多展示 100 条，避免把“收起”做成仍残留多行的假收起。
  const RECENT_CLAIMS_COLLAPSED_LIMIT = 1

  const RECENT_CLAIMS_MAX = 100

  const RECENT_CLAIMS_REFRESH_INTERVAL = 15_000

  const recentClaims = ref([])

  const recentClaimsTotal = ref(0)

  const recentClaimsExpanded = ref(false)

  const recentClaimsLoading = ref(false)

  let lastRecentClaimsRefreshAt = 0

  const visibleRecentClaims = computed(() => (
    recentClaimsExpanded.value ? recentClaims.value : []
  ))

  const recentClaimsCanExpand = computed(() => recentClaimsTotal.value > 0)

  function recentClaimsThrottleReady() {
    const nowTs = Date.now()
    if (nowTs - lastRecentClaimsRefreshAt < RECENT_CLAIMS_REFRESH_INTERVAL) return false
    lastRecentClaimsRefreshAt = nowTs
    return true
  }

  async function fetchRecentClaims(limit = RECENT_CLAIMS_COLLAPSED_LIMIT) {
    if (!hallRecentClaimsVisible.value) return
    recentClaimsLoading.value = true
    try {
      const response = await api.get('/orders/recent-claims', {
        params: { scope: 'today', limit },
        timeout: 10000,
      })
      recentClaims.value = response.data?.items ?? []
      recentClaimsTotal.value = Number(response.data?.total ?? 0)
    } catch {
      // 失败静默：区块是附加信息，下一轮兜底刷新再试
    } finally {
      recentClaimsLoading.value = false
    }
  }

  // 「查看」展开完整列表（最多 100 条）；「收起」后列表完全隐藏，只保留标题栏。
  async function toggleRecentClaims() {
    if (recentClaimsExpanded.value) {
      recentClaimsExpanded.value = false
      return
    }
    recentClaimsExpanded.value = true
    if (recentClaims.value.length < recentClaimsTotal.value && recentClaims.value.length < RECENT_CLAIMS_MAX) {
      await fetchRecentClaims(RECENT_CLAIMS_MAX)
    }
  }

  function getRecentClaimMeta(claim) {
    // 简介选填，没填就整段省略——占位文案「未补充需求」会被用户当成异常数据
    const pieces = [claim.booster.username, `已完成 ${formatCount(claim.booster.total_completed)} 单`]
    if (claim.order.intro) {
      pieces.push(claim.order.intro.length > 40 ? `${claim.order.intro.slice(0, 40)}...` : claim.order.intro)
    }
    pieces.push(formatShortDate(claim.created_at))
    return pieces.join(' · ')
  }

  return {
    hallRecentClaimsVisible,
    RECENT_CLAIMS_COLLAPSED_LIMIT,
    RECENT_CLAIMS_MAX,
    RECENT_CLAIMS_REFRESH_INTERVAL,
    recentClaims,
    recentClaimsTotal,
    recentClaimsExpanded,
    recentClaimsLoading,
    get lastRecentClaimsRefreshAt() { return lastRecentClaimsRefreshAt },
    set lastRecentClaimsRefreshAt(value) { lastRecentClaimsRefreshAt = value },
    visibleRecentClaims,
    recentClaimsCanExpand,
    recentClaimsThrottleReady,
    fetchRecentClaims,
    toggleRecentClaims,
    getRecentClaimMeta
  }
}
