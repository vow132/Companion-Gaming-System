<script setup>

import { provide } from 'vue'
import { Inbox } from 'lucide-vue-next'
import OrderHallCard from '@/components/order/OrderHallCard.vue'






import LeaderboardWidget from '@/components/leaderboard/LeaderboardWidget.vue'
import WorkStatusPanel from '@/components/booster/WorkStatusPanel.vue'

import { formatCount, formatPrice, formatShortDate } from '@/utils/display'




import { useOrderHallPage } from '@/composables/hall/useOrderHallPage'

const {
  router,
  authStore,
  chatStore,
  notificationsStore,
  ordersStore,
  siteStore,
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
  goToOrder,
  hallRecentClaimsVisible,
  RECENT_CLAIMS_COLLAPSED_LIMIT,
  RECENT_CLAIMS_MAX,
  RECENT_CLAIMS_REFRESH_INTERVAL,
  recentClaims,
  recentClaimsTotal,
  recentClaimsExpanded,
  recentClaimsLoading,
  lastRecentClaimsRefreshAt,
  visibleRecentClaims,
  recentClaimsCanExpand,
  recentClaimsThrottleReady,
  fetchRecentClaims,
  toggleRecentClaims,
  getRecentClaimMeta,
  HALL_FORCED_FULL_INTERVAL,
  HALL_STATS_REFRESH_INTERVAL,
  HALL_DIGEST_MAX_STALE_MS,
  HALL_DIGEST_DEFAULT_RETRY_MS,
  hallDigestBaseline,
  lastHallFullRefreshAt,
  hallDigestUnavailable,
  hallDigestRetryAt,
  lastHallStatsRefreshAt,
  hallDigestKey,
  hallDigestRetryDelayMs,
  hallStatsRefreshDue,
  requestHallDigest,
  probeHallDigestKey,
  hallFullRefreshWithinWindow,
  recordHallFullRefreshSuccess,
  fetchOrders,
  HALL_RECONCILE_INTERVAL,
  HALL_FALLBACK_INTERVAL,
  HALL_FALLBACK_SLOW_MS,
  HALL_FALLBACK_MAX_INTERVAL,
  hallFallbackInterval,
  hallRefreshTimer,
  hallUnmounted,
  HALL_STARTUP_GRACE_MS,
  countdownTimer,
  HALL_RESUME_REFRESH_DEBOUNCE,
  hallResumeRefreshTimer,
  hallRefreshQueued,
  hallStartupUntil,
  hallStartupRefreshTimer,
  hallRefreshing,
  hallPollInterval,
  adjustHallFallbackInterval,
  restartHallTimer,
  refreshHallRecentClaimsIfDue,
  handleHallVisibility,
  silentRefresh,
  refreshHallAfterSortChange,
  startHallLifecycle,
  hallPreferences, hallPage, hallFilterError, hallGames, hallCategories,
  applyHallPreferences, setHallPage, saveHallSoundPreferences, toggleHallSoundGame
} = useOrderHallPage()

provide('OrderHallCard-context', { isFullOrder, goToOrder, getDesignationBadgeLabel, isOrderClaimable, getOrderDisplayBadgeClass, getOrderDisplayStatus, buildSummary, getMetaChips, getMetaChipClass, getAcceptWaitView, getAttachment, getPublisherNickname, getOrderUnreadCount, formatShortDate })
</script>

