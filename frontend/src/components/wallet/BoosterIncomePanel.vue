<script setup>
/**
 * 打手：分成档位 + 收入月报（GET /me/commission、GET /me/income-report）。
 *
 * 档位只影响「按全局费率收费」的订单；发单人逐单自定义费率的订单按订单费率结算。
 */
import { computed, onMounted, ref } from 'vue'

import api from '@/utils/api'
import { formatPrice } from '@/utils/display'

const commission = ref(null)
const months = ref([])
const loading = ref(true)
const error = ref('')

const progress = computed(() => {
  const info = commission.value
  if (!info?.next_min_settled) return null
  const done = Number(info.settled_count || 0)
  const target = Number(info.next_min_settled)
  return { done, target, remaining: Math.max(target - done, 0), percent: Math.min(100, Math.round((done / target) * 100)) }
})
const windowText = computed(() => {
  const days = Number(commission.value?.window_days || 0)
  return days > 0 ? `近 ${days} 天` : '累计'
})

function rate(value) {
  const n = Number(value)
  return Number.isFinite(n) ? `${Number(n.toFixed(2))}%` : '—'
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    const [c, r] = await Promise.all([api.get('/me/commission'), api.get('/me/income-report', { params: { months: 6 } })])
    commission.value = c.data
    months.value = r.data.items || []
  } catch (err) {
    error.value = err.message || '收入数据加载失败'
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <section class="surface-card p-4 sm:p-6 lg:p-8" data-testid="booster-income">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <h2 class="text-lg font-semibold text-ink-1">收入与分成</h2>
      <button type="button" class="btn-ghost !px-3 !py-1.5 text-sm" @click="load">刷新</button>
    </div>
    <p v-if="error" class="message-error mt-4">{{ error }}</p>
    <div v-else-if="loading" class="mt-4 skeleton h-24 !rounded-card"></div>
    <template v-else>
      <div class="mt-4 grid gap-3 sm:grid-cols-2">
        <article class="stat-card">
          <p class="text-xs font-medium text-ink-2">当前平台服务费</p>
          <p class="mt-2 text-2xl font-semibold tabular-nums text-ink-1">{{ rate(commission.current_rate) }}</p>
          <p class="mt-1 text-xs text-ink-3">
            <template v-if="commission.enabled && commission.current_name">档位「{{ commission.current_name }}」· {{ windowText }}已结算 {{ commission.settled_count }} 单</template>
            <template v-else-if="commission.enabled">{{ windowText }}已结算 {{ commission.settled_count }} 单，按平台默认费率</template>
            <template v-else>平台统一费率（未启用分成档位）</template>
          </p>
        </article>
        <article v-if="progress" class="stat-card">
          <p class="text-xs font-medium text-ink-2">下一档「{{ commission.next_name }}」· 服务费 {{ rate(commission.next_rate) }}</p>
          <p class="mt-2 text-sm text-ink-1">再结算 <span class="text-2xl font-semibold tabular-nums">{{ progress.remaining }}</span> 单即可升档</p>
          <div class="mt-2 h-2 overflow-hidden rounded-full bg-surface-3" role="progressbar" :aria-valuenow="progress.percent" aria-valuemin="0" aria-valuemax="100">
            <div class="h-full rounded-full bg-success" :style="{ width: `${progress.percent}%` }"></div>
          </div>
          <p class="mt-1 text-xs text-ink-3 tabular-nums">{{ progress.done }} / {{ progress.target }}</p>
        </article>
        <article v-else-if="commission.enabled" class="stat-card">
          <p class="text-xs font-medium text-ink-2">档位</p>
          <p class="mt-2 text-sm text-ink-1">已是你能达到的最低服务费档位</p>
        </article>
      </div>
      <p v-if="commission.enabled" class="mt-2 text-xs text-ink-3">档位只影响按平台统一费率收费的订单；发单人单独设了服务费的订单按订单费率结算。</p>

      <h3 class="mt-6 text-sm font-semibold text-ink-1">收入月报（近 6 个月）</h3>
      <div class="mt-2 overflow-x-auto">
        <table class="w-full min-w-[520px] text-sm">
          <thead>
            <tr class="text-left text-xs text-ink-3">
              <th class="py-2 pr-3 font-medium">月份</th>
              <th class="py-2 pr-3 font-medium">结算单数</th>
              <th class="py-2 pr-3 font-medium">结算收入</th>
              <th class="py-2 pr-3 font-medium">平台服务费</th>
              <th class="py-2 pr-3 font-medium">赔偿与扣划</th>
              <th class="py-2 pr-3 font-medium">净收入</th>
              <th class="py-2 font-medium">提现到账</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in months" :key="row.month" class="border-t border-line-1 tabular-nums">
              <td class="py-2 pr-3 text-ink-1">{{ row.month }}</td>
              <td class="py-2 pr-3">{{ row.settled_orders }}</td>
              <td class="py-2 pr-3">{{ formatPrice(row.income) }}</td>
              <td class="py-2 pr-3 text-ink-2">{{ formatPrice(row.service_fee) }}</td>
              <td class="py-2 pr-3" :class="Number(row.deductions) > 0 ? 'text-danger' : 'text-ink-2'">{{ formatPrice(row.deductions) }}</td>
              <td class="py-2 pr-3 font-semibold text-success">{{ formatPrice(row.net) }}</td>
              <td class="py-2 text-ink-2">{{ formatPrice(row.withdrawn) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>
  </section>
</template>
