<script setup>
/**
 * 后台「财务报表」：对账汇总（按日 / 按月）+ 打手收入月报，均可导出 CSV（Excel 直接打开）。
 * 接口：GET /admin/finance/summary、GET /admin/finance/booster-income（format=csv 下载）。
 * 数据全部来自资金流水与平台收入，和钱包余额同源；时间按北京时间划分。
 */
import { computed, onMounted, ref } from 'vue'

import api from '@/utils/api'
import { formatPrice } from '@/utils/display'

function localDay(offsetDays = 0) {
  const d = new Date(Date.now() + 8 * 3600 * 1000 + offsetDays * 86400 * 1000)
  return d.toISOString().slice(0, 10)
}

const granularity = ref('day')
const start = ref(localDay(-29))
const end = ref(localDay(0))
const summary = ref(null)
const loading = ref(false)
const error = ref('')
const exportMessage = ref('')

const month = ref(localDay(0).slice(0, 7))
const boosters = ref([])
const boosterColumns = ref([])
const boosterLoading = ref(false)
const boosterError = ref('')

const HEADLINE = [
  { key: 'recharge', label: '充值到账' },
  { key: 'booster_income', label: '打手结算收入' },
  { key: 'platform_income', label: '平台服务费净收入' },
  { key: 'coupon_net', label: '优惠券净补贴' },
  { key: 'withdraw_paid', label: '渠道实付净额' },
  { key: 'platform_net', label: '平台经营净额' },
]

const headline = computed(() => {
  const totals = summary.value?.totals || {}
  return HEADLINE.map((item) => {
    const value = item.key === 'coupon_net'
      ? Number(totals.coupon_subsidy || 0) - Number(totals.coupon_reversal || 0)
      : Number(totals[item.key] || 0)
    return { ...item, value }
  })
})
const tableColumns = computed(() => summary.value?.columns || [])

function setGranularity(value) {
  granularity.value = value
  if (value === 'month') {
    start.value = `${end.value.slice(0, 4)}-01-01`
  } else {
    start.value = localDay(-29)
  }
}

async function loadSummary() {
  loading.value = true
  error.value = ''
  try {
    const res = await api.get('/admin/finance/summary', {
      params: { granularity: granularity.value, start: start.value, end: end.value },
    })
    summary.value = res.data
  } catch (err) {
    error.value = err.message || '加载失败'
  } finally {
    loading.value = false
  }
}

async function loadBoosters() {
  boosterLoading.value = true
  boosterError.value = ''
  try {
    const res = await api.get('/admin/finance/booster-income', { params: { month: month.value } })
    boosters.value = res.data.items || []
    boosterColumns.value = res.data.columns || []
  } catch (err) {
    boosterError.value = err.message || '加载失败'
  } finally {
    boosterLoading.value = false
  }
}

async function download(url, params, filename) {
  try {
    const res = await api.get(url, { params: { ...params, format: 'csv' }, responseType: 'blob' })
    if (res.status === 202) {
      exportMessage.value = JSON.parse(await res.data.text()).message
      return
    }
    const href = URL.createObjectURL(res.data)
    const link = document.createElement('a')
    link.href = href
    link.download = filename
    document.body.appendChild(link)
    link.click()
    link.remove()
    setTimeout(() => URL.revokeObjectURL(href), 1000)
  } catch (err) {
    error.value = err.message || '导出失败'
  }
}

function exportSummary() {
  download(
    '/admin/finance/summary',
    { granularity: granularity.value, start: start.value, end: end.value },
    `对账汇总-${start.value}-${end.value}.csv`,
  )
}

function exportBoosters() {
  download('/admin/finance/booster-income', { month: month.value }, `打手收入-${month.value}.csv`)
}

function cell(row, key) {
  if (key === 'period') return row.period
  if (key === 'username' || key === 'booster_level') return row[key] === 'ACE' ? '王牌' : row[key] === 'NORMAL' ? '普通' : row[key]
  if (key === 'user_id' || key === 'settled_orders') return row[key]
  return formatPrice(row[key])
}

onMounted(() => {
  loadSummary()
  loadBoosters()
})
</script>

