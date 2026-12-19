<script>
import { inject } from 'vue'
import { Package, Plus } from 'lucide-vue-next'

export default { name: 'AdminOrdersPanel', components: { Package, Plus }, setup() { return inject('admin-panel-context') } }
</script>

<template>
<section  class="surface-card admin-orders-panel">
      <div class="admin-orders-heading">
        <div>
          <h2 class="text-xl font-semibold text-ink-1">派单列表</h2>
          <p class="text-sm text-ink-3">共 {{ ordersOverview.total }} 单 · {{ ordersOverview.pendingReview }} 单待审核</p>
        </div>
        <button v-if="canDispatch" class="btn-primary inline-flex shrink-0 items-center gap-1.5 !px-5 !py-2" @click="openPublishModal"><Plus :size="15" aria-hidden="true" />发布订单</button>
      </div>
      <!-- 搜索/筛选：订单号精确命中优先，其次标题/游戏/需求内容；状态与用户端同口径 -->
      <div class="admin-orders-filters">
        <input
          v-model="orderSearch"
          type="search"
          class="input"
          placeholder="订单号、游戏名或需求内容"
          aria-label="搜索订单"
          @keyup.enter="handleOrderSearch"
        />
        <select v-model="orderStatusFilter" class="input" aria-label="订单状态筛选">
          <option v-for="option in ORDER_STATUS_OPTIONS" :key="option.value" :value="option.value">{{ option.label }}</option>
        </select>
        <button type="button" class="btn-secondary !px-4 !py-2" @click="handleOrderSearch">筛选</button>
        <button type="button" class="btn-ghost !px-4 !py-2" @click="resetOrderFilters">重置</button>
      </div>
      <div class="admin-orders-toolbar">
        <span class="text-sm text-ink-2">共 {{ ordersPagination.total }} 条记录</span>
        <div class="admin-bulk-actions" :class="{ 'is-empty': !selectedOrderIds.length }">
          <span v-if="selectedOrderIds.length" class="text-sm text-ink-2">已选 {{ selectedOrderIds.length }} 条</span>
          <button v-if="selectedOrderIds.length" class="btn-secondary !px-4 !py-2" @click="bulkOrderAction('pause')">批量暂停</button>
          <button v-if="selectedOrderIds.length" class="btn-secondary !px-4 !py-2" @click="bulkOrderAction('close')">批量截止</button>
          <button v-if="selectedOrderIds.length" class="btn-ghost !px-4 !py-2" @click="bulkOrderAction('archive')">批量归档</button>
        </div>
      </div>

      <div v-if="loadingOrders" class="mt-6 grid gap-4 xl:grid-cols-2" aria-busy="true">
        <div v-for="n in 4" :key="`order-skeleton-${n}`" class="skeleton h-44 !rounded-card"></div>
      </div>

      <div v-else-if="!orders.length" class="empty-state mt-6">
        <div class="empty-state__icon" aria-hidden="true"><Package :size="22" class="text-ink-3" /></div>
        <h3 class="empty-state__title">{{ orderSearch || orderStatusFilter ? '没有符合条件的订单' : '暂无订单' }}</h3>
        <p class="empty-state__copy">{{ orderSearch || orderStatusFilter ? '换个关键词或状态试试。' : '有新订单进来后，会出现在这里等待处理。' }}</p>
      </div>

      <div v-else class="mt-6 grid gap-4 xl:grid-cols-2">
        <article v-for="order in orders" :key="order.id" class="catalog-card admin-order-card cyber-corner cursor-pointer" :class="order.claim_status === 'CLOSED' || order.is_archived || ['COMPLETED', 'CANCELLED', 'EXPIRED'].includes(order.status) ? 'admin-order-card--ended' : ''" @click="goDispatchDetail(order)">
          <!-- 首行：订单标题 + 状态徽标；次行 #id · 游戏；再一行简介摘要 -->
          <div class="min-w-0">
            <div class="flex flex-wrap items-center gap-2">
              <h3 class="min-w-0 truncate text-lg font-semibold text-ink-1">{{ orderCardTitle(order) }}</h3>
              <span :class="getOrderStatusBadgeClass(getOrderDisplayStatus(order))">{{ dispatchStatusLabel(order) }}</span>
            </div>
            <p class="mt-1 truncate text-xs text-ink-3">
              #{{ order.id }} · {{ order.game_name }}
            </p>
            <!-- 发布人 + 来源标签 + 托管金额：一眼看出是管理员派的单还是哪个用户派的单 -->
            <p v-if="orderPublisher(order) || orderEscrowLabel(order)" class="mt-1 flex flex-wrap items-center gap-1.5 text-xs text-ink-3">
              <span v-if="isUserPublished(order)" class="tag !px-2 !py-0.5 !bg-primary-soft !text-primary">用户派单</span>
              <span v-else class="tag !px-2 !py-0.5">管理员派单</span>
              <span v-if="orderPublisher(order)">发布人：{{ orderPublisher(order) }}</span>
              <span v-if="orderEscrowLabel(order)" class="tag tabular-nums !px-2 !py-0.5">{{ orderEscrowLabel(order) }}</span>
            </p>
            <p v-if="buildOrderSummary(order)" class="mt-1.5 truncate text-sm text-ink-2">{{ buildOrderSummary(order) }}</p>
          </div>

          <!-- 数据行：红色价格 + 当前情况 X/Y 胶囊 + 审核计数 -->
          <div class="mt-3 flex flex-wrap items-center justify-between gap-2">
            <p class="text-lg font-semibold tabular-nums text-price">{{ orderPriceLabel(order) }}</p>
            <div class="flex flex-wrap items-center gap-2">
              <span class="tag tabular-nums">{{ orderClaimLabel(order) }}</span>
              <span v-if="order.disputed_claim_count" class="tag !bg-warning-soft !text-warning">待裁决 {{ order.disputed_claim_count }} 笔</span>
              <span v-if="Number(order.pending_review_count) > 0" class="tag tabular-nums !bg-warning-soft !text-warning">待审核 {{ order.pending_review_count }}</span>
              <span v-if="Number(order.settled_count) > 0" class="tag tabular-nums !bg-success-soft !text-success">已通过 {{ order.settled_count }}</span>
            </div>
          </div>

          <!-- 图片缩略条：点击 Lightbox 查看大图 -->
          <div v-if="normalizeOrderAttachments(order.attachments).length" class="admin-order-thumbs mt-3 flex gap-2">
            <button
              v-for="(image, index) in normalizeOrderAttachments(order.attachments)"
              :key="image.url"
              type="button"
              class="admin-order-thumb"
              :aria-label="`查看订单图片 ${index + 1}`"
              @click.stop="openOrderLightbox(order, index)"
            >
              <img :src="image.url" :alt="image.name || '订单图片'" loading="lazy" />
            </button>
          </div>

          <div class="mt-5 flex flex-wrap items-center justify-between gap-3 admin-order-footer">
            <label class="inline-flex min-h-[44px] items-center gap-2 text-sm text-ink-2" @click.stop><input v-model="selectedOrderIds" type="checkbox" :value="order.id" /> 批量选择</label>
            <p class="text-xs text-ink-3">{{ formatDateTime(order.created_at) }}</p>
            <button type="button" class="btn-secondary min-h-[44px] !px-4 !py-2" @click.stop="goDispatchDetail(order)">进入处理 →</button>
          </div>
        </article>
      </div>

      <!-- 分页：此前只拉前 50 条且无翻页，第 51 条起的订单后台看不到 -->
      <div v-if="ordersPagination.pages > 1" class="mt-5 flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <p class="text-sm text-ink-2">
          第 {{ ordersPagination.page }} / {{ ordersPagination.pages }} 页 · 共 {{ ordersPagination.total }} 条
        </p>
        <div class="flex items-center gap-2">
          <button class="btn-secondary !px-4 !py-2" :disabled="ordersPagination.page <= 1 || loadingOrders" @click="fetchOrders(ordersPagination.page - 1)">上一页</button>
          <button class="btn-secondary !px-4 !py-2" :disabled="ordersPagination.page >= ordersPagination.pages || loadingOrders" @click="fetchOrders(ordersPagination.page + 1)">下一页</button>
        </div>
      </div>
    </section>
</template>
