<script setup>
import { computed } from 'vue'
import { Inbox } from 'lucide-vue-next'
import { formatCount, formatDateTime, formatOrderPrice, formatPrice } from '@/utils/display'
import { getClaimSettlementMeta } from '@/utils/order'
const props = defineProps({ claims: { type:Array,default:()=>[] }, loading:Boolean, pagination:{type:Object,required:true}, now:Number })
const emit = defineEmits(['page'])
const emitPage = page => emit('page', page)
const pendingReviewClaims = computed(() => props.claims.filter(claim => getClaimSettlementMeta(claim, props.now).isPendingReview))
const pendingSettlementClaims = computed(() => props.claims.filter(claim => getClaimSettlementMeta(claim, props.now).isPendingSettlement))
</script>

<template>
    <section  class="surface-card p-4 sm:p-6 lg:p-8">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <h2 class="text-lg font-semibold text-ink-1">交付结算中的订单</h2>
        <div class="flex flex-wrap justify-end gap-2 text-xs font-semibold tabular-nums">
          <span v-if="pendingReviewClaims.length" class="tag !bg-warning-soft !text-warning">{{ pendingReviewClaims.length }} 单待审核</span>
          <span v-if="pendingSettlementClaims.length" class="tag !bg-info-soft !text-info">{{ pendingSettlementClaims.length }} 单待自动结算</span>
        </div>
      </div>
      <p class="mt-1 text-sm text-ink-3">已提交结束汇报的记录会在这里显示；审核通过后按结算时间自动入账。</p>

      <div v-if="loading" class="mt-4 space-y-2" aria-busy="true">
        <div v-for="n in 2" :key="`review-skeleton-${n}`" class="skeleton h-14 !rounded-tile"></div>
      </div>
      <div v-else-if="!claims.length" class="empty-state mt-4">
        <div class="empty-state__icon" aria-hidden="true"><Inbox :size="22" class="text-ink-3" /></div>
        <h4 class="empty-state__title">暂无交付结算中的订单</h4>
        <p class="empty-state__copy">完成订单并提交汇报后，会在这里查看审核和自动结算进度。</p>
      </div>
      <ul v-else class="mt-4 space-y-2">
        <li v-for="claim in claims" :key="claim.id" class="claims-item">
          <router-link :to="{ name: 'order-detail', params: { id: claim.order?.id || claim.order_id } }" class="flex items-center justify-between gap-3">
            <div class="min-w-0">
              <p class="truncate text-sm font-semibold text-ink-1">{{ claim.order?.title || claim.order?.game_name || '代练订单' }}</p>
              <p class="mt-1 text-xs text-ink-3">
                订单 #{{ claim.order?.id || claim.order_id }} · 接单记录 #{{ claim.id }} · {{ claim.order?.game_name || '' }}<template v-if="claim.delivered_at"> · 交付于 {{ formatDateTime(claim.delivered_at) }}</template>
              </p>
            </div>
            <div class="shrink-0 text-right">
              <p class="text-sm font-semibold tabular-nums text-price">{{ claim.order ? formatOrderPrice(claim.order) : formatPrice(0) }}</p>
              <p :class="['mt-0.5 text-xs', getClaimSettlementMeta(claim, now).tagClass]">{{ getClaimSettlementMeta(claim, now).label }}</p>
              <p v-if="getClaimSettlementMeta(claim, now).isPendingSettlement && claim.settlement_due_at" class="mt-1 text-xs text-ink-3">
                预计 {{ formatDateTime(claim.settlement_due_at) }} 自动结算
              </p>
              <p v-if="getClaimSettlementMeta(claim, now).countdown" class="mt-1 text-xs text-ink-3">
                {{ formatDateTime(claim.settlement_due_at) }} 自动入账
              </p>
            </div>
          </router-link>
        </li>
      </ul>
      <div v-if="!loading && pagination.pages > 1" class="mt-6 flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <p class="text-sm text-ink-2">
          {{ pagination.page }} / {{ pagination.pages }} · {{ formatCount(pagination.total) }} 单
        </p>
        <div class="flex items-center gap-2">
          <button class="btn-secondary !px-4 !py-2" :disabled="pagination.page <= 1" @click="emitPage(pagination.page - 1)">上一页</button>
          <button class="btn-secondary !px-4 !py-2" :disabled="pagination.page >= pagination.pages" @click="emitPage(pagination.page + 1)">下一页</button>
        </div>
      </div>
    </section>
</template>
<style scoped>
/* 审核中订单列表项（与运营台同款卡片样式） */
.claims-item {
  border-radius: 14px;
  border: 1px solid var(--line-1);
  background: var(--surface-2);
  padding: 12px;
}
</style>
