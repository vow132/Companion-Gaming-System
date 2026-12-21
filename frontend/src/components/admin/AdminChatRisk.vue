<script setup>
import { inject, onBeforeUnmount, onMounted, reactive, ref, unref } from 'vue'
import api from '@/utils/api'
import { formatDateTime } from '@/utils/display'

const settings = reactive({ enabled: true, reminder_enabled: true, contactText: '', steeringText: '' })
const currentRole = inject('admin-current-role', 'OPERATOR')
const canEditRules = () => unref(currentRole) !== 'SUPPORT'
const items = ref([])
const status = ref('PENDING')
const page = ref(1)
const pages = ref(0)
const total = ref(0)
const loading = ref(false)
const saving = ref(false)
const settingsLoading = ref(true)
const settingsReady = ref(false)
const settingsError = ref('')
const reviewingId = ref(null)
const reasons = reactive({})
const rowErrors = reactive({})
const histories = reactive({})
const error = ref('')
const feedback = ref('')
const labels = { PENDING: '待审核', ALLOWED: '已放行', CONFIRMED: '已确认风险' }
const statusBadges = { PENDING: 'badge-pending', ALLOWED: 'badge-approved', CONFIRMED: 'badge-rejected' }
let active = true
let sequence = 0
onBeforeUnmount(() => { active = false; sequence += 1 })

async function loadEvents(nextPage = page.value) {
  const request = ++sequence
  loading.value = true
  error.value = ''
  try {
    const { data } = await api.get('/admin/moderation/chat-risk/events', { params: { status: status.value || undefined, page: nextPage, page_size: 20 } })
    if (!active || request !== sequence) return
    items.value = data.items; page.value = data.page; pages.value = data.pages; total.value = data.total
  } catch (e) { if (active && request === sequence) error.value = e.message || '风险记录读取失败' }
  finally { if (active && request === sequence) loading.value = false }
}
async function loadSettings() {
  settingsLoading.value = true
  settingsReady.value = false
  settingsError.value = ''
  try {
    const { data } = await api.get('/admin/moderation/chat-risk/settings')
    if (!active) return
    Object.assign(settings, data, { contactText: data.contact_terms.join('\n'), steeringText: data.steering_terms.join('\n') })
    settingsReady.value = true
  } catch (e) { if (active) settingsError.value = error.value = e.message || '规则读取失败' }
  finally { if (active) settingsLoading.value = false }
}
function terms(value) { return value.split('\n').map(term => term.trim()).filter(Boolean) }
async function saveSettings() {
  if (saving.value) return
  if (!settingsReady.value || settingsLoading.value) { error.value = settingsError.value || '请先读取当前规则后再保存'; return }
  saving.value = true; error.value = ''; feedback.value = ''
  try {
    await api.put('/admin/moderation/chat-risk/settings', { enabled: settings.enabled, reminder_enabled: settings.reminder_enabled,
      contact_terms: terms(settings.contactText), steering_terms: terms(settings.steeringText) })
    if (active) feedback.value = '规则已保存'
  } catch (e) { if (active) error.value = e.message || '保存失败' }
  finally { saving.value = false }
}
async function review(item, decision) {
  const reason = reasons[item.id]?.trim()
  delete rowErrors[item.id]
  if (!reason) { error.value = rowErrors[item.id] = '请填写处理原因'; return }
  if (reviewingId.value) return
  reviewingId.value = item.id; error.value = ''; feedback.value = ''
  try {
    await api.patch(`/admin/moderation/chat-risk/events/${item.id}`, { status: decision, reason, expected_revision: item.revision })
    if (!active) return
    feedback.value = '审核结果已记录，未自动处罚用户'
    delete histories[item.id]
    await loadEvents()
  } catch (e) {
    if (active) {
      const failureMessage = e.message || '处理失败'
      if (e.status === 409) await loadEvents()
      if (active) {
        error.value = error.value ? `${failureMessage}；${error.value}` : failureMessage
        rowErrors[item.id] = failureMessage
      }
    }
  }
  finally { reviewingId.value = null }
}
async function showHistory(item) {
  try {
    const { data } = await api.get(`/admin/moderation/chat-risk/events/${item.id}/decisions`)
    if (active) histories[item.id] = data.items
  } catch (e) { if (active) error.value = e.message || '处理历史读取失败' }
}
onMounted(() => { loadEvents(1); if (canEditRules()) loadSettings() })
</script>

