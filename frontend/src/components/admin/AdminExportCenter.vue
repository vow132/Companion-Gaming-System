<script setup>
import { computed, onMounted, ref } from 'vue'
import api from '@/utils/api'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const kind = ref(['SUPER_ADMIN', 'FINANCE'].includes(auth.user?.admin_role) ? 'TRANSACTIONS' : 'ORDERS')
const choices = computed(() => [{ key: 'ORDERS', label: '订单', roles: ['SUPER_ADMIN', 'OPERATOR'] }, { key: 'USERS', label: '用户', roles: ['SUPER_ADMIN', 'OPERATOR'] }, { key: 'TRANSACTIONS', label: '资金流水', roles: ['SUPER_ADMIN', 'FINANCE'] }, { key: 'BOOSTER_INCOME', label: '打手月度收入', roles: ['SUPER_ADMIN', 'FINANCE'] }].filter(item => item.roles.includes(auth.user?.admin_role)))
const start = ref(''), end = ref(''), month = ref(new Date(Date.now() + 8 * 3600000).toISOString().slice(0, 7))
const items = ref([]), busy = ref(false), error = ref(''), message = ref('')
const labels = { PENDING: '等待生成', RUNNING: '生成中', SUCCESS: '可下载', FAILED: '生成失败' }
async function load() {
  try { items.value = (await api.get('/admin/governance/exports')).data.items }
  catch (e) { error.value = e.message || '加载导出任务失败' }
}
function downloadBlob(blob, filename) {
  const href = URL.createObjectURL(blob), link = document.createElement('a')
  link.href = href; link.download = filename; link.click(); setTimeout(() => URL.revokeObjectURL(href), 1000)
}
async function create() {
  busy.value = true; error.value = ''; message.value = ''
  try {
    const filters = kind.value === 'BOOSTER_INCOME' ? { month: month.value } : { ...(start.value ? { start: start.value } : {}), ...(end.value ? { end: end.value } : {}) }
    const response = await api.post('/admin/governance/exports', { kind: kind.value, filters }, { responseType: 'blob' })
    if (response.status === 202) { message.value = JSON.parse(await response.data.text()).message; await load() }
    else { downloadBlob(response.data, `${kind.value.toLowerCase()}.csv`); message.value = 'CSV 已下载' }
  } catch (e) { error.value = e.message || '创建导出任务失败' }
  finally { busy.value = false }
}
async function download(item) {
  try { const response = await api.get(item.download_path, { responseType: 'blob' }); downloadBlob(response.data, item.filename) }
  catch (e) { error.value = e.message || '下载失败，文件仅在完成后的 24 小时内可用' }
}
onMounted(load)
</script>

<template>
  <section class="surface-card p-5 sm:p-8"><div class="flex items-center justify-between gap-3"><div><h2 class="text-2xl font-semibold">导出中心</h2><p class="mt-2 text-sm text-ink-2">少量数据直接下载；大量数据后台生成，完成后收到站内通知。下载仅本人可用，24 小时后过期。</p></div><button class="btn-secondary" @click="load">刷新</button></div>
    <p v-if="error" class="message-error mt-4" role="alert">{{ error }}</p><p v-if="message" class="message-success mt-4" role="status">{{ message }}</p>
    <form class="mt-5 flex flex-wrap items-end gap-3" @submit.prevent="create"><label>数据类型<select v-model="kind" class="input mt-2"><option v-for="choice in choices" :key="choice.key" :value="choice.key">{{ choice.label }}</option></select></label><label v-if="kind === 'BOOSTER_INCOME'">月份<input v-model="month" type="month" class="input mt-2" required /></label><template v-else><label>开始日期<input v-model="start" type="date" class="input mt-2" /></label><label>结束日期<input v-model="end" type="date" class="input mt-2" /></label></template><button class="btn-primary" :disabled="busy">{{ busy ? '正在准备' : '导出 CSV' }}</button></form>
    <div class="mt-6 space-y-3"><article v-for="item in items" :key="item.id" class="info-tile flex flex-wrap items-center justify-between gap-3 p-4"><div><p class="font-semibold">{{ item.filename }}</p><p class="mt-1 text-sm text-ink-2">{{ labels[item.status] }} · {{ item.row_count }} 行</p><p v-if="item.error" class="mt-1 text-sm text-danger">{{ item.error }}</p></div><button v-if="item.download_path" class="btn-primary" @click="download(item)">下载</button></article><p v-if="!items.length" class="py-8 text-center text-ink-3">暂无后台导出任务</p></div>
  </section>
</template>
