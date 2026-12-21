<script>
import { computed, inject, unref } from 'vue'
import { ReceiptText } from 'lucide-vue-next'

export default {
  name: 'AdminAfterSalesPanel',
  components: { ReceiptText },
  setup() {
    const context = inject('admin-panel-context')
    const role = inject('admin-current-role', 'OPERATOR')
    const canManageFunds = computed(() => ['SUPER_ADMIN', 'FINANCE'].includes(unref(role)))
    const canReviewCase = computed(() => canManageFunds.value || unref(role) === 'SUPPORT')
    return { ...context, canManageFunds, canReviewCase }
  },
}
</script>

<template>
<section  class="surface-card p-6 sm:p-8">
      <div class="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
        <h2 class="text-2xl font-semibold text-ink-1">售后管理</h2>
        <div class="flex flex-wrap gap-3">
          <input
            v-model="afterSaleOrderId"
            type="search"
            class="input min-w-[160px]"
            placeholder="订单号"
            aria-label="按订单号筛选售后"
            @keyup.enter="fetchAfterSales(1)"
          />
          <input
            v-model="afterSaleSearch"
            type="search"
            class="input min-w-[160px]"
            placeholder="订单号 / 标题 / 游戏"
            aria-label="搜索售后订单"
            @keyup.enter="fetchAfterSales(1)"
          />
          <select v-model="afterSaleStatus" class="input min-w-[140px]" aria-label="售后状态筛选" @change="fetchAfterSales(1)">
            <option v-for="option in AFTER_SALE_STATUS_OPTIONS" :key="option.value" :value="option.value">{{ option.label }}</option>
          </select>
          <button class="btn-secondary !px-4 !py-2" @click="fetchAfterSales(1)">筛选</button>
        </div>
      </div>

      <div v-if="afterSalesStore.adminAfterSalesLoading" class="mt-6 space-y-3" aria-busy="true">
        <div v-for="n in 4" :key="`as-skeleton-${n}`" class="skeleton h-36 !rounded-card"></div>
      </div>

      <div v-else-if="!afterSalesStore.adminAfterSales.length" class="empty-state mt-6">
        <div class="empty-state__icon" aria-hidden="true"><ReceiptText :size="22" class="text-ink-3" /></div>
        <h3 class="empty-state__title">暂无售后申请</h3>
        <p class="empty-state__copy">用户提交售后后，会按状态出现在这里。</p>
      </div>

      <div v-else class="mt-6 space-y-3">
        <article
          v-for="item in afterSalesStore.adminAfterSales"
          :key="item.id"
          class="catalog-card"
        >
          <div class="flex flex-wrap items-start justify-between gap-4">
            <div class="min-w-0 max-w-full space-y-2">
              <div class="flex flex-wrap items-center gap-2">
                <h3 class="text-xl font-semibold text-ink-1">#{{ afterSaleOrderLabel(item).id }} {{ afterSaleOrderLabel(item).title }}</h3>
                <span :class="['tag', getAfterSaleStatusTagClass(item.status)]">{{ getAfterSaleStatusLabel(item.status) }}</span>
              </div>
              <p class="text-sm text-ink-2">
                老板 {{ afterSaleBossName(item) }} · 打手 {{ afterSaleBoosterName(item) }}
              </p>
              <p class="text-xs text-ink-3">申请于 {{ formatDateTime(item.created_at) }}</p>
            </div>

            <div class="flex shrink-0 flex-col items-end gap-3">
              <p class="text-2xl font-semibold tabular-nums text-price">{{ formatPrice(item.amount) }}</p>
              <!-- 凭证缩略图：点击在站内灯箱看大图 -->
              <div v-if="afterSaleImageList(item).length" class="flex flex-wrap justify-end gap-2">
                <button
                  v-for="(image, index) in afterSaleImageList(item)"
                  :key="image.url || index"
                  type="button"
                  class="admin-order-thumb"
                  :aria-label="`查看售后凭证 ${index + 1}`"
                  @click.stop="openAfterSaleLightbox(item, index)"
                >
                  <img :src="image.url" :alt="image.name || `售后凭证 ${index + 1}`" loading="lazy" />
                </button>
              </div>
              <span v-else class="text-xs text-ink-3">未上传凭证</span>
            </div>
          </div>

          <!-- 原因：截断展示，点击弹窗看全文 -->
          <button type="button" class="mt-4 block w-full text-left" @click="afterSaleReasonDetail = item">
            <p class="truncate text-sm text-ink-2">{{ item.reason || '—' }}</p>
            <p class="helper-text">点击查看售后原因全文</p>
          </button>

          <div v-if="item.status === 'REJECTED' && item.decision_reason" class="message-error mt-4">
            驳回原因：{{ item.decision_reason }}
          </div>

          <div class="mt-4 flex flex-wrap items-center justify-end gap-3">
            <template v-if="item.status === 'PENDING'">
              <template v-if="canReviewCase">
              <button
                v-if="canManageFunds"
                type="button"
                class="btn-success min-h-[44px] !px-4 !py-2"
                :disabled="afterSalesStore.submitting"
                @click="openAfterSaleApproveModal(item)"
              >
                售后成功
              </button>
              <button
                type="button"
                class="btn-danger min-h-[44px] !px-4 !py-2"
                :disabled="afterSalesStore.submitting"
                @click="openAfterSaleRejectModal(item)"
              >
                驳回
              </button>
              <button
                type="button"
                class="btn-secondary min-h-[44px] !px-4 !py-2"
                :disabled="afterSalesStore.submitting"
                @click="openAfterSaleCloseModal(item)"
              >
                取消售后
              </button>
              <span v-if="!canManageFunds" class="text-xs text-ink-2">售后退款划账仅限财务或超级管理员处理</span>
              </template>
              <span v-else class="text-xs text-ink-2">待财务审核</span>
            </template>
            <span v-else class="text-xs text-ink-3">已处理</span>
          </div>
        </article>
      </div>

      <div v-if="afterSalesStore.adminAfterSalesPagination.pages > 1" class="mt-6 flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <p class="text-sm text-ink-2">
          {{ afterSalesStore.adminAfterSalesPagination.page }} / {{ afterSalesStore.adminAfterSalesPagination.pages }} · 共 {{ afterSalesStore.adminAfterSalesPagination.total }} 条
        </p>
        <div class="flex items-center gap-2">
          <button
            class="btn-secondary !px-4 !py-2"
            :disabled="afterSalesStore.adminAfterSalesPagination.page <= 1 || afterSalesStore.adminAfterSalesLoading"
            @click="fetchAfterSales(afterSalesStore.adminAfterSalesPagination.page - 1)"
          >
            上一页
          </button>
          <button
            class="btn-secondary !px-4 !py-2"
            :disabled="afterSalesStore.adminAfterSalesPagination.page >= afterSalesStore.adminAfterSalesPagination.pages || afterSalesStore.adminAfterSalesLoading"
            @click="fetchAfterSales(afterSalesStore.adminAfterSalesPagination.page + 1)"
          >
            下一页
          </button>
        </div>
      </div>
    </section>
</template>
