<script setup>
import { computed, onMounted, ref } from 'vue'
import api from '@/utils/api'
import { errorText, formatMoney } from '@/api/boss'

const period = ref('7d')
const data = ref(null)
const loading = ref(false)
const error = ref('')
let sequence = 0
const metrics = computed(() => data.value ? [
  ['接单数', `${data.value.accepted_count} 单`],
  ['完单率', `${data.value.completion_rate}%`],
  ['取消率', `${data.value.cancellation_rate}%`],
  ['售后率', `${data.value.after_sale_rate}%`],
  ['客单价', `¥${formatMoney(data.value.average_order_price)}`],
  ['净到手', `¥${formatMoney(data.value.net_income)}`],
  ['打赏收入', `¥${formatMoney(data.value.tip_income)}`],
  ['平台服务费', `¥${formatMoney(data.value.service_fee)}`],
] : [])
async function load(value = period.value) {
  period.value = value
  const current = ++sequence
  loading.value = true
  error.value = ''
  try {
    const response = await api.get('/work-availability/analytics', { params: { period: value } })
    if (current === sequence) data.value = response.data
  } catch (e) { if (current === sequence) error.value = errorText(e, '接单数据加载失败') }
  finally { if (current === sequence) loading.value = false }
}
onMounted(() => load())
</script>

<template>
  <section class="mt-3 rounded-[22px] border bx-hairline p-5" style="background: var(--bx-surface)" aria-label="我的接单与收益">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <h2 class="font-semibold">我的接单与收益</h2>
      <div class="flex flex-wrap gap-2" aria-label="统计时间">
        <button v-for="[key, label] in [['7d', '近7天'], ['30d', '近30天'], ['month', '本月']]" :key="key"
          type="button" class="bx-chip min-h-[44px]" :class="{ 'bx-chip-active': period === key }"
          :aria-pressed="period === key" @click="load(key)">{{ label }}</button>
      </div>
    </div>
    <p v-if="loading" class="mt-3 text-sm bx-muted" role="status">正在读取数据…</p>
    <p v-if="error" class="mt-3 text-sm text-danger" role="alert">{{ error }} <button type="button" class="underline" @click="load()">重试</button></p>
    <template v-if="data && !loading">
      <dl class="mt-4 grid grid-cols-2 gap-x-6 gap-y-4 sm:grid-cols-4">
        <div v-for="[label, value] in metrics" :key="label"><dt class="text-xs bx-muted">{{ label }}</dt><dd class="mt-1 text-xl font-semibold bx-num">{{ value }}</dd></div>
      </dl>
      <p class="mt-4 text-xs bx-muted">{{ data.start_date }} 至 {{ data.end_date }}（UTC+8）。接单与完单率按本期接单统计；收入按本期实际到账，净到手已计入打赏并扣除售后与赔偿。</p>
      <details class="mt-3 rounded-xl border bx-hairline p-3">
        <summary class="cursor-pointer text-sm font-medium">收入与服务费明细</summary>
        <dl class="mt-3 space-y-2 text-sm">
          <div class="flex justify-between"><dt>订单到账</dt><dd>¥{{ formatMoney(data.order_income) }}</dd></div>
          <div class="flex justify-between"><dt>售后与赔偿扣款</dt><dd>¥{{ formatMoney(data.deductions) }}</dd></div>
          <div v-for="row in data.service_fee_details" :key="row.source" class="flex justify-between"><dt>{{ row.source === 'SERVICE_FEE' ? '订单服务费' : '服务费' }}（{{ row.count }} 笔）</dt><dd>¥{{ formatMoney(row.amount) }}</dd></div>
        </dl>
      </details>
    </template>
  </section>
</template>
