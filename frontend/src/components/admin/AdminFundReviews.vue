<script setup>
import { computed, onMounted, ref } from 'vue'
import api from '@/utils/api'
import { useAuthStore } from '@/stores/auth'
import { confirmDialog } from '@/utils/dialog'
import { formatPrice } from '@/utils/display'
import { createFundRequestKey } from '@/utils/fundRequestKey'

const auth = useAuthStore()
const items = ref([])
const status = ref('PENDING')
const reasons = ref({})
const busy = ref(false)
const error = ref('')
const message = ref('')
const config = ref(null)
const batchId = ref(''), batchReason = ref('')
const batchRequestKey = ref(createFundRequestKey())
const isSuper = computed(() => auth.user?.admin_role === 'SUPER_ADMIN')
const actionLabel = { BALANCE: '调整可用余额', DEPOSIT: '调整保证金', WITHDRAWAL: '提现打款', PAYOUT_BATCH: '授权打款批次', RECHARGE: '充值人工改判' }
async function submitBatch() {
  try { await api.post('/admin/governance/approvals', { action: 'PAYOUT_BATCH', target_id: Number(batchId.value), amount: '0', reason: batchReason.value }, { headers: { 'Idempotency-Key': batchRequestKey.value } }); message.value = '打款批次已提交复核，通过后可导出渠道付款文件'; batchId.value = ''; batchReason.value = ''; batchRequestKey.value = createFundRequestKey(); await load() }
  catch (e) { error.value = e.message || '提交批次复核失败' }
}
async function load() {
  error.value = ''
  try { items.value = (await api.get('/admin/governance/approvals', { params: { status: status.value } })).data.items }
  catch (e) { error.value = e.message || '加载复核队列失败' }
}
async function review(item, approve) {
  const reason = (reasons.value[item.id] || '').trim()
  if (reason.length < 3) { error.value = '请填写至少 3 个字的复核说明'; return }
  if (!await confirmDialog({ title: approve ? '确认通过资金复核' : '驳回复核', message: `${actionLabel[item.action]}，对象 #${item.target_id}，金额 ${formatPrice(item.amount)}。${approve ? (item.action === 'PAYOUT_BATCH' ? '通过后可导出渠道付款文件。' : '通过后立即执行资金操作。') : '驳回复核请求。'}`, confirmText: approve ? (item.action === 'PAYOUT_BATCH' ? '通过并授权' : '通过并执行') : '驳回', tone: approve ? 'default' : 'danger' })) return
  busy.value = true; error.value = ''
  try {
    await api.post(`/admin/governance/approvals/${item.id}/review`, { approve, reason })
    message.value = approve ? (item.action === 'PAYOUT_BATCH' ? '批次已通过双人复核，可导出渠道付款文件' : '已由第二位管理员通过复核并执行') : '已驳回复核请求'
    await load()
  } catch (e) { error.value = e.message || '复核失败' }
  finally { busy.value = false }
}
async function saveConfig() {
  try { config.value = (await api.put('/admin/governance/settings', config.value)).data; message.value = '复核与导出规则已保存' }
  catch (e) { error.value = e.message || '保存规则失败' }
}
onMounted(async () => {
  await load()
  if (isSuper.value) {
    try { config.value = (await api.get('/admin/governance/settings')).data }
    catch (e) { error.value = e.message || '规则加载失败' }
  }
})
</script>

<template>
  <section class="surface-card p-5 sm:p-8">
    <div class="flex flex-wrap items-center justify-between gap-3"><div><h2 class="text-2xl font-semibold">资金双人复核</h2><p class="mt-2 text-sm text-ink-2">大额调账与提现由一人提交、另一人复核，通过后执行并记录双人轨迹。</p></div><button class="btn-secondary" @click="load">刷新</button></div>
    <p v-if="error" class="message-error mt-4" role="alert">{{ error }}</p><p v-if="message" class="message-success mt-4" role="status">{{ message }}</p>
    <label class="mt-5 block text-sm">处理状态<select v-model="status" class="input mt-2 max-w-xs" @change="load"><option value="PENDING">待复核</option><option value="APPROVED">已通过</option><option value="REJECTED">已驳回</option></select></label>
    <details class="mt-4"><summary class="cursor-pointer font-semibold">提交大额打款批次复核</summary><form class="mt-3 flex flex-wrap gap-3" @submit.prevent="submitBatch"><input v-model="batchId" type="number" min="1" class="input flex-1" placeholder="打款批次编号" aria-label="打款批次编号" required /><input v-model="batchReason" class="input flex-1" placeholder="提交说明（至少 3 个字）" aria-label="批次复核说明" minlength="3" maxlength="255" required /><button class="btn-primary">提交复核</button></form></details>
    <div class="mt-5 space-y-3">
      <article v-for="item in items" :key="item.id" class="info-tile p-4">
        <div class="flex flex-wrap items-center justify-between gap-2"><h3 class="font-semibold">#{{ item.id }} · {{ actionLabel[item.action] }} · 对象 #{{ item.target_id }}</h3><strong class="tabular-nums">{{ formatPrice(item.amount) }}</strong></div>
        <p class="mt-2 text-sm text-ink-2">提交人 #{{ item.submitted_by }}<template v-if="item.reviewed_by"> · 复核人 #{{ item.reviewed_by }}</template> · {{ item.payload.reason || item.payload.payment_reference }}</p>
        <p v-if="item.review_reason" class="mt-2 text-sm">复核说明：{{ item.review_reason }}</p>
        <div v-if="status === 'PENDING'" class="mt-3 flex flex-wrap gap-2"><input v-model="reasons[item.id]" class="input min-w-0 flex-1" placeholder="复核说明（至少 3 个字）" :aria-label="`复核请求 ${item.id} 的说明`" maxlength="500" /><button class="btn-danger" :disabled="busy || item.submitted_by === auth.user?.id" @click="review(item, false)">驳回</button><button class="btn-primary" :disabled="busy || item.submitted_by === auth.user?.id" @click="review(item, true)">{{ item.action === 'PAYOUT_BATCH' ? '通过并授权' : '通过并执行' }}</button></div>
        <p v-if="status === 'PENDING' && item.submitted_by === auth.user?.id" class="mt-2 text-xs text-ink-3">等待另一位财务或超级管理员复核。</p>
      </article><p v-if="!items.length" class="py-8 text-center text-ink-3">当前没有{{ status === 'PENDING' ? '待复核' : '已处理' }}请求</p>
    </div>
    <details v-if="config" class="mt-6 border-t border-line-1 pt-5"><summary class="cursor-pointer font-semibold">复核与导出规则</summary><form class="mt-4 grid gap-3 sm:grid-cols-3" @submit.prevent="saveConfig"><label>双人复核阈值（元）<input v-model.number="config.review_threshold" type="number" min="0" step="0.01" class="input mt-2" /></label><label>同步导出最多行数<input v-model.number="config.export_threshold" type="number" min="100" max="10000" class="input mt-2" /></label><label>客服未回复提醒（分钟）<input v-model.number="config.reply_timeout_minutes" type="number" min="1" max="1440" class="input mt-2" /></label><button type="submit" class="btn-primary sm:col-span-3">保存规则</button></form></details>
  </section>
</template>