<template>
  <section class="surface-card p-4 sm:p-6">
    <h2 class="text-2xl font-semibold text-ink-1">财务报表</h2>
    <p class="mt-2 text-sm text-ink-2">按北京时间汇总资金流水与平台收入，和钱包余额同源；可导出 CSV 直接用 Excel 打开。</p>

    <div class="mt-5 flex flex-wrap items-end gap-3">
      <div class="flex gap-2" role="group" aria-label="统计粒度">
        <button type="button" :class="granularity === 'day' ? 'filter-pill-active' : 'filter-pill'" @click="setGranularity('day')">按日</button>
        <button type="button" :class="granularity === 'month' ? 'filter-pill-active' : 'filter-pill'" @click="setGranularity('month')">按月</button>
      </div>
      <label class="text-sm text-ink-2">从 <input v-model="start" type="date" class="input mt-1 !w-auto" /></label>
      <label class="text-sm text-ink-2">到 <input v-model="end" type="date" class="input mt-1 !w-auto" /></label>
      <button type="button" class="btn-primary min-h-[40px] !px-4" :disabled="loading" @click="loadSummary">{{ loading ? '查询中...' : '查询' }}</button>
      <button type="button" class="btn-secondary min-h-[40px] !px-4" @click="exportSummary">导出 CSV</button>
    </div>

    <p v-if="error" class="message-error mt-4">{{ error }}</p>
    <p v-if="exportMessage" class="message-success mt-4" role="status">{{ exportMessage }}</p>

    <template v-if="summary">
      <div class="mt-5 grid grid-cols-2 gap-3 lg:grid-cols-4" data-testid="finance-snapshot">
        <article class="stat-card"><p class="text-xs text-ink-2">用户可用余额合计</p><p class="mt-2 text-xl font-semibold tabular-nums">{{ formatPrice(summary.snapshot.available_total) }}</p></article>
        <article class="stat-card"><p class="text-xs text-ink-2">冻结合计（托管 + 提现中）</p><p class="mt-2 text-xl font-semibold tabular-nums text-warning">{{ formatPrice(summary.snapshot.frozen_total) }}</p></article>
        <article class="stat-card"><p class="text-xs text-ink-2">保证金合计</p><p class="mt-2 text-xl font-semibold tabular-nums">{{ formatPrice(summary.snapshot.deposit_total) }}</p></article>
        <article class="stat-card"><p class="text-xs text-ink-2">待处理提现</p><p class="mt-2 text-xl font-semibold tabular-nums">{{ formatPrice(summary.snapshot.pending_withdrawals) }}</p></article>
      </div>
      <p class="mt-2 text-xs text-ink-3">以上为当前时刻的余额快照（不含管理员钱包）；下面是所选期间的发生额。</p>

      <div class="mt-4 grid grid-cols-2 gap-3 lg:grid-cols-6">
        <article v-for="item in headline" :key="item.key" class="stat-card">
          <p class="text-xs text-ink-2">{{ item.label }}</p>
          <p class="mt-2 text-lg font-semibold tabular-nums" :class="item.key === 'platform_net' ? (item.value >= 0 ? 'text-success' : 'text-danger') : 'text-ink-1'">{{ formatPrice(item.value) }}</p>
        </article>
      </div>

      <div class="mt-4 overflow-x-auto">
        <table class="data-table min-w-[1200px]">
          <thead>
            <tr>
              <th v-for="col in tableColumns" :key="col.key" class="whitespace-nowrap">{{ col.label }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in summary.rows" :key="row.period" class="tabular-nums">
              <td v-for="col in tableColumns" :key="col.key" class="whitespace-nowrap">{{ cell(row, col.key) }}</td>
            </tr>
            <tr v-if="summary.rows.length" class="border-t-2 border-line-2 font-semibold tabular-nums">
              <td>合计</td>
              <td v-for="col in tableColumns.slice(1)" :key="col.key" class="whitespace-nowrap">{{ formatPrice(summary.totals[col.key]) }}</td>
            </tr>
          </tbody>
        </table>
        <p v-if="!summary.rows.length" class="py-8 text-center text-sm text-ink-3">所选期间没有资金流水</p>
      </div>
    </template>

    <div class="mt-10 border-t border-line-1 pt-6">
      <div class="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h3 class="text-lg font-semibold text-ink-1">打手收入月报</h3>
          <p class="mt-1 text-xs text-ink-3">每位打手当月的结算收入、平台服务费、赔偿扣划与提现到账。</p>
        </div>
        <div class="flex flex-wrap items-end gap-3">
          <label class="text-sm text-ink-2">月份 <input v-model="month" type="month" class="input mt-1 !w-auto" /></label>
          <button type="button" class="btn-primary min-h-[40px] !px-4" :disabled="boosterLoading" @click="loadBoosters">查询</button>
          <button type="button" class="btn-secondary min-h-[40px] !px-4" @click="exportBoosters">导出 CSV</button>
        </div>
      </div>
      <p v-if="boosterError" class="message-error mt-4">{{ boosterError }}</p>
      <div class="mt-4 overflow-x-auto">
        <table class="data-table min-w-[760px]">
          <thead>
            <tr>
              <th v-for="col in boosterColumns" :key="col.key" class="whitespace-nowrap">{{ col.label }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in boosters" :key="row.user_id" class="tabular-nums">
              <td v-for="col in boosterColumns" :key="col.key" class="whitespace-nowrap">{{ cell(row, col.key) }}</td>
            </tr>
          </tbody>
        </table>
        <p v-if="!boosterLoading && !boosters.length" class="py-8 text-center text-sm text-ink-3">该月没有打手资金流水</p>
      </div>
    </div>
  </section>
</template>
