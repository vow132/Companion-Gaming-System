<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import {
  ClipboardList,
  Coins,
  Gamepad2,
  Star,
  TrendingUp,
  Trophy,
  Users,
} from 'lucide-vue-next'

import DashboardSection from '@/components/admin/DashboardSection.vue'
import EChart from '@/components/charts/EChart.vue'
import api from '@/utils/api'
import { formatMoneyFixed } from '@/utils/display'

const router = useRouter()

const overview = ref(null)
const orderTrend = ref(null)
const gameDist = ref(null)
const boosterRank = ref(null)
const userGrowth = ref(null)
const trendPeriod = ref('day')
const trendDays = 30
const periodLabels = { day: '日', week: '周', month: '月' }

const themeTick = ref(0)
let themeObserver = null

function cssVar(name, fallback = '#6e6e73') {
  if (typeof window === 'undefined' || typeof document === 'undefined') {
    return fallback
  }
  const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim()
  return value || fallback
}

const chartColors = computed(() => {
  void themeTick.value
  return {
    ink1: cssVar('--text-1', '#141210'),
    ink2: cssVar('--text-2', '#5f5b55'),
    ink3: cssVar('--text-3', '#9a958d'),
    line1: cssVar('--line-1', 'rgba(20,18,16,0.08)'),
    line2: cssVar('--line-2', 'rgba(20,18,16,0.16)'),
    primary: cssVar('--primary', '#d9532b'),
    price: cssVar('--price', '#d9532b'),
    success: cssVar('--success', '#248a3d'),
    warning: cssVar('--warning', '#b25000'),
    danger: cssVar('--danger', '#d70015'),
    info: cssVar('--info', '#0071e3'),
    surface: cssVar('--surface', '#ffffff'),
    elevated: cssVar('--elevated', '#ffffff'),
  }
})

const completionRate = computed(() => {
  const total = Number(overview.value?.total_orders || 0)
  const completed = Number(overview.value?.completed_orders || 0)
  if (!total) return '0.0'
  return ((completed / total) * 100).toFixed(1)
})

const northStarCards = computed(() => {
  if (!overview.value) return []
  const o = overview.value
  return [
    {
      label: '成交总额',
      value: formatMoneyFixed(o.total_revenue),
      hint: `累计完成 ${o.completed_orders ?? 0} 笔订单`,
      icon: TrendingUp,
      accent: 'text-price',
      iconTone: 'text-primary bg-primary-soft border-transparent',
    },
    {
      label: '服务费净收入',
      value: formatMoneyFixed(o.service_fee_total),
      hint: `本月净收入 ${formatMoneyFixed(o.service_fee_month)}`,
      icon: Coins,
      accent: 'text-success',
      iconTone: 'text-success bg-success-soft border-transparent',
    },
    {
      label: '总派单量',
      value: String(o.total_orders ?? 0),
      hint: `整体完成率 ${completionRate.value}%`,
      icon: ClipboardList,
      accent: 'text-ink-1',
      iconTone: 'text-info bg-info-soft border-transparent',
    },
    {
      label: '平台用户',
      value: String(o.total_users ?? 0),
      hint: `认证打手 ${o.total_boosters ?? 0} 人`,
      icon: Users,
      accent: 'text-ink-1',
      iconTone: 'text-ink-1 bg-surface-3 border-transparent',
    },
  ]
})

const pipelineItems = computed(() => {
  if (!overview.value) return []
  const o = overview.value
  return [
    { key: 'pending', status: 'PENDING', label: '待接单', value: o.pending_orders ?? 0, dot: 'bg-warning', valueClass: 'text-ink-1' },
    { key: 'active', status: 'LOCKED', label: '进行中', value: o.active_orders ?? 0, dot: 'bg-info', valueClass: 'text-ink-1' },
    { key: 'delivered', status: 'DELIVERED', label: '待审核', value: o.delivered_orders ?? 0, dot: 'bg-primary', valueClass: 'text-primary' },
    { key: 'completed', status: 'COMPLETED', label: '已完成', value: o.completed_orders ?? 0, dot: 'bg-success', valueClass: 'text-success' },
    { key: 'disputed', status: 'DISPUTED', label: '争议中', value: o.disputed_orders ?? 0, dot: 'bg-danger', valueClass: Number(o.disputed_orders) > 0 ? 'text-danger' : 'text-ink-1' },
  ]
})

