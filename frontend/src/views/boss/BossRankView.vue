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
    if (requestedTab === 'booster' && error?.status === 401) needLogin.value = true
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
          <li v-for="row in podium" :key="row.rank" class="podium__item min-w-0" :class="`podium__item--${row.rank}`">
            <span class="podium__badge" :class="`podium__badge--${row.rank}`">{{ row.rank }}</span>
            <img v-if="row.avatar" :src="row.avatar" :alt="row.name" class="podium__avatar" />
            <span v-else class="podium__avatar podium__avatar--initial" aria-hidden="true">{{ (row.name || '?').slice(0, 1) }}</span>
            <p class="mt-2.5 w-full truncate text-center text-sm font-semibold sm:text-base">{{ row.name }}</p>
            <p class="mt-1 bx-num text-xs bx-muted sm:text-sm">¥{{ formatMoney(row.value) }}</p>
            <p v-if="row.sub" class="mt-0.5 text-[11px] bx-faint bx-num">{{ row.sub }}</p>
          </li>
        </ol>
        <ul v-if="rest.length" class="mt-3 overflow-hidden bx-card-flat">
          <li v-for="(row, index) in rest" :key="row.rank" class="flex items-center gap-3 px-4 py-3 sm:gap-4 sm:px-5 sm:py-3.5" :class="{ 'border-t bx-hairline': index > 0 }">
            <span class="bx-display w-7 shrink-0 text-center text-xl bx-faint bx-num sm:w-8 sm:text-2xl">{{ row.rank }}</span>
            <img v-if="row.avatar" :src="row.avatar" :alt="row.name" class="rank-row__avatar shrink-0" />
            <span v-else class="rank-row__avatar rank-row__avatar--initial shrink-0" aria-hidden="true">{{ (row.name || '?').slice(0, 1) }}</span>
            <span class="min-w-0 flex-1 truncate text-sm font-medium sm:text-base">{{ row.name }}</span>
            <span v-if="row.sub" class="shrink-0 text-xs bx-faint bx-num">{{ row.sub }}</span>
            <span class="shrink-0 bx-num text-sm font-medium">¥{{ formatMoney(row.value) }}</span>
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
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
  align-items: end;
}
.podium__item {
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 14px 10px;
  border-radius: 20px;
  background: var(--bx-surface);
  border: 1px solid var(--bx-line);
  transition: transform 0.18s ease, border-color 0.18s ease;
}
.podium__item--1 {
  order: 2;
  padding-top: 22px;
  padding-bottom: 20px;
  border-color: rgba(212, 175, 106, 0.48);
  background: linear-gradient(180deg, rgba(212, 175, 106, 0.14), var(--bx-surface) 72%);
}
.podium__item--2 {
  order: 1;
  border-color: rgba(148, 163, 184, 0.35);
}
.podium__item--3 {
  order: 3;
  border-color: rgba(180, 122, 82, 0.32);
}
.podium__badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 24px;
  height: 24px;
  padding: 0 7px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  margin-bottom: 10px;
}
.podium__badge--1 {
  background: linear-gradient(135deg, #f3dfb0 0%, #d4af6a 100%);
  color: #17130d;
}
.podium__badge--2 {
  background: rgba(148, 163, 184, 0.22);
  color: var(--bx-ink);
}
.podium__badge--3 {
  background: rgba(180, 122, 82, 0.2);
  color: var(--bx-ink);
}
.podium__avatar {
  width: 44px;
  height: 44px;
  border-radius: 999px;
  object-fit: cover;
  border: 2px solid var(--bx-line-strong);
}
.podium__item--1 .podium__avatar {
  width: 52px;
  height: 52px;
  border-color: #d4af6a;
}
.podium__avatar--initial {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  background: var(--bx-surface-2);
  color: var(--bx-ink);
  font-weight: 700;
  font-size: 16px;
}
.rank-row__avatar {
  width: 34px;
  height: 34px;
  border-radius: 999px;
  object-fit: cover;
  border: 1px solid var(--bx-line);
}
.rank-row__avatar--initial {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  background: var(--bx-surface-2);
  color: var(--bx-ink-2);
  font-weight: 600;
  font-size: 13px;
}
@media (min-width: 640px) {
  .podium { gap: 12px; }
  .podium__item { padding: 18px 16px; border-radius: 22px; }
  .podium__item--1 { padding-top: 28px; padding-bottom: 24px; }
  .podium__avatar { width: 52px; height: 52px; }
  .podium__item--1 .podium__avatar { width: 62px; height: 62px; }
}
</style>
