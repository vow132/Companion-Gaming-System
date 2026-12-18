<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import api from '@/utils/api'
import { errorText } from '@/api/boss'

const settings = reactive({ unclaimed_enabled: true, unclaimed_minutes: 10, risk_enabled: true, minimum_sample: 10, cancellation_rate: 30, refund_rate: 20, dispute_count: 3 })
const scope = ref({})
const alerts = ref([])
const metrics = ref([])
const total = ref(0)
const metricTotal = ref(0)
const page = ref(1)
const metricPage = ref(1)
const status = ref('OPEN')
const kind = ref('')
const busy = ref(false)
const settingsReady = ref(false)
const notice = ref('')
const error = ref('')
const selected = ref(null)
const history = ref([])
const historyPage = ref(1)
const historyTotal = ref(0)
const related = ref([])
const relatedPage = ref(1)
const relatedTotal = ref(0)
const note = ref('')
const action = ref('PROCESS')
const statuses = { OPEN: '待处理', PROCESSING: '处理中', CLOSED: '人工关闭', RECOVERED: '已恢复' }
const statusBadges = { OPEN: 'badge-disputed', PROCESSING: 'badge-review', CLOSED: 'badge-cancelled', RECOVERED: 'badge-approved' }
const reasons = { CANCELLATION_RATE: '取消率达到阈值', REFUND_RATE: '退款率达到阈值', DISPUTE_COUNT: '售后/争议量达到阈值' }
const actions = { TRIGGERED: '首次触发', REOPENED: '新一轮触发', RECOVERED: '自动恢复', PROCESS: '人工处理', CLOSE: '人工关闭' }
const pages = computed(() => Math.max(1, Math.ceil(total.value / 20)))
const metricPages = computed(() => Math.max(1, Math.ceil(metricTotal.value / 20)))
const time = value => value ? new Date(value).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', hour12: false }) : '—'
async function load() {
  if (!settingsReady.value) {
    const { data } = await api.get('/admin/operational-alerts/settings')
    for (const key of Object.keys(settings)) settings[key] = data[key]
    settingsReady.value = true
  }
  const [events, users] = await Promise.all([
    api.get('/admin/operational-alerts', { params: { page: page.value, status: status.value || undefined, kind: kind.value || undefined } }),
    api.get('/admin/operational-alerts/metrics', { params: { page: metricPage.value } }),
  ])
  alerts.value = events.data.items
  total.value = events.data.total
  metrics.value = users.data.items
  metricTotal.value = users.data.total
  scope.value = users.data.metric_scope
}
async function run(work, success = '') {
  if (busy.value) return
  busy.value = true
  error.value = ''
  notice.value = ''
  try { await work(); if (success) notice.value = success }
  catch (e) { error.value = errorText(e, '运营预警读取失败') }
  finally { busy.value = false }
}
async function saveSettings() {
  if (!settingsReady.value) throw new Error('请先重新读取当前阈值后再保存')
  await api.put('/admin/operational-alerts/settings', Object.fromEntries(Object.entries(settings).map(([key, value]) => [key, typeof value === 'boolean' ? value : Number(value)])))
  await load()
}
async function scan() {
  const { data } = await api.post('/admin/operational-alerts/scan')
  await load()
  notice.value = `扫描完成：新增 ${data.created}，再次触发 ${data.reopened}，恢复 ${data.recovered}`
}
async function showHistory(row) {
  selected.value = row
  history.value = []
  note.value = ''
  historyPage.value = relatedPage.value = 1
  await loadHistory()
}
async function loadHistory() {
  const row = selected.value
  const [{ data }, { data: orders }] = await Promise.all([
    api.get(`/admin/operational-alerts/${row.id}/actions`, { params: { page: historyPage.value } }),
    api.get(`/admin/operational-alerts/${row.id}/orders`, { params: { page: relatedPage.value } }),
  ])
  history.value = data.items
  historyTotal.value = data.total
  related.value = orders.items
  relatedTotal.value = orders.total
}
async function handle() {
  await api.post(`/admin/operational-alerts/${selected.value.id}/handle`, { action: action.value, note: note.value.trim() })
  selected.value = null
  await load()
}
onMounted(() => run(load))
</script>