const totalGamesOrders = computed(() => {
  if (!gameDist.value?.items?.length) return 0
  return gameDist.value.items.reduce((sum, item) => sum + Number(item.count || 0), 0)
})

const baseTooltip = (c) => ({
  backgroundColor: c.elevated,
  borderColor: c.line2,
  borderWidth: 1,
  padding: [10, 14],
  textStyle: { color: c.ink1, fontSize: 12 },
  extraCssText: 'border-radius: 10px; box-shadow: 0 12px 28px rgba(0,0,0,0.12);',
})

const orderTrendOption = computed(() => {
  if (!orderTrend.value?.points?.length) return null
  const pts = orderTrend.value.points
  const c = chartColors.value
  void themeTick.value
  return {
    backgroundColor: 'transparent',
    tooltip: { ...baseTooltip(c), trigger: 'axis' },
    legend: {
      top: 0,
      right: 0,
      itemWidth: 10,
      itemHeight: 10,
      textStyle: { color: c.ink2, fontSize: 12 },
      data: ['派单数', '金额'],
    },
    grid: { left: 8, right: 12, top: 58, bottom: 8, containLabel: true },
    xAxis: {
      type: 'category',
      data: pts.map((p) => p.date),
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { color: c.ink3, fontSize: 11, margin: 12 },
    },
    yAxis: [
      {
        type: 'value',
        name: '单数',
        nameGap: 12,
        nameTextStyle: { color: c.ink3, fontSize: 11 },
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { color: c.ink3, fontSize: 11 },
        splitLine: { lineStyle: { color: c.line1, type: 'dashed' } },
      },
      {
        type: 'value',
        name: '金额 (¥)',
        nameGap: 12,
        nameTextStyle: { color: c.ink3, fontSize: 11 },
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { color: c.ink3, fontSize: 11 },
        splitLine: { show: false },
      },
    ],
    series: [
      {
        name: '派单数',
        type: 'bar',
        barMaxWidth: 22,
        data: pts.map((p) => p.count),
        itemStyle: { color: hexToRgba(c.info, 0.78), borderRadius: [6, 6, 0, 0] },
      },
      {
        name: '金额',
        type: 'line',
        yAxisIndex: 1,
        data: pts.map((p) => p.revenue),
        smooth: 0.35,
        showSymbol: false,
        symbolSize: 7,
        lineStyle: { color: c.primary, width: 2.5 },
        itemStyle: { color: c.primary },
        areaStyle: {
          color: {
            type: 'linear',
            x: 0, y: 0, x2: 0, y2: 1,
            colorStops: [
              { offset: 0, color: hexToRgba(c.primary, 0.22) },
              { offset: 1, color: hexToRgba(c.primary, 0.0) },
            ],
          },
        },
      },
    ],
  }
})

const gameDistOption = computed(() => {
  if (!gameDist.value?.items?.length) return null
  const items = gameDist.value.items
  const c = chartColors.value
  void themeTick.value
  const palette = [c.primary, c.info, c.success, '#7c6af0', '#e09f2d', '#1fa6a0', '#c75b7a', '#6b7280']
  return {
    backgroundColor: 'transparent',
    color: palette,
    tooltip: { ...baseTooltip(c), trigger: 'item', formatter: '{b}: {c}单 ({d}%)' },
    legend: {
      type: 'scroll',
      bottom: 0,
      itemWidth: 10,
      itemHeight: 10,
      textStyle: { color: c.ink2, fontSize: 11 },
    },
    series: [
      {
        type: 'pie',
        radius: ['54%', '76%'],
        center: ['50%', '43%'],
        avoidLabelOverlap: true,
        itemStyle: { borderRadius: 6, borderColor: c.surface, borderWidth: 3 },
        label: { show: false },
        emphasis: {
          scaleSize: 6,
          label: { show: false },
        },
        data: items.map((g) => ({ value: g.count, name: g.game_name })),
      },
    ],
  }
})

