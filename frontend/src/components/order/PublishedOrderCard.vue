<script>
import { inject } from 'vue'

export default { name:'PublishedOrderCard', components:{}, props:{ order:{type:Object,required:true} }, setup(){return inject('PublishedOrderCard-context')} }
</script>
<template>
        <article
          class="catalog-card cursor-pointer"
          @click="goToOrder(order.id)"
        >
          <h2 class="truncate text-[15px] font-semibold text-ink-1">{{ order.title || order.game_name }}</h2>
          <p v-if="getMetaLine(order)" class="mt-1.5 truncate text-[13px] tabular-nums text-ink-2">{{ getMetaLine(order) }}</p>
          <p v-if="buildSummary(order)" class="mt-1.5 truncate text-sm text-ink-2">{{ buildSummary(order) }}</p>
          <div v-if="getAttachment(order)" class="mt-3 overflow-hidden rounded-tile"><img :src="getAttachment(order)" alt="订单附件" loading="lazy" class="max-h-40 w-full rounded object-cover" /></div>

          <div class="mt-4 border-t border-line-1 pt-3.5">
            <div class="flex flex-wrap items-end justify-between gap-3">
              <div class="min-w-0">
                <div class="flex flex-wrap items-center gap-2">
                  <span :class="getPublisherStatusMeta(order).badgeClass">{{ getPublisherStatusMeta(order).label }}</span>
                  <span v-if="getDesignationMeta(order)" class="tag !bg-primary-soft !text-primary">{{ getDesignationMeta(order) }}</span>
                  <!-- 售后处理中（只读标记）：申请/查看入口已迁到订单详情页操作卡，
                       列表只留状态可发现性，避免老板在列表里看不出哪单被发起了售后 -->
                  <span v-if="order.after_sale_pending" class="tag !bg-warning-soft !text-warning">售后处理中</span>
                  <span v-if="Number(order.pending_review_count)" class="tag !bg-warning-soft !text-warning">
                    {{ order.pending_review_count }} 人待确认
                  </span>
                  <span v-if="getOrderUnreadCount(order.id)" class="tag !bg-warning-soft !text-warning">
                    消息 {{ getOrderUnreadCount(order.id) }}
                  </span>
                </div>
                <p class="mt-2 truncate text-[13px] text-ink-3">{{ order.game_name }} · {{ formatShortDate(order.created_at) }} · #{{ order.id }}<template v-if="order.boss_contact"> · 老板ID {{ order.boss_contact }}</template><template v-if="getBoosterMetaText(order)"> · {{ getBoosterMetaText(order) }}</template></p>
              </div>
              <div class="flex shrink-0 gap-2">
                <div class="info-tile info-tile--compact">
                  <p class="info-tile__label">实付（扣除退款）</p>
                  <p class="info-tile__value text-sm font-semibold tabular-nums text-price">{{ publisherPaidAmount(order) == null ? '—' : formatPrice(publisherPaidAmount(order)) }}</p>
                </div>
                <div class="info-tile info-tile--compact">
                  <p class="info-tile__label">接单情况</p>
                  <p class="info-tile__value text-sm tabular-nums">{{ Number(order.claimed_count ?? 0) }} / {{ Number(order.max_claims ?? 1) }} 人</p>
                </div>
              </div>
            </div>
            <!-- 重建/续单：老板要求所有订单都可操作（打手一次性交全部单、进行中单
                 争议无回应时先派再谈），不再限状态；都带原单进创建页预填。
                 售后申请入口已迁到订单详情页右侧「操作」卡（2026-10-18），
                 列表只保留上方徽标行的「售后处理中」只读标记。 -->
            <div class="mt-3 flex flex-wrap justify-end gap-2">
              <button v-if="canManageFunds && order.status === 'DELIVERED'" type="button" class="btn-primary" :disabled="confirmingOrderId === order.id" @click.stop="quickConfirm(order)">确认完成</button>
              <button v-if="order.status === 'COMPLETED'" type="button" class="btn-secondary" @click.stop="goToOrder(order.id)">去评价</button>
              <button v-if="order.status === 'COMPLETED'" type="button" class="btn-secondary" @click.stop="buyAgain(order)">再来一单</button>
              <button
                v-if="canPublish"
                type="button"
                class="btn-secondary !px-4 !py-2"
                @click.stop="rebuildOrder(order.id)"
              >
                重建订单
              </button>
              <button
                v-if="canPublish"
                type="button"
                class="btn-secondary !px-4 !py-2"
                @click.stop="repeatOrder(order.id)"
              >
                续单
              </button>
              <button class="btn-secondary !px-4 !py-2" @click.stop="goToOrder(order.id)">
                {{ Number(order.pending_review_count) ? '去审核' : '详情' }}
              </button>
            </div>
          </div>
        </article>
</template>