<template>
  <section class="space-y-5" aria-label="运营预警">
    <div class="surface-card p-4 sm:p-6">
      <div class="flex flex-wrap items-center justify-between gap-3"><h2 class="text-xl font-semibold text-ink-1">运营预警</h2><button type="button" class="btn-primary min-h-[44px]" :disabled="busy" @click="run(scan)">立即扫描</button></div>
      <p class="mt-2 text-sm text-ink-2">站内提醒供人工判断，不自动处罚。系统定时扫描，设置修改后可立即扫描。</p>
      <form class="mt-5 grid gap-4 sm:grid-cols-2 lg:grid-cols-3" @submit.prevent="run(saveSettings, '运营阈值已保存')">
        <fieldset class="contents" :disabled="busy || !settingsReady">
        <label class="flex items-center gap-2 text-sm"><input v-model="settings.unclaimed_enabled" type="checkbox" />启用超时接单提醒</label>
        <label class="flex items-center gap-2 text-sm"><input v-model="settings.risk_enabled" type="checkbox" />启用异常指标预警</label>
        <label class="text-sm">超时阈值（分钟）<input v-model="settings.unclaimed_minutes" type="number" min="1" max="1440" required class="input mt-1" /></label>
        <label class="text-sm">比例预警最小样本<input v-model="settings.minimum_sample" type="number" min="1" max="10000" required class="input mt-1" /></label>
        <label class="text-sm">取消率阈值（%）<input v-model="settings.cancellation_rate" type="number" min="0.01" max="100" step="0.01" required class="input mt-1" /></label>
        <label class="text-sm">退款率阈值（%）<input v-model="settings.refund_rate" type="number" min="0.01" max="100" step="0.01" required class="input mt-1" /></label>
        <label class="text-sm">售后/争议订单数阈值<input v-model="settings.dispute_count" type="number" min="1" max="10000" required class="input mt-1" /></label>
        <div class="flex items-end"><button class="btn-primary min-h-[44px]">保存阈值</button></div>
        </fieldset>
      </form>
      <details class="mt-4 text-sm text-ink-2"><summary class="cursor-pointer font-medium">统计口径（近30天）</summary><p v-for="(text, key) in scope" :key="key" class="mt-2">{{ text }}</p></details>
      <p v-if="notice" class="mt-3 text-sm text-success" role="status">{{ notice }}</p><p v-if="error" class="mt-3 text-sm text-danger" role="alert">{{ error }} <button type="button" class="underline" @click="run(load)">重试</button></p>
    </div>
    <div class="surface-card p-4 sm:p-6">
      <div class="flex flex-wrap items-center gap-3"><h3 class="mr-auto font-semibold">事件与处理记录</h3>
        <select v-model="kind" :disabled="busy" class="input !w-auto" aria-label="预警类型" @change="page = 1; run(load)"><option value="">全部类型</option><option value="UNCLAIMED">超时接单</option><option value="USER_RISK">异常指标</option></select>
        <select v-model="status" :disabled="busy" class="input !w-auto" aria-label="事件状态" @change="page = 1; run(load)"><option value="">全部状态</option><option v-for="(label, value) in statuses" :key="value" :value="value">{{ label }}</option></select>
      </div>
      <p v-if="!alerts.length" class="py-6 text-sm text-ink-3">当前筛选没有预警事件。</p>
      <article v-for="row in alerts" :key="row.id" class="mt-4 rounded-tile border border-line-1 p-4">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <h4 class="font-semibold">{{ row.title }}</h4>
          <div class="flex flex-wrap items-center gap-2">
            <span :class="statusBadges[row.status] || 'badge-cancelled'">{{ statuses[row.status] }} · 第{{ row.episode }}轮</span>
            <span v-if="row.is_active" class="badge-pending">指标仍触发</span>
          </div>
        </div>
        <p v-if="row.kind === 'UNCLAIMED'" class="mt-2 text-sm text-ink-2">等待 {{ row.snapshot.waiting_minutes }} 分钟（阈值 {{ row.snapshot.threshold_minutes }}），{{ row.snapshot.claimed_count === 0 ? '无人接单' : '已有接单' }}，剩余 {{ row.snapshot.remaining_slots }}/{{ row.snapshot.max_claims }} 个名额。 <router-link :to="`/orders/${row.order_id}`" class="text-primary underline">查看订单 #{{ row.order_id }}</router-link></p>
        <div v-else class="mt-2 text-sm text-ink-2"><p>{{ row.subject_role === 'BOOSTER' ? '承接人' : '发布人' }} #{{ row.subject_id }} · {{ row.snapshot.reasons.map(code => reasons[code]).join('；') }}</p><p>取消 {{ row.snapshot.cancelled_count }}/{{ row.snapshot.sample_count }}（{{ row.snapshot.cancellation_rate }}%）；退款 {{ row.snapshot.refunded_count }}/{{ row.snapshot.sample_count }}（{{ row.snapshot.refund_rate }}%）；售后/争议 {{ row.snapshot.dispute_count }} 单</p><p v-if="row.snapshot.low_sample" class="mt-1 text-warning">低样本，仅绝对争议数量触发，比例供参考。</p><div class="mt-2 flex flex-wrap gap-2"><router-link v-for="id in [...new Set([...row.snapshot.cancelled_order_ids, ...row.snapshot.refunded_order_ids, ...row.snapshot.dispute_order_ids])].slice(0, 20)" :key="id" :to="`/orders/${id}`" class="text-primary underline">订单 #{{ id }}</router-link></div></div>
        <div class="mt-3 flex flex-wrap items-center justify-between gap-2"><p class="text-xs text-ink-3">最近触发 {{ time(row.last_triggered_at) }}</p><button type="button" class="btn-secondary min-h-[44px]" :disabled="busy" @click="run(() => showHistory(row))">{{ ['OPEN', 'PROCESSING'].includes(row.status) ? '处理 / 查看记录' : '查看记录' }}</button></div>
      </article>
      <div class="mt-4 flex items-center justify-end gap-3 text-sm"><button type="button" :disabled="busy || page <= 1" @click="page--; run(load)">上一页</button><span>{{ page }}/{{ pages }}</span><button type="button" :disabled="busy || page >= pages" @click="page++; run(load)">下一页</button></div>
    </div>
    <div class="surface-card p-4 sm:p-6"><h3 class="font-semibold">用户指标与低样本提示</h3><p v-if="!metrics.length" class="mt-4 text-sm text-ink-3">近30天暂无订单样本。</p><div v-for="row in metrics" :key="`${row.subject_role}:${row.subject_id}`" class="mt-3 border-b border-line-1 pb-3 text-sm"><p class="font-medium">{{ row.username }} · {{ row.subject_role === 'BOOSTER' ? '承接人' : '发布人' }} #{{ row.subject_id }} <span v-if="row.low_sample" class="text-warning">低样本</span></p><p class="mt-1 text-ink-2">取消 {{ row.cancelled_count }}/{{ row.sample_count }}（{{ row.cancellation_rate }}%） · 退款 {{ row.refunded_count }}/{{ row.sample_count }}（{{ row.refund_rate }}%） · 售后/争议 {{ row.dispute_count }} 单</p></div><div class="mt-4 flex items-center justify-end gap-3 text-sm"><button type="button" :disabled="busy || metricPage <= 1" @click="metricPage--; run(load)">上一页</button><span>{{ metricPage }}/{{ metricPages }}</span><button type="button" :disabled="busy || metricPage >= metricPages" @click="metricPage++; run(load)">下一页</button></div></div>
    <div v-if="selected" class="fixed inset-0 z-50 flex items-center justify-center overflow-y-auto bg-black/40 p-4" @click.self="selected = null">
      <section class="surface-card max-h-[90vh] w-full max-w-xl overflow-y-auto p-5" role="dialog" aria-modal="true" aria-labelledby="operational-history-title">
        <div class="flex items-center justify-between gap-3"><h3 id="operational-history-title" class="font-semibold">{{ selected.title }}</h3><button type="button" class="min-h-[44px] px-2" @click="selected = null">关闭</button></div>
        <p v-for="entry in history" :key="entry.id" class="mt-3 rounded-tile border border-line-1 p-3 text-sm">{{ actions[entry.action] }} · 第{{ entry.episode }}轮 · {{ entry.actor_name || '系统' }} · {{ time(entry.created_at) }}<span v-if="entry.note" class="mt-1 block text-ink-2">{{ entry.note }}</span></p>
        <div v-if="historyTotal > 20" class="mt-3 flex justify-end gap-3 text-sm"><button type="button" :disabled="busy || historyPage <= 1" @click="historyPage--; run(loadHistory)">上一页记录</button><span>{{ historyPage }}/{{ Math.ceil(historyTotal / 20) }}</span><button type="button" :disabled="busy || historyPage * 20 >= historyTotal" @click="historyPage++; run(loadHistory)">下一页记录</button></div>
        <h4 class="mt-4 text-sm font-medium">相关订单（{{ relatedTotal }}）</h4><div class="mt-2 flex flex-wrap gap-3 text-sm"><router-link v-for="order in related" :key="order.id" :to="`/orders/${order.id}`" class="text-primary underline">#{{ order.id }} {{ [order.cancelled ? '取消' : '', order.refunded ? '退款' : '', order.disputed ? '售后/争议' : ''].filter(Boolean).join('、') }}</router-link></div>
        <div v-if="relatedTotal > 20" class="mt-3 flex justify-end gap-3 text-sm"><button type="button" :disabled="busy || relatedPage <= 1" @click="relatedPage--; run(loadHistory)">上一页订单</button><span>{{ relatedPage }}/{{ Math.ceil(relatedTotal / 20) }}</span><button type="button" :disabled="busy || relatedPage * 20 >= relatedTotal" @click="relatedPage++; run(loadHistory)">下一页订单</button></div>
        <form v-if="['OPEN', 'PROCESSING'].includes(selected.status)" class="mt-4 space-y-3" @submit.prevent="run(handle, '处理记录已保存')"><label class="block text-sm">操作<select v-model="action" class="input mt-1"><option value="PROCESS">记录处理中</option><option value="CLOSE">人工关闭本轮</option></select></label><label class="block text-sm">处理记录<textarea v-model="note" required maxlength="500" class="input mt-1 min-h-[96px]" /></label><p class="text-xs text-ink-3">人工关闭本轮后，持续触发不会重复打开；恢复后再次触发会开启新一轮。</p><button class="btn-primary min-h-[44px]" :disabled="busy || !note.trim()">保存处理记录</button></form>
      </section>
    </div>
    <div v-if="error || notice" class="fixed bottom-20 right-4 z-40 max-w-sm rounded-2xl border border-line-2 bg-elevated px-4 py-3 shadow-pop md:bottom-6" :role="error ? 'alert' : 'status'">
      <div class="flex items-start gap-3 text-sm">
        <p class="flex-1" :class="error ? 'text-danger' : 'text-success'">{{ error || notice }}</p>
        <button type="button" class="shrink-0 text-xs text-ink-2 underline" @click="error = ''; notice = ''">关闭</button>
      </div>
    </div>
  </section>
</template>