const userGrowthOption = computed(() => {
  if (!userGrowth.value?.points?.length) return null
  const pts = userGrowth.value.points
  const c = chartColors.value
  void themeTick.value
  return {
    backgroundColor: 'transparent',
    tooltip: { ...baseTooltip(c), trigger: 'axis' },
    legend: {
      top: 0,
      right: 0,
      itemWidth: 10,
      itemHeight: 10,
      textStyle: { color: c.ink2, fontSize: 12 },
      data: ['新增用户', '累计用户'],
    },
    grid: { left: 8, right: 12, top: 58, bottom: 8, containLabel: true },
    xAxis: {
      type: 'category',
      data: pts.map((p) => p.date),
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { color: c.ink3, fontSize: 11, margin: 12 },
    },
    yAxis: [
      {
        type: 'value',
        name: '新增',
        nameGap: 12,
        nameTextStyle: { color: c.ink3, fontSize: 11 },
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { color: c.ink3, fontSize: 11 },
        splitLine: { lineStyle: { color: c.line1, type: 'dashed' } },
      },
      {
        type: 'value',
        name: '累计',
        nameGap: 12,
        nameTextStyle: { color: c.ink3, fontSize: 11 },
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { color: c.ink3, fontSize: 11 },
        splitLine: { show: false },
      },
    ],
    series: [
      {
        name: '新增用户',
        type: 'bar',
        barMaxWidth: 22,
        data: pts.map((p) => p.new_users),
        itemStyle: { color: hexToRgba(c.info, 0.78), borderRadius: [6, 6, 0, 0] },
      },
      {
        name: '累计用户',
        type: 'line',
        yAxisIndex: 1,
        data: pts.map((p) => p.cumulative),
        smooth: 0.35,
        showSymbol: false,
        lineStyle: { color: c.success, width: 2.5 },
        itemStyle: { color: c.success },
        areaStyle: {
          color: {
            type: 'linear',
            x: 0, y: 0, x2: 0, y2: 1,
            colorStops: [
              { offset: 0, color: hexToRgba(c.success, 0.18) },
              { offset: 1, color: hexToRgba(c.success, 0.0) },
            ],
          },
        },
      },
    ],
  }
})

const sources = {
  overview: { target: overview, fetch: () => api.get('/admin/dashboard/overview') },
  orderTrend: { target: orderTrend, fetch: () => api.get('/admin/dashboard/order-trend', { params: { period: trendPeriod.value, days: trendDays } }) },
  gameDist: { target: gameDist, fetch: () => api.get('/admin/dashboard/game-distribution') },
  boosterRank: { target: boosterRank, fetch: () => api.get('/admin/dashboard/booster-ranking', { params: { limit: 10 } }) },
  userGrowth: { target: userGrowth, fetch: () => api.get('/admin/dashboard/user-growth', { params: { days: trendDays } }) },
}
const sectionStatus = reactive(Object.fromEntries(Object.keys(sources).map(key => [key, 'loading'])))
const requests = new Map()

async function loadSection(key) {
  const source = sources[key]
  const request = Symbol(key)
  requests.set(key, request)
  sectionStatus[key] = 'loading'
  try {
    const { data } = await source.fetch()
    if (requests.get(key) !== request) return
    source.target.value = data
    sectionStatus[key] = 'ready'
  } catch {
    if (requests.get(key) === request) sectionStatus[key] = 'error'
  }
}

function changeTrendPeriod(period) {
  if (period === trendPeriod.value) return
  trendPeriod.value = period
  loadSection('orderTrend')
}

function goOrders(status = '') {
  router.push({ name: 'admin', query: status ? { tab: 'orders', status } : { tab: 'orders' } })
}

function rankBadgeClass(idx) {
  if (idx === 0) return 'bg-[#fef3c7] text-[#92400e] dark:bg-[#451a03] dark:text-[#fcd34d]'
  if (idx === 1) return 'bg-surface-3 text-ink-1'
  if (idx === 2) return 'bg-[#ffedd5] text-[#9a3412] dark:bg-[#431407] dark:text-[#fdba74]'
  return 'text-ink-3'
}

function levelColor(level) {
  const c = chartColors.value
  void themeTick.value
  const map = {
    master: c.price,
    diamond: c.info,
    gold: c.warning,
    silver: c.ink3,
    bronze: c.ink2,
  }
  return map[level] || c.ink2
}

function hexToRgba(hex, alpha) {
  const safe = String(hex || '').replace('#', '').trim()
  if (safe.length !== 6) {
    return `rgba(217, 83, 43, ${alpha})`
  }
  const red = Number.parseInt(safe.slice(0, 2), 16)
  const green = Number.parseInt(safe.slice(2, 4), 16)
  const blue = Number.parseInt(safe.slice(4, 6), 16)
  return `rgba(${red}, ${green}, ${blue}, ${alpha})`
}

