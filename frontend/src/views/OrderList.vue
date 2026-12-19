<script setup>
import { publisherPaidAmount } from '@/utils/publisherPaidAmount'

import { provide } from 'vue'
import { Gamepad2, Inbox } from 'lucide-vue-next'
import PublishedOrderCard from '@/components/order/PublishedOrderCard.vue'






import { formatCount, formatDateTime, formatOrderPrice, formatPrice, formatShortDate } from '@/utils/display'
import { ORDER_STATUS_OPTIONS } from '@/utils/order'


import { useOrderCenterPage } from '@/composables/orders/useOrderCenterPage'

const {
  route,
  router,
  chatStore,
  authStore,
  ordersStore,
  afterSalesStore,
  siteStore,
  ORDER_TAB_STORAGE_KEY,
  readRememberedTab,
  rememberTab,
  initialQueryTab,
  rememberedAtMount,
  activeTab,
  userTouchedTab,
  searchGame,
  searchBossContact,
  selectedStatus,
  claimStatus,
  claimSearch,
  claimBossContact,
  listMounted,
  switchTab,
  applyAdminDefaultTab,
  syncQuery,
  restoringFromQuery,
  handleSearch,
  resetFilters,
  changeClaimPage,
  handleClaimSearch,
  handlePageChange,
  searchTimeout,
  isAuthenticated,
  canPublish,
  canManageFunds,
  publishApplyEnabled,
  orders,
  myClaims,
  claimsLoading,
  claimsError,
  hasClaimsCache,
  claimsPagination,
  loading,
  pagination,
  publishedCacheFilters,
  hasPublishedOrders,
  error,
  publishedOrders,
  unreadMap,
  claimStatusOptions,
  displayedClaims,
  hasClaimFilters,
  claimsEmptyTitle,
  claimsEmptyCopy,
  hasPublishedFilters,
  publishedEmptyTitle,
  publishedEmptyCopy,
  fetchOrders,
  fetchClaims,
  getClaimSettlementDisplayMeta,
  getOrderUnreadCount,
  getClaimMeta,
  getAttachment,
  getMetaLine,
  getDesignationMeta,
  getBoosterMetaText,
  getPublisherStatusMeta,
  buildSummary,
  confirmingOrderId,
  quickConfirm,
  buyAgain,
  goToOrder,
  rebuildOrder,
  getPendingAfterSale,
  afterSaleAssistLoadingId,
  afterSaleAssistMessage,
  contactPlatformForClaim,
  repeatOrder
} = useOrderCenterPage()

provide('PublishedOrderCard-context', { canManageFunds, goToOrder, getMetaLine, buildSummary, getAttachment, getPublisherStatusMeta, getDesignationMeta, getOrderUnreadCount, formatShortDate, getBoosterMetaText, publisherPaidAmount, formatPrice, confirmingOrderId, quickConfirm, buyAgain, canPublish, rebuildOrder, repeatOrder })
</script>