<template>
  <div class="page-shell order-hall-shell space-y-4 sm:space-y-5">
    <header class="hall-head hidden items-end justify-between sm:flex">
      <div>
        <p class="text-[11px] font-semibold uppercase tracking-[0.18em] text-ink-3">Order hall</p>
        <h1 class="hall-head__title mt-2 text-5xl text-ink-1">订单大厅</h1>
      </div>
      <router-link v-if="authStore.isBooster" :to="{ name: 'booster-desk' }" class="btn-ghost !px-4 text-sm">达人资料与可接服务</router-link>
    </header>
    <WorkStatusPanel v-if="authStore.isBooster" />
    <!-- 发布按钮与统计卡同排：节省纵向空间（统计卡可横向滚动，按钮固定右侧） -->
    <section class="flex items-stretch gap-2 sm:gap-3">
      <div class="hall-summary min-w-0 flex-1" aria-label="大厅统计">
        <article v-for="item in hallStats" :key="item.key" class="hall-summary__item"><strong :class="item.tone">{{ item.value }}</strong><span>{{ item.label }}</span></article>
      </div>
      <router-link
        v-if="isAuthenticated && canPublish"
        :to="{ name: 'order-create' }"
        class="btn-primary flex shrink-0 items-center !px-5"
      >发布订单</router-link>
      <router-link
        v-else-if="isAuthenticated && publishApplyEnabled"
        :to="{ name: 'publish-permission' }"
        class="btn-secondary flex shrink-0 items-center !px-4 text-center text-xs leading-5 sm:!px-5 sm:text-sm"
      >申请发单权限</router-link>
      <span
        v-else-if="isAuthenticated"
        class="max-w-[45%] shrink-0 rounded-tile border border-line-1 bg-surface-2 px-2 py-1 text-center text-[11px] leading-4 text-ink-2 sm:max-w-none sm:px-3 sm:text-xs"
      >发单权限未开通，请联系管理员</span>
    </section>

    <div v-if="error" class="message-error">{{ error }}</div>

    <section class="surface-card p-4" aria-label="大厅筛选与新单声音">
      <form class="grid grid-cols-2 items-end gap-3 md:grid-cols-4" @submit.prevent="applyHallPreferences">
        <label class="block text-sm text-ink-2">最低金额（元）<input v-model="hallPreferences.priceMin" class="input mt-1 min-h-[44px]" type="number" min="0" step="0.01" placeholder="不限" /></label>
        <label class="block text-sm text-ink-2">最高金额（元）<input v-model="hallPreferences.priceMax" class="input mt-1 min-h-[44px]" type="number" min="0" step="0.01" placeholder="不限" /></label>
        <label class="block text-sm text-ink-2">游戏分类<select v-model="hallPreferences.category" class="input mt-1 min-h-[44px]"><option value="">全部分类</option><option v-for="[value, label] in hallCategories" :key="value" :value="value">{{ label }}</option></select></label>
        <label class="block text-sm text-ink-2">游戏<select v-model="hallPreferences.gameId" class="input mt-1 min-h-[44px]"><option value="">全部游戏</option><option v-for="game in hallGames" :key="game.id" :value="String(game.id)">{{ game.name }}</option></select></label>
        <label class="block text-sm text-ink-2">订单人数<select v-model="hallPreferences.claimMode" class="input mt-1 min-h-[44px]"><option value="">全部人数</option><option value="single">单人单</option><option value="multi">多人单</option></select></label>
        <label class="flex min-h-[44px] items-center gap-2 text-sm text-ink-1"><input v-model="hallPreferences.designatedOnly" type="checkbox" />仅看指定单</label>
        <button type="submit" class="btn-primary min-h-[44px]" :disabled="loading">应用筛选</button>
      </form>
      <p v-if="hallFilterError" class="mt-3 text-sm text-danger" role="alert">{{ hallFilterError }}</p>
      <details class="mt-4 border-t border-line-1 pt-3">
        <summary class="cursor-pointer text-sm font-medium text-ink-1">新单声音设置</summary>
        <label class="mt-3 flex flex-wrap items-center gap-3 text-sm text-ink-2">仅播报金额 ≥<input v-model="hallPreferences.soundMinimum" class="input min-h-[44px] !w-28" type="number" min="0" step="0.01" placeholder="不限" @change="saveHallSoundPreferences" />元</label>
        <p class="mt-3 text-xs text-ink-3">勾选游戏后只播报这些游戏的新单；不勾选表示全部游戏。声音过滤不影响站内通知。</p>
        <div class="mt-2 flex flex-wrap gap-2">
          <button v-for="game in hallGames" :key="game.id" type="button" class="filter-pill min-h-[44px]"
            :class="{ 'filter-pill-active': hallPreferences.soundGameIds.includes(Number(game.id)) }"
            :aria-pressed="hallPreferences.soundGameIds.includes(Number(game.id))" @click="toggleHallSoundGame(game.id)">{{ game.name }}</button>
        </div>
      </details>
    </section>

    <!-- 订单卡网格：桌面宽屏 3 列、中等屏幕 2 列、移动 1 列 -->
    <section
      v-if="loading && isAuthenticated && !hasHallOrders"
      class="grid grid-cols-1 gap-4 md:gap-3 md:grid-cols-2 xl:grid-cols-3"
      aria-busy="true"
    >
      <div v-for="n in 4" :key="`hall-skeleton-${n}`" class="skeleton-row">
        <div class="flex-1 space-y-3">
          <div class="skeleton-line h-6 w-28"></div>
          <div class="skeleton-line h-4 w-2/5"></div>
          <div class="skeleton-line h-3 w-3/5"></div>
        </div>
        <div class="space-y-3">
          <div class="skeleton-line ml-auto h-8 w-24"></div>
          <div class="skeleton-line ml-auto h-9 w-24"></div>
        </div>
      </div>
    </section>

    <section
      v-else-if="isAuthenticated && visibleCards.length"
      class="grid grid-cols-1 gap-4 md:gap-3 md:grid-cols-2 xl:grid-cols-3"
      :aria-busy="loading"
    >
      <OrderHallCard v-for="{ order, price } in visibleCards" :key="order.id" :order="order" :price="price" />
    </section>

    <!-- 空态：登录引导（大厅订单仅登录可见，GET /orders 需要登录） / 无订单 -->
    <section v-else-if="!isAuthenticated" class="surface-card">
      <div class="empty-state py-16">
        <div class="empty-state__icon" aria-hidden="true">
          <svg class="h-8 w-8" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
            <rect x="4" y="10.5" width="16" height="9.5" rx="2.5" />
            <path d="M8 10.5V7.5a4 4 0 0 1 8 0v3" />
          </svg>
        </div>
        <h2 class="empty-state__title">登录后查看可抢订单</h2>
        <p class="empty-state__copy">大厅的实时订单仅对平台用户开放：登录后即可浏览全部待接订单，打手可直接抢单。</p>
        <div class="mt-5 flex gap-3">
          <router-link to="/login" class="btn-primary !px-6">登录</router-link>
          <router-link to="/register" class="btn-secondary !px-6">注册</router-link>
        </div>
      </div>
    </section>

    <section v-else class="empty-state">
      <div class="empty-state__icon" aria-hidden="true"><Inbox :size="22" class="text-ink-3" /></div>
      <h2 class="empty-state__title">暂无匹配的订单</h2>
      <p class="empty-state__copy">大厅按已开通的商品和达人等级展示可抢订单。你可以先核对可接服务，或稍后查看新单。</p>
      <router-link v-if="authStore.isBooster" :to="{ name: 'booster-desk' }" class="btn-secondary mt-4">设置可接商品</router-link>
    </section>

    <nav v-if="isAuthenticated && (ordersStore.pagination.pages > 1 || hallPage > 1)" class="flex items-center justify-between gap-3" aria-label="大厅分页">
      <button type="button" class="btn-secondary min-h-[44px]" :disabled="loading || hallPage <= 1" @click="setHallPage(hallPage - 1)">上一页</button>
      <span class="text-sm tabular-nums text-ink-2">{{ hallPage }} / {{ ordersStore.pagination.pages }} · {{ ordersStore.pagination.total }} 单</span>
      <button type="button" class="btn-secondary min-h-[44px]" :disabled="loading || hallPage >= ordersStore.pagination.pages" @click="setHallPage(hallPage + 1)">下一页</button>
    </nav>

    <!-- 今日已接单：收起时只留标题栏，查看后最多展开 100 条 -->
    <section v-if="hallRecentClaimsVisible" class="surface-card p-4 sm:p-5" aria-label="今日已接单">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <h2 class="text-base font-semibold text-ink-1">
          今日已接单
          <span class="tabular-nums text-ink-2">({{ formatCount(recentClaimsTotal) }})</span>
        </h2>
        <button
          type="button"
          class="btn-ghost !min-h-[36px] shrink-0 !px-4 !py-1.5"
          :disabled="!recentClaimsExpanded && !recentClaimsCanExpand"
          :aria-expanded="recentClaimsExpanded"
          @click="toggleRecentClaims"
        >
          {{ recentClaimsExpanded ? '收起' : '查看' }}
        </button>
      </div>

      <div v-if="recentClaimsExpanded && recentClaimsLoading && !recentClaims.length" class="mt-4 space-y-3" aria-busy="true">
        <div v-for="n in 3" :key="`recent-claim-skeleton-${n}`" class="skeleton-line h-10 w-full"></div>
      </div>
      <div v-else-if="recentClaimsExpanded && visibleRecentClaims.length" class="mt-4">
        <article
          v-for="claim in visibleRecentClaims"
          :key="claim.id"
          class="cursor-pointer border-t border-line-1 py-3 first:border-t-0 first:pt-0"
          @click="goToOrder(claim.order.id)"
        >
          <div class="flex items-start justify-between gap-3">
            <div class="min-w-0 flex-1">
              <div class="flex min-w-0 items-center gap-2">
                <p class="truncate text-[15px] font-semibold text-ink-1">{{ claim.order.title || `订单 #${claim.order.id}` }}</p>
                <span v-if="claim.order.is_designated" class="tag shrink-0 !bg-primary-soft !text-primary">指定单</span>
              </div>
              <p class="mt-1 truncate text-[13px] text-ink-2">{{ getRecentClaimMeta(claim) }}</p>
            </div>
            <div class="shrink-0 text-right">
              <p class="text-[15px] font-semibold tabular-nums text-price">{{ formatPrice(claim.order.price) }}</p>
              <p class="mt-1 text-xs tabular-nums text-ink-3" :title="`打手 ${claim.booster.username} 的保证金余额`">保证金 {{ formatPrice(claim.deposit_balance) }}</p>
            </div>
          </div>
        </article>
      </div>
      <p v-else-if="recentClaimsExpanded && !recentClaimsLoading" class="mt-4 text-[13px] text-ink-3">今天暂无接单记录</p>
    </section>

    <!-- 每日排行榜：可拖动悬浮球，点开看前 30 名与自己的名次/差额 -->
    <LeaderboardWidget v-if="isAuthenticated" />
  </div>
</template>
