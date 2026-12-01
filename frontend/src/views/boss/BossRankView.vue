<script setup>
/** 排行榜：陪玩榜（打手接单额，需登录）/ 客户点单榜（老板消费额，昵称脱敏）。 */
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import BossShell from '@/components/boss/BossShell.vue'
import EmptyState from '@/components/boss/EmptyState.vue'
import { bossApi, formatMoney } from '@/api/boss'
import { useAuthStore } from '@/stores/auth'

const route = useRoute()
const router = useRouter()
const authStore = useAuthStore()

const tab = ref(route.query.tab === 'customer' ? 'customer' : 'booster')
const period = ref('week')
const items = ref([])
const loading = ref(true)
const needLogin = ref(false)
const loadError = ref(false)
let loadSeq = 0

const PERIODS = [
  { value: 'day', label: '今日' },
  { value: 'week', label: '本周' },
  { value: 'all', label: '总榜' },
]

const rows = computed(() =>
  items.value.map((item) =>
    tab.value === 'booster'
      ? { rank: item.rank, name: item.username, avatar: item.avatar_url, value: item.amount, sub: '' }
      : { rank: item.rank, name: item.display_name, avatar: item.avatar_url, value: item.total_amount, sub: `${item.order_count} 单` },
  ),
)
const podium = computed(() => rows.value.slice(0, 3))
const rest = computed(() => rows.value.slice(3))

async function load() {
  const requestSeq = ++loadSeq
  const requestedTab = tab.value
  const requestedPeriod = period.value
  loading.value = true
  needLogin.value = false
  loadError.value = false
  items.value = []
  try {
    let result
    if (requestedTab === 'booster') {
      if (!authStore.accessToken) { needLogin.value = true; return }
      result = await bossApi.boosterRank(requestedPeriod)
    } else {
      result = await bossApi.customerRank(requestedPeriod)
    }
    if (requestSeq !== loadSeq) return
    items.value = result.items
  } catch (error) {
    if (requestSeq !== loadSeq) return
    if (requestedTab === 'booster' && error?.response?.status === 401) needLogin.value = true
    else loadError.value = true
  } finally {
    if (requestSeq === loadSeq) loading.value = false
  }
}

watch([tab, period, () => authStore.accessToken], () => {
  router.replace({ query: { tab: tab.value } }).catch(() => {})
  load()
}, { flush: 'sync' })
onMounted(load)
onUnmounted(() => { loadSeq += 1 })
</script>

<template>
  <BossShell title="排行榜">
    <div class="bx-container max-w-3xl pt-6 md:pt-12">
      <p class="bx-eyebrow">Leaderboard</p>
      <h1 class="bx-display mt-2 text-5xl md:text-7xl">{{ tab === 'booster' ? '陪玩榜' : '客户点单榜' }}</h1>

      <div class="mt-6 flex flex-wrap items-center justify-between gap-3">
        <div class="seg">
          <button type="button" :class="{ on: tab === 'booster' }" @click="tab = 'booster'">陪玩榜</button>
          <button type="button" :class="{ on: tab === 'customer' }" @click="tab = 'customer'">客户点单榜</button>
        </div>
        <div class="flex gap-1.5">
          <button
            v-for="item in PERIODS"
            :key="item.value"
            type="button"
            class="bx-chip"
            :class="{ 'bx-chip-active': period === item.value }"
            @click="period = item.value"
          >{{ item.label }}</button>
        </div>
      </div>

      <div v-if="loading" class="bx-skeleton mt-8 h-72" />
      <EmptyState v-else-if="needLogin" title="登录后查看陪玩榜">
        <router-link :to="{ name: 'login', query: { redirect: route.fullPath } }" class="bx-btn bx-btn-primary">登录</router-link>
      </EmptyState>
      <EmptyState v-else-if="loadError" title="榜单加载失败" hint="请检查网络后重试">
        <button type="button" class="bx-btn bx-btn-primary" @click="load">重试</button>
      </EmptyState>
      <EmptyState v-else-if="!rows.length" title="榜单虚位以待" hint="这个周期还没有数据" />

      <template v-else>
        <ol class="podium mt-8">
          <li v-for="row in podium" :key="row.rank" class="podium__item" :class="`podium__item--${row.rank}`">
            <span class="bx-display text-6xl md:text-7xl" :style="row.rank === 1 ? 'color: var(--bx-accent)' : ''">{{ row.rank }}</span>
            <p class="mt-3 truncate font-semibold">{{ row.name }}</p>
            <p class="mt-1 bx-num text-sm bx-muted">¥{{ formatMoney(row.value) }}</p>
          </li>
        </ol>
        <ul v-if="rest.length" class="mt-3 overflow-hidden bx-card-flat">
          <li v-for="(row, index) in rest" :key="row.rank" class="flex items-center gap-4 px-5 py-3.5" :class="{ 'border-t bx-hairline': index > 0 }">
            <span class="bx-display w-8 text-2xl bx-faint bx-num">{{ row.rank }}</span>
            <span class="flex-1 truncate">{{ row.name }}</span>
            <span v-if="row.sub" class="text-xs bx-faint">{{ row.sub }}</span>
            <span class="bx-num text-sm">¥{{ formatMoney(row.value) }}</span>
          </li>
        </ul>
      </template>
    </div>
  </BossShell>
</template>

<style scoped>
.seg {
  display: inline-flex;
  padding: 4px;
  border-radius: 999px;
  background: var(--bx-surface);
  border: 1px solid var(--bx-line);
}
.seg button {
  height: 34px;
  padding: 0 16px;
  border-radius: 999px;
  font-size: 14px;
  color: var(--bx-ink-2);
}
.seg button.on { background: var(--bx-cta); color: var(--bx-cta-ink); }
.podium {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 10px;
  align-items: end;
}
.podium__item {
  padding: 18px;
  border-radius: 22px;
  background: var(--bx-surface);
  border: 1px solid var(--bx-line);
}
.podium__item--1 { order: 2; padding-top: 36px; border-color: rgb(var(--bx-accent-rgb) / 0.4); background: linear-gradient(180deg, var(--bx-accent-soft), var(--bx-surface) 70%); }
.podium__item--2 { order: 1; }
.podium__item--3 { order: 3; }
</style>
