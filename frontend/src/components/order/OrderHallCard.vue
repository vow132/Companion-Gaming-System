<script>
import { inject } from 'vue'
import SignedImage from '@/components/SignedImage.vue'
export default { name:'OrderHallCard', components:{SignedImage}, props:{ order:{type:Object,required:true}, price:{type:Object,required:true} }, setup(){return inject('OrderHallCard-context')} }
</script>
<template>
      <article
        :class="['catalog-card cursor-pointer hall-order-card !rounded-[12px] !p-4', { 'hall-order-card--full': isFullOrder(order) }]"
        @click="goToOrder(order.id)"
      >
        <!-- 层级：价格 + 状态徽标 → 标题（最多 2 行）→ 摘要 → 元信息 chips → 分隔线 → 归属与操作 -->
        <div class="flex flex-wrap items-start justify-between gap-x-3 gap-y-2">
          <div>
            <p class="text-xs text-ink-2">{{ price.label }}</p>
            <p class="mt-1 text-2xl font-semibold tabular-nums leading-7 text-price">{{ price.value }}</p>
            <p v-if="price.detail" class="mt-1 text-xs tabular-nums text-ink-2">{{ price.detail }}</p>
          </div>
          <!-- 徽标组可换行：已抢空 / 拉黑限制 / 指定单 与价格并列时不互相挤 -->
          <div class="flex min-w-0 flex-wrap items-center justify-end gap-1.5">
            <span v-if="getDesignationBadgeLabel(order)" class="tag !bg-primary-soft !text-primary">{{ getDesignationBadgeLabel(order) }}</span>
            <span v-if="isFullOrder(order)" class="badge-cancelled shrink-0">已抢空</span>
            <!-- 被发单人拉黑：订单仍可点进详情，但不能接单 -->
            <span v-else-if="order.accept_blocked" class="tag shrink-0 !bg-danger-soft !text-danger">发单人已限制</span>
            <span v-else-if="!isOrderClaimable(order)" :class="[getOrderDisplayBadgeClass(order), 'shrink-0']">{{ getOrderDisplayStatus(order) }}</span>
          </div>
        </div>

        <!-- 标题：最多 2 行；发单人统一放到卡片底部 chip 区，避免同一信息出现两次 -->
        <p v-if="order.title" class="mt-3 line-clamp-2 break-words text-base font-semibold leading-6 text-ink-1">{{ order.title }}</p>

        <!-- 摘要：2 行 line-clamp，13px 次要色，不截字导致句子断在半截 -->
        <p v-if="buildSummary(order)" class="mt-3 line-clamp-2 break-words text-[13px] leading-5 text-ink-2">{{ buildSummary(order) }}</p>

        <!-- 炸单赔偿 / 到账时效 / 当前情况：独立 chip 自动换行 -->
        <div v-if="getMetaChips(order).length" class="mt-3 flex flex-wrap items-center gap-1.5">
          <span v-for="chip in getMetaChips(order)" :key="chip.key" :class="getMetaChipClass(chip)">{{ chip.label }}</span>
        </div>

        <!-- 抢单倒计时：pending 显示「加载中」（服务端下一轮对账补精确倒计时），
             有剩余秒数时明确区分当前剩余与配置的总等待时长 -->
        <div v-if="getAcceptWaitView(order).pending" class="mt-2">
          <span class="tag !bg-surface-3 !text-ink-2">等待时间加载中</span>
        </div>
        <div v-else-if="getAcceptWaitView(order).label" class="mt-2">
          <span class="tag !bg-warning-soft !text-warning tabular-nums">{{ getAcceptWaitView(order).label }}</span>
        </div>

        <div v-if="getAttachment(order)" class="mt-3 overflow-hidden rounded-tile"><SignedImage :raw-url="getAttachment(order)" alt="订单附件" class="max-h-40 w-full rounded object-cover" /></div>

        <!-- 底栏：分隔线以上是订单主体信息，以下拆成「归属 chips」与「编号 + 时间 + 操作」两行 -->
        <div class="mt-4 border-t border-line-1 pt-3">
          <div class="flex flex-wrap items-center gap-2 text-[13px]">
            <span class="tag min-w-0 max-w-full !bg-surface-3 font-medium !text-ink-1 truncate">{{ order.game_name }}</span>
            <span
              v-if="getPublisherNickname(order)"
              class="tag min-w-0 max-w-full truncate !bg-info-soft !text-info"
              :title="getPublisherNickname(order)"
            >发单人 · {{ getPublisherNickname(order) }}</span>
            <span v-if="getOrderUnreadCount(order.id)" class="tag shrink-0 !bg-warning-soft !text-warning">
              消息 {{ getOrderUnreadCount(order.id) }}
            </span>
          </div>
          <div class="mt-3 flex items-center justify-between gap-3">
            <div class="flex min-w-0 flex-wrap items-center gap-x-1.5 gap-y-0.5 text-[12px] tabular-nums text-ink-3">
              <span class="shrink-0 whitespace-nowrap">#{{ order.id }}</span>
              <span class="shrink-0" aria-hidden="true">·</span>
              <span class="shrink-0 whitespace-nowrap">发布于 {{ formatShortDate(order.created_at) }}</span>
            </div>
            <button
              type="button"
              class="btn-ghost shrink-0 !min-h-[36px] !px-4 !py-1.5"
              @click.stop="goToOrder(order.id)"
            >
              查看详情 →
            </button>
          </div>
        </div>
      </article>
</template>
