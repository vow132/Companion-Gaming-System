<script setup>
/** 老板视角的我的订单：按状态切换，点进复用现有订单详情（确认完成 / 评价 / 售后）。 */
import { onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import BossShell from '@/components/boss/BossShell.vue'
import EmptyState from '@/components/boss/EmptyState.vue'
import { bossApi, errorText, formatMoney } from '@/api/boss'
import { formatDateTime } from '@/utils/display'

const route = useRoute()
const router = useRouter()

const TABS = [
  { key: '', label: '全部' },
  { key: 'PENDING', label: '待接单' },
  { key: 'LOCKED', label: '进行中' },
  { key: 'DELIVERED', label: '待确认' },
  { key: 'COMPLETED', label: '已完成' },
  { key: 'AFTER_SALE', label: '售后' },
  { key: 'CANCELLED', label: '已取消' },
]
const STATUS_TEXT = {
  PENDING: '等待达人接单',
  LOCKED: '达人服务中',
  DELIVERED: '待你确认完成',
  COMPLETED: '已完成',
  DISPUTED: '争议处理中',
  CANCELLED: '已取消',
}
function statusText(order) {
  if (order.after_sale_pending) return '售后处理中'
  if (order.cancel_pending) return '取消协商中'
  if (order.pending_review_count > 0) return '待你确认完成'
  return STATUS_TEXT[order.status] || order.status
}

function paidTotal(order) {
  return order.publisher_paid_amount == null ? null : Number(order.publisher_paid_amount)
}

const SOURCE_TEXT = { PRODUCT: '平台商品', SERVICE: '达人服务卡', CUSTOM: '自定义发单' }

const status = ref(route.query.status || '')
const orders = ref([])
const page = ref(1)
const pages = ref(1)
const loading = ref(true)
const loadingMore = ref(false)
const error = ref('')
let loadSequence = 0

async function load(reset = true) {
  if (!reset && (loadingMore.value || loading.value || page.value >= pages.value)) return
  const sequence = ++loadSequence
  const next = reset ? 1 : page.value + 1
  if (reset) { orders.value = []; pages.value = 1 }
  loading.value = reset
  loadingMore.value = !reset
  error.value = ''
  try {
    const data = await bossApi.myOrders({ status: status.value, page: next, page_size: 15 })
    if (sequence !== loadSequence) return
    orders.value = reset ? data.items : [...orders.value, ...data.items]
    page.value = next
    pages.value = data.pages
  } catch (e) {
    if (sequence === loadSequence) error.value = errorText(e, '订单加载失败')
  } finally {
    if (sequence === loadSequence) { loading.value = false; loadingMore.value = false }
  }
}

watch(status, (value) => {
  router.replace({ query: { status: value || undefined } })
  load(true)
})

onMounted(() => load(true))
</script>

<template>
  <BossShell title="我的订单">
    <div class="bx-container max-w-3xl pt-4 md:pt-12">
      <h1 class="bx-display hidden text-5xl md:block">我的订单</h1>
      <div class="bx-scroll-x -mx-4 mt-0 px-4 md:mx-0 md:mt-6 md:px-0">
        <button
          v-for="tab in TABS"
          :key="tab.key"
          type="button"
          class="bx-chip"
          :class="{ 'bx-chip-active': status === tab.key }"
          @click="status = tab.key"
        >{{ tab.label }}</button>
      </div>

      <p v-if="error" class="message-error mt-4" role="alert">{{ error }} <button type="button" class="underline" @click="load(!orders.length)">重试</button></p>
      <div v-if="loading" class="mt-5 space-y-3">
        <div v-for="n in 4" :key="n" class="bx-skeleton h-28" />
      </div>
      <template v-else-if="orders.length">
        <ul class="mt-5 space-y-3">
          <li v-for="order in orders" :key="order.id">
            <router-link :to="{ name: 'order-detail', params: { id: order.id } }" class="order">
              <div class="flex items-center justify-between gap-3 text-xs">
                <span class="bx-faint bx-num">#{{ order.id }} · {{ SOURCE_TEXT[order.order_source] || '订单' }}</span>
                <span class="state" :class="`state--${order.status}`">{{ statusText(order) }}</span>
              </div>
              <p class="mt-3 line-clamp-2 text-[15px] font-semibold leading-snug">{{ order.title || order.game_name }}</p>
              <div class="mt-3 flex items-end justify-between">
                <span class="text-xs bx-faint">{{ formatDateTime(order.created_at) }} · 查看详情</span>
                <span class="text-right">
                  <span class="block text-xs bx-faint">实付（扣除退款）</span>
                  <span class="bx-price text-2xl">{{ paidTotal(order) == null ? '—' : `¥${formatMoney(paidTotal(order))}` }}</span>
                </span>
              </div>
            </router-link>
          </li>
        </ul>
        <div v-if="page < pages" class="mt-6 flex justify-center">
          <button type="button" class="bx-btn bx-btn-ghost" :disabled="loadingMore" @click="load(false)">加载更多</button>
        </div>
      </template>
      <EmptyState v-else-if="!error" title="还没有订单" hint="去首页挑一项服务吧">
        <router-link :to="{ name: 'home' }" class="bx-btn bx-btn-primary">去逛逛</router-link>
      </EmptyState>
    </div>
  </BossShell>
</template>

<style scoped>
.order {
  display: block;
  padding: 18px;
  border-radius: 20px;
  background: var(--bx-surface);
  border: 1px solid var(--bx-line);
  transition: border-color 0.2s;
}
.order:hover { border-color: var(--bx-line-strong); }
.state { font-weight: 600; color: var(--bx-ink-2); }
.state--PENDING { color: var(--bx-busy); }
.state--LOCKED { color: var(--bx-ink); }
.state--DELIVERED { color: var(--bx-accent); }
.state--COMPLETED { color: var(--bx-ok); }
.state--CANCELLED { color: var(--bx-ink-3); }
</style>