<template>
  <section class="space-y-5">
    <div>
      <h2 class="text-2xl font-semibold">聊天文本风控</h2>
      <p class="mt-2 text-sm text-ink-2">联系方式和引流语境同时命中时提醒并进入审核。单独的游戏 ID、正常履约联系方式不会因此被拦截。</p>
    </div>
    <details v-if="canEditRules()" class="surface-card p-4 sm:p-6">
      <summary class="cursor-pointer font-semibold">风险规则与提醒设置</summary>
      <p v-if="settingsLoading" class="mt-4 text-sm text-ink-2" role="status">正在读取当前规则…</p>
      <p v-else-if="!settingsReady" class="mt-4 text-sm text-danger" role="alert">{{ settingsError }} <button type="button" class="underline" @click="loadSettings">重试读取规则</button></p>
      <form class="mt-4 space-y-4" @submit.prevent="saveSettings">
        <fieldset class="space-y-4" :disabled="!settingsReady || settingsLoading || saving">
        <div class="flex flex-wrap gap-5">
          <label class="flex items-center gap-2"><input v-model="settings.enabled" type="checkbox" />启用文本检测</label>
          <label class="flex items-center gap-2"><input v-model="settings.reminder_enabled" type="checkbox" />向会话参与者显示风险提醒</label>
        </div>
        <div class="grid gap-4 md:grid-cols-2">
          <label class="block text-sm">联系方式词（每行一条，最多40条）<textarea v-model="settings.contactText" class="input mt-2 min-h-36" maxlength="1640" /></label>
          <label class="block text-sm">引流语境词（每行一条，最多40条）<textarea v-model="settings.steeringText" class="input mt-2 min-h-36" maxlength="1640" /></label>
        </div>
        <button class="btn-primary" type="submit">{{ saving ? '保存中…' : '保存规则' }}</button>
        </fieldset>
      </form>
    </details>
    <div class="flex flex-wrap items-center justify-between gap-3">
      <label class="flex items-center gap-2 whitespace-nowrap text-sm">处理状态<select v-model="status" class="input !w-auto min-w-32" @change="loadEvents(1)"><option value="">全部</option><option v-for="(label, key) in labels" :key="key" :value="key">{{ label }}</option></select></label>
      <button class="btn-ghost" type="button" :disabled="loading" @click="loadEvents()">刷新（{{ total }} 条）</button>
    </div>
    <p v-if="loading" role="status" class="text-sm text-ink-2">正在读取风险记录…</p>
    <p v-else-if="!items.length" class="surface-card p-6 text-sm text-ink-2">当前没有风险记录</p>
    <article v-for="item in items" :key="item.id" class="surface-card space-y-3 p-4 sm:p-6">
      <div class="flex flex-wrap items-center justify-between gap-2 text-sm">
        <div class="flex flex-wrap items-center gap-2">
          <strong>#{{ item.id }}</strong>
          <span :class="statusBadges[item.status] || 'badge-cancelled'">{{ labels[item.status] }}</span>
        </div>
        <span class="text-ink-2">{{ formatDateTime(item.created_at) }}</span>
      </div>
      <div class="flex flex-wrap gap-3 text-xs text-ink-2"><span>发送人 #{{ item.sender_id || '已删除' }}</span><router-link v-if="item.order_id" :to="{ name: 'order-detail', params: { id: item.order_id } }" class="underline">订单 #{{ item.order_id }}</router-link><span>会话 #{{ item.conversation_id || '已删除' }} · 消息 #{{ item.message_id || '已删除' }}</span></div>
      <p class="whitespace-pre-wrap break-words rounded-lg bg-current/5 p-3 text-sm">{{ item.content_snapshot }}</p>
      <p class="break-words text-xs text-warning">{{ item.matched_rules.join('；') }}</p>
      <label :for="`risk-reason-${item.id}`" class="block text-sm">处理原因</label><input :id="`risk-reason-${item.id}`" v-model="reasons[item.id]" class="input min-h-[44px]" maxlength="500" placeholder="例如：正常履约信息，已核实" />
      <p v-if="rowErrors[item.id]" class="text-xs text-danger" role="alert">{{ rowErrors[item.id] }}</p>
      <div class="flex flex-wrap gap-2"><button type="button" class="btn-primary" :disabled="Boolean(reviewingId)" @click="review(item, 'ALLOWED')">放行误报</button><button type="button" class="btn-secondary" :disabled="Boolean(reviewingId)" @click="review(item, 'CONFIRMED')">确认风险</button><button type="button" class="btn-ghost" @click="showHistory(item)">处理历史</button></div>
      <div v-if="histories[item.id]" class="space-y-2 border-t border-current/10 pt-3 text-xs"><p v-if="!histories[item.id].length">尚无处理记录</p><p v-for="decision in histories[item.id]" :key="decision.id">{{ formatDateTime(decision.created_at) }} · 操作人 #{{ decision.reviewer_id || '已删除' }} · {{ labels[decision.status] }}：{{ decision.reason }}</p></div>
    </article>
    <div class="flex items-center justify-end gap-3"><button class="btn-ghost" type="button" :disabled="loading || page <= 1" @click="loadEvents(page - 1)">上一页</button><span class="text-sm">{{ page }} / {{ Math.max(1, pages) }}</span><button class="btn-ghost" type="button" :disabled="loading || page >= pages" @click="loadEvents(page + 1)">下一页</button></div>
    <div v-if="error || feedback" class="fixed bottom-20 right-4 z-40 max-w-sm rounded-2xl border border-line-2 bg-elevated px-4 py-3 shadow-pop md:bottom-6" :role="error ? 'alert' : 'status'">
      <div class="flex items-start gap-3 text-sm">
        <p class="flex-1" :class="error ? 'text-danger' : 'text-success'">{{ error || feedback }}</p>
        <button type="button" class="shrink-0 text-xs text-ink-2 underline" @click="error = ''; feedback = ''">关闭</button>
      </div>
    </div>
  </section>
</template>
