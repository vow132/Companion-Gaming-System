<script setup>
import { computed, onMounted, ref } from 'vue'
import api from '@/utils/api'
import { formatDateTime, formatMoneyFixed } from '@/utils/display'
const items = ref([]), total = ref(0), page = ref(1), loading = ref(false), error = ref('')
const orderId = ref(''), senderId = ref(''), recipientId = ref('')
const pages = computed(() => Math.max(1, Math.ceil(total.value / 20)))
let request = 0
async function load(nextPage = 1) {
  const params = { page: nextPage, page_size: 20 }
  for (const [field, value] of [['order_id', orderId.value], ['sender_id', senderId.value], ['recipient_id', recipientId.value]]) {
    if (value === '') continue
    if (!/^\d+$/.test(String(value)) || Number(value) < 1) { error.value = '筛选 ID 必须为正整数。'; return }
    params[field] = Number(value)
  }
  const seq = ++request
  loading.value = true; error.value = ''
  try {
    const { data } = await api.get('/admin/orders/tips', { params })
    if (seq !== request) return
    items.value = data.items || []; total.value = data.total || 0; page.value = nextPage
  } catch (failure) { if (seq === request) error.value = failure.message || '打赏记录加载失败。' }
  finally { if (seq === request) loading.value = false }
}
onMounted(() => load())
</script>
<template>
  <section class="surface-card space-y-5 p-6 sm:p-8" :aria-busy="loading">
    <div><h2 class="text-2xl font-semibold text-ink-1">余额打赏追溯</h2><p class="mt-2 text-sm text-ink-2">独立于订单结算与退款的双边流水；当前服务费为 0 元。</p></div>
    <form class="grid gap-3 sm:grid-cols-4" @submit.prevent="load(1)">
      <label class="label">订单 ID<input v-model="orderId" class="input" inputmode="numeric" placeholder="全部订单" /></label>
      <label class="label">发布人 ID<input v-model="senderId" class="input" inputmode="numeric" placeholder="全部发布人" /></label>
      <label class="label">达人 ID<input v-model="recipientId" class="input" inputmode="numeric" placeholder="全部达人" /></label>
      <button class="btn-primary min-h-11 self-end" :disabled="loading">查询打赏</button>
    </form>
    <p v-if="error" class="message-error" role="alert">{{ error }} <button type="button" class="underline" @click="load(page)">重试</button></p>
    <p v-if="!loading && !error && !items.length" class="text-sm text-ink-3">暂无符合筛选条件的打赏。</p>
    <ul class="divide-y divide-line-1"><li v-for="tip in items" :key="tip.id" class="grid gap-3 py-4 sm:grid-cols-[1fr_auto]">
      <div class="min-w-0 space-y-1"><p class="break-words text-sm text-ink-1">{{ tip.sender_name }}（#{{ tip.sender_id }}）打赏 {{ tip.recipient_name }}（#{{ tip.recipient_id }}）</p><p class="text-xs text-ink-3">打赏 #{{ tip.id }} · {{ formatDateTime(tip.created_at) }}</p><RouterLink :to="`/orders/${tip.order_id}`" class="text-sm text-primary underline">订单 #{{ tip.order_id }}</RouterLink><p class="break-words text-xs text-ink-3">扣款流水 #{{ tip.sender_transaction_id }} / 收入流水 #{{ tip.recipient_transaction_id }}</p></div>
      <dl class="space-y-1 text-sm sm:text-right"><div>实付 ¥{{ formatMoneyFixed(tip.paid_amount) }}</div><div>服务费 ¥{{ formatMoneyFixed(tip.service_fee) }}</div><div class="font-semibold text-price">达人到账 ¥{{ formatMoneyFixed(tip.received_amount) }}</div></dl>
    </li></ul>
    <div class="flex items-center justify-between gap-3"><button class="btn-secondary min-h-11" :disabled="loading || page <= 1" @click="load(page - 1)">上一页</button><span class="text-sm text-ink-3">{{ total }} 笔 · {{ page }}/{{ pages }} 页</span><button class="btn-secondary min-h-11" :disabled="loading || page >= pages" @click="load(page + 1)">下一页</button></div>
  </section>
</template>