onMounted(() => {
  for (const key of Object.keys(sources)) loadSection(key)
  if (typeof MutationObserver === 'undefined') {
    return
  }
  themeObserver = new MutationObserver(() => {
    themeTick.value += 1
  })
  themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['class'] })
})

onBeforeUnmount(() => {
  requests.clear()
  themeObserver?.disconnect()
  themeObserver = null
})
</script>

<template>
  <div class="space-y-5">
    <DashboardSection :status="sectionStatus.overview" label="运营总览" @retry="loadSection('overview')">
      <div class="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <article v-for="card in northStarCards" :key="card.label" class="admin-kpi-card">
          <div class="flex items-start justify-between gap-3">
            <div class="min-w-0">
              <p class="text-[13px] font-medium text-ink-2">{{ card.label }}</p>
              <p class="mt-2 text-2xl font-bold tracking-tight tabular-nums" :class="card.accent">{{ card.value }}</p>
            </div>
            <span class="admin-kpi-icon" :class="card.iconTone">
              <component :is="card.icon" :size="16" :stroke-width="1.85" aria-hidden="true" />
            </span>
          </div>
          <p class="mt-3 text-xs tabular-nums text-ink-3">{{ card.hint }}</p>
        </article>
      </div>

      <div class="admin-pipeline mt-4" role="group" aria-label="订单状态分布">
        <button
          v-for="item in pipelineItems"
          :key="item.key"
          type="button"
          class="admin-pipeline__cell"
          @click="goOrders(item.status)"
        >
          <span class="flex items-center gap-2 text-xs font-medium text-ink-2">
            <span class="h-2 w-2 rounded-full" :class="item.dot" aria-hidden="true"></span>
            {{ item.label }}
          </span>
          <span class="text-xl font-semibold tabular-nums" :class="item.valueClass">{{ item.value }}</span>
        </button>
      </div>
    </DashboardSection>

    <!-- 派单趋势与游戏分布 -->
    <div class="grid gap-5 xl:grid-cols-[1.3fr_0.7fr]">
      <section class="surface-card p-5">
        <div class="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 class="text-base font-semibold text-ink-1">派单趋势</h3>
            <p class="mt-0.5 text-xs text-ink-3">最近 {{ trendDays }} 天 · 按{{ periodLabels[trendPeriod] }}汇总</p>
          </div>
          <div class="inline-flex rounded-[10px] border border-line-1 bg-surface-2 p-0.5">
            <button
              v-for="(label, p) in periodLabels"
              :key="p"
              type="button"
              :aria-pressed="trendPeriod === p"
              class="rounded-[8px] px-3 py-1 text-xs font-medium transition-colors"
              :class="trendPeriod === p ? 'bg-surface text-ink-1 shadow-sm' : 'text-ink-2 hover:text-ink-1'"
              @click="changeTrendPeriod(p)"
            >
              {{ label }}
            </button>
          </div>
        </div>
        <DashboardSection :status="sectionStatus.orderTrend" label="派单趋势" @retry="loadSection('orderTrend')">
          <EChart v-if="orderTrendOption" :option="orderTrendOption" height="310px" class="mt-3" />
          <div v-else class="empty-state mt-4 !py-10">
            <div class="empty-state__icon !h-11 !w-11" aria-hidden="true">
              <TrendingUp :size="20" class="text-ink-3" />
            </div>
            <p class="empty-state__copy">暂无趋势数据</p>
          </div>
        </DashboardSection>
      </section>

      <section class="surface-card p-5">
        <div>
          <h3 class="text-base font-semibold text-ink-1">游戏分布</h3>
          <p class="mt-0.5 text-xs text-ink-3">按历史派单占比</p>
        </div>
        <DashboardSection :status="sectionStatus.gameDist" label="游戏分布" @retry="loadSection('gameDist')">
          <div v-if="gameDistOption" class="relative mt-3">
            <EChart :option="gameDistOption" height="310px" />
            <div class="pointer-events-none absolute inset-x-0 top-[43%] flex -translate-y-1/2 flex-col items-center justify-center text-center">
              <span class="text-2xl font-bold tabular-nums text-ink-1">{{ totalGamesOrders }}</span>
              <span class="mt-0.5 text-xs text-ink-3">总单量</span>
            </div>
          </div>
          <div v-else class="empty-state mt-4 !py-10">
            <div class="empty-state__icon !h-11 !w-11" aria-hidden="true">
              <Gamepad2 :size="20" class="text-ink-3" />
            </div>
            <p class="empty-state__copy">暂无分布数据</p>
          </div>
        </DashboardSection>
      </section>
    </div>

    <!-- 用户增长 -->
    <section class="surface-card p-5">
      <div>
        <h3 class="text-base font-semibold text-ink-1">用户增长</h3>
        <p class="mt-0.5 text-xs text-ink-3">最近 {{ trendDays }} 天新增与累计注册趋势</p>
      </div>
      <DashboardSection :status="sectionStatus.userGrowth" label="用户增长" @retry="loadSection('userGrowth')">
        <EChart v-if="userGrowthOption" :option="userGrowthOption" height="270px" class="mt-3" />
        <div v-else class="empty-state mt-4 !py-10">
          <div class="empty-state__icon !h-11 !w-11" aria-hidden="true">
            <Users :size="20" class="text-ink-3" />
          </div>
          <p class="empty-state__copy">暂无增长数据</p>
        </div>
      </DashboardSection>
    </section>

    <!-- 打手排行榜 -->
    <section class="surface-card p-5">
      <div class="flex items-center justify-between gap-3">
        <div>
          <h3 class="text-base font-semibold text-ink-1">打手排行榜</h3>
          <p class="mt-0.5 text-xs text-ink-3">按累计营收排序 · Top 10</p>
        </div>
      </div>

      <DashboardSection :status="sectionStatus.boosterRank" label="打手排行榜" @retry="loadSection('boosterRank')">
        <div v-if="!boosterRank?.items?.length" class="empty-state mt-4 !py-10">
          <div class="empty-state__icon !h-11 !w-11" aria-hidden="true">
            <Trophy :size="20" class="text-ink-3" />
          </div>
          <p class="empty-state__copy">暂无排行数据</p>
        </div>

        <div v-else class="mt-4 overflow-x-auto">
          <table class="data-table">
            <thead>
              <tr>
                <th class="w-12">排名</th>
                <th>打手</th>
                <th class="text-right">信誉</th>
                <th>等级</th>
                <th class="text-right">完成</th>
                <th class="text-right">评分</th>
                <th class="text-right">收入</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="(b, idx) in boosterRank.items"
                :key="b.user_id"
                class="cursor-pointer"
                @click="router.push(`/booster/${b.user_id}`)"
              >
                <td>
                  <span
                    class="inline-flex h-6 w-6 items-center justify-center rounded-full text-xs font-semibold tabular-nums"
                    :class="rankBadgeClass(idx)"
                  >
                    {{ idx + 1 }}
                  </span>
                </td>
                <td>
                  <div class="flex items-center gap-2.5">
                    <div class="flex h-8 w-8 shrink-0 items-center justify-center rounded-[10px] border border-line-1 bg-surface-2 text-xs font-semibold text-ink-1">
                      {{ b.username?.slice(0, 1) }}
                    </div>
                    <span class="font-medium text-ink-1">{{ b.username }}</span>
                  </div>
                </td>
                <td class="text-right tabular-nums text-ink-2">{{ b.credit_score }}</td>
                <td>
                  <span
                    class="tag !px-2.5 !py-0.5 !text-[11px]"
                    :style="{ color: levelColor(b.credit_level), borderColor: levelColor(b.credit_level) + '40', backgroundColor: levelColor(b.credit_level) + '14' }"
                  >
                    {{ b.credit_level }}
                  </span>
                </td>
                <td class="text-right tabular-nums text-ink-1">{{ b.total_completed }}</td>
                <td class="text-right tabular-nums text-warning">
                  <span class="inline-flex items-center justify-end gap-1">
                    <Star :size="12" class="fill-current" aria-hidden="true" />
                    {{ Number(b.avg_rating).toFixed(1) }}
                  </span>
                </td>
                <td class="text-right font-semibold tabular-nums text-price">{{ formatMoneyFixed(b.total_revenue) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </DashboardSection>
    </section>
  </div>
</template>