<template>
  <div class="page-shell space-y-5">
    <!-- 双 Tab：我的接单 / 我的派单 -->
    <section class="surface-card p-4 sm:p-5">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div class="tab-bar !mb-0">
          <button v-if="authStore.isBooster" type="button" :class="activeTab === 'claims' ? 'tab-pill-active' : 'tab-pill'" @click="switchTab('claims')">
            我的接单
            <span v-if="activeTab === 'claims' && claimsPagination.total" class="ml-1 tabular-nums">({{ claimsPagination.total }})</span>
          </button>
          <button type="button" :class="activeTab === 'published' ? 'tab-pill-active' : 'tab-pill'" @click="switchTab('published')">
            我下的单
            <span v-if="activeTab === 'published' && pagination.total" class="ml-1 tabular-nums">({{ pagination.total }})</span>
          </button>
        </div>
        <router-link
          v-if="isAuthenticated && canPublish"
          to="/orders/create"
          class="btn-primary shrink-0 !px-4 !py-2"
        >发布订单</router-link>
        <router-link
          v-else-if="isAuthenticated && publishApplyEnabled"
          :to="{ name: 'publish-permission' }"
          class="btn-secondary shrink-0 !px-4 !py-2 text-center text-xs leading-5 sm:text-sm"
        >申请发单权限</router-link>
        <span
          v-else-if="isAuthenticated"
          class="max-w-[45%] shrink-0 rounded-tile border border-line-1 bg-surface-2 px-2 py-1 text-center text-[11px] leading-4 text-ink-2 sm:text-xs"
        >发单权限未开通，请联系管理员</span>
      </div>
    </section>

    <!-- 加载失败（多为跨境链路抖动）：保留原有列表不清空，给一个不刷新整页的重试入口 -->
    <div v-if="error && activeTab === 'published'" class="message-error flex flex-wrap items-center gap-x-3 gap-y-1">
      <span class="min-w-0 flex-1">{{ error }}</span>
      <button type="button" class="filter-pill shrink-0" :disabled="loading" @click="fetchOrders()">
        {{ loading ? '加载中…' : '重新加载' }}
      </button>
    </div>

    <!-- ── 我的接单：打手自己接的活（进行中 / 待审核 / 已结算） ── -->
    <template v-if="activeTab === 'claims'">
      <section class="surface-card p-4 sm:p-5">
        <div class="grid gap-4 lg:grid-cols-[1.2fr_1fr_220px_auto] lg:items-end">
          <div>
            <label class="label" for="claim-search">搜索订单</label>
            <input
              id="claim-search"
              v-model="claimSearch"
              type="search"
              class="input"
              placeholder="订单号、标题或需求"
              @keyup.enter="handleClaimSearch"
            />
          </div>
          <div>
            <label class="label" for="claim-boss-contact">老板ID</label>
            <input
              id="claim-boss-contact"
              v-model="claimBossContact"
              type="text"
              class="input"
              maxlength="64"
              placeholder="搜老板ID"
              @keyup.enter="handleClaimSearch"
            />
          </div>
          <div>
            <label class="label" for="claim-status">接单状态</label>
            <select id="claim-status" v-model="claimStatus" class="input">
              <option v-for="option in claimStatusOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
            </select>
          </div>
          <div class="flex gap-3 lg:self-end">
            <button type="button" class="btn-secondary !px-4 !py-2.5" @click="handleClaimSearch">搜索</button>
            <button type="button" class="btn-ghost !px-4 !py-2.5" @click="claimSearch = ''; claimBossContact = ''; handleClaimSearch()">重置</button>
          </div>
        </div>
        <p class="mt-3 text-xs text-ink-3">订单号是老板和打手共用的主编号，联系对方时直接报订单号。</p>
      </section>

      <div v-if="claimsError && activeTab === 'claims'" class="message-error flex flex-wrap items-center gap-x-3 gap-y-1">
        <span class="min-w-0 flex-1">{{ claimsError }}</span>
        <button type="button" class="filter-pill shrink-0" :disabled="claimsLoading" @click="fetchClaims(claimsPagination.page || 1)">
          {{ claimsLoading ? '加载中…' : '重新加载' }}
        </button>
      </div>

      <!-- 售后兜底「联系平台协助」的就近反馈（打开会话失败 / 会话已创建） -->
      <div
        v-if="afterSaleAssistMessage.text"
        class="flex flex-wrap items-center gap-x-3 gap-y-1"
        :class="afterSaleAssistMessage.type === 'error' ? 'message-error' : 'message-info'"
      >
        <span class="min-w-0 flex-1">{{ afterSaleAssistMessage.text }}</span>
      </div>

      <section v-if="claimsLoading && !hasClaimsCache" class="space-y-3" aria-busy="true">
        <div v-for="n in 3" :key="`cs-${n}`" class="skeleton-row">
          <div class="flex-1 space-y-3">
            <div class="skeleton-line h-4 w-2/5"></div>
            <div class="skeleton-line h-3 w-3/5"></div>
          </div>
        </div>
      </section>

      <section v-else-if="displayedClaims.length" class="space-y-3" :aria-busy="claimsLoading">
        <article
          v-for="claim in displayedClaims"
          :key="claim.id"
          class="surface-card cursor-pointer p-4 sm:p-5"
          @click="goToOrder(claim.order?.id || claim.order_id)"
        >
          <h2 class="truncate text-[15px] font-semibold text-ink-1">{{ claim.order?.title || claim.order?.game_name || '代练订单' }}</h2>
          <p v-if="claim.order && getMetaLine(claim.order)" class="mt-1.5 truncate text-[13px] tabular-nums text-ink-2">{{ getMetaLine(claim.order) }}</p>
          <p v-if="claim.order && buildSummary(claim.order)" class="mt-1.5 truncate text-sm text-ink-2">{{ buildSummary(claim.order) }}</p>
          <div v-if="claim.order && getAttachment(claim.order)" class="mt-3 overflow-hidden rounded-tile"><img :src="getAttachment(claim.order)" alt="订单附件" loading="lazy" class="max-h-40 w-full rounded object-cover" /></div>
          <div class="mt-4 border-t border-line-1 pt-3.5">
            <div class="flex flex-wrap items-end justify-between gap-3">
              <div class="min-w-0">
                <div class="flex flex-wrap items-center gap-2">
                  <span :class="getClaimSettlementDisplayMeta(claim).tagClass">{{ getClaimSettlementDisplayMeta(claim).label }}</span>
                  <span v-if="claim.order?.status === 'DISPUTED'" class="tag !bg-danger-soft !text-danger">订单争议中</span>
                  <!-- 售后兜底：该单有我作为打手的进行中售后时标记出来 -->
                  <span v-if="getPendingAfterSale(claim)" class="tag !bg-warning-soft !text-warning">售后处理中</span>
                  <!-- 发单员申请取消时直扣的保证金：打手在这里看到自己被扣了多少钱 -->
                  <span v-if="Number(claim.approved_deduction) > 0" class="tag !bg-danger-soft !text-danger">扣款 {{ formatPrice(claim.approved_deduction) }}</span>
                </div>
                <p class="mt-2 truncate text-[13px] text-ink-3">
                  {{ formatShortDate(claim.created_at) }} · 订单 #{{ claim.order?.id || claim.order_id }}<template v-if="claim.order?.boss_contact"> · 老板ID {{ claim.order.boss_contact }}</template><template v-if="claim.delivered_at"> · 交付于 {{ formatDateTime(claim.delivered_at) }}</template>
                </p>
                <!-- 售后兜底：暂时联系不上发单人时直达平台管理员，预填售后案情 -->
                <button
                  v-if="getPendingAfterSale(claim)"
                  type="button"
                  class="btn-ghost mt-2 !px-3 !py-1 !text-xs"
                  :disabled="afterSaleAssistLoadingId === Number(claim.order?.id || claim.order_id)"
                  @click.stop="contactPlatformForClaim(claim)"
                >
                  {{ afterSaleAssistLoadingId === Number(claim.order?.id || claim.order_id) ? '打开中...' : '联系平台协助' }}
                </button>
              </div>
              <div class="flex shrink-0 gap-2">
                <div class="info-tile info-tile--compact">
                  <p class="info-tile__label">价格</p>
                  <p class="info-tile__value text-sm font-semibold tabular-nums text-price">{{ claim.order ? formatOrderPrice(claim.order) : formatPrice(0) }}</p>
                </div>
                <div class="info-tile info-tile--compact">
                  <p class="info-tile__label">接单状态</p>
                  <p class="info-tile__value text-sm">{{ getClaimSettlementDisplayMeta(claim).label }}</p>
                </div>
              </div>
            </div>
          </div>
        </article>
      </section>

      <section v-else-if="!claimsLoading" class="empty-state">
        <div class="empty-state__icon" aria-hidden="true"><Gamepad2 :size="22" class="text-ink-3" /></div>
        <!-- 筛选/搜索命中 0 条时不能再说「还没接过单」，否则用户以为数据丢了 -->
        <h2 class="empty-state__title">{{ claimsEmptyTitle }}</h2>
        <p class="empty-state__copy">{{ claimsEmptyCopy }}</p>
      </section>

      <section v-if="claimsPagination.pages > 1" class="surface-card p-5">
        <div class="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
          <p class="text-sm text-ink-2">{{ claimsPagination.page }} / {{ claimsPagination.pages }} · {{ formatCount(claimsPagination.total) }}</p>
          <div class="flex items-center gap-2">
            <button class="btn-secondary !px-4 !py-2" :disabled="claimsPagination.page <= 1" @click="changeClaimPage(claimsPagination.page - 1)">上一页</button>
            <button class="btn-secondary !px-4 !py-2" :disabled="claimsPagination.page >= claimsPagination.pages" @click="changeClaimPage(claimsPagination.page + 1)">下一页</button>
          </div>
        </div>
      </section>
    </template>

    <!-- ── 我的派单：自己发布的订单（点进去审核交付、打款） ── -->
    <template v-else>
      <section class="surface-card p-4 sm:p-5">
        <div class="grid gap-4 lg:grid-cols-[1.2fr_1fr_240px_auto] lg:items-end">
          <div>
            <label class="label" for="order-search">订单号 / 游戏 / 需求</label>
            <input id="order-search" v-model="searchGame" type="search" class="input" placeholder="订单号、游戏名或需求内容" />
          </div>
          <div>
            <label class="label" for="order-boss-contact">老板ID</label>
            <input id="order-boss-contact" v-model="searchBossContact" type="text" class="input" maxlength="64" placeholder="搜老板ID" @keyup.enter="handleSearch" />
          </div>
          <div>
            <label class="label" for="order-status">状态</label>
            <select id="order-status" v-model="selectedStatus" class="input" @change="handleSearch">
              <option v-for="option in ORDER_STATUS_OPTIONS" :key="option.value" :value="option.value">{{ option.label }}</option>
            </select>
          </div>
          <div class="flex gap-3 lg:self-end">
            <button class="btn-secondary !px-4 !py-2.5" @click="handleSearch">筛选</button>
            <button class="btn-ghost !px-4 !py-2.5" @click="resetFilters">重置</button>
          </div>
        </div>
      </section>

      <!-- 无发单权限：引导自助申请或联系管理员；重建/续单入口同时隐藏，避免绕开门禁 -->
      <div v-if="!canPublish" class="message-info flex flex-wrap items-center gap-x-3 gap-y-2">
        <span class="min-w-0 flex-1">发单权限未开通。{{ publishApplyEnabled ? '可提交自助申请，' : '' }}管理员也可以为你单独或批量开通。</span>
        <router-link v-if="publishApplyEnabled" :to="{ name: 'publish-permission' }" class="filter-pill shrink-0">
          申请发单权限
        </router-link>
      </div>

      <section v-if="loading && !hasPublishedOrders" class="grid gap-4 xl:grid-cols-2" aria-busy="true">
        <div v-for="n in 4" :key="`skeleton-${n}`" class="skeleton-row">
          <div class="flex-1 space-y-3">
            <div class="skeleton-line h-4 w-2/5"></div>
            <div class="skeleton-line h-3 w-3/5"></div>
          </div>
        </div>
      </section>

      <section v-else-if="publishedOrders.length" class="grid gap-4 xl:grid-cols-2" :aria-busy="loading">
        <PublishedOrderCard v-for="order in publishedOrders" :key="order.id" :order="order" />
      </section>

      <section v-else-if="!loading" class="empty-state">
        <div class="empty-state__icon" aria-hidden="true"><Inbox :size="22" class="text-ink-3" /></div>
        <!-- 同上：筛选命中 0 条时说「没有符合条件的订单」，不要说「还没有派过单」 -->
        <h2 class="empty-state__title">{{ publishedEmptyTitle }}</h2>
        <p class="empty-state__copy">{{ publishedEmptyCopy }}</p>
      </section>

      <section v-if="pagination.pages > 1" class="surface-card p-5">
        <div class="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
          <p class="text-sm text-ink-2">
            {{ pagination.page }} / {{ pagination.pages }} · {{ formatCount(pagination.total) }}
          </p>
          <div class="flex items-center gap-2">
            <button class="btn-secondary !px-4 !py-2" :disabled="pagination.page <= 1" @click="handlePageChange(pagination.page - 1)">上一页</button>
            <button class="btn-secondary !px-4 !py-2" :disabled="pagination.page >= pagination.pages" @click="handlePageChange(pagination.page + 1)">下一页</button>
          </div>
        </div>
      </section>
    </template>

  </div>
</template>
