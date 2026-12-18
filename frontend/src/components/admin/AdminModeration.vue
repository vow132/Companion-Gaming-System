<script setup>
import { onMounted, onUnmounted, ref, watch } from 'vue'
import api from '@/utils/api'
import { errorText } from '@/api/boss'
import { formatDateTime } from '@/utils/display'
const tab = ref('services')
const q = ref('')
const items = ref([])
const page = ref(1)
const pages = ref(1)
const busy = ref(false)
const error = ref('')
const message = ref('')
const actionBusy = ref(new Set())
const voiceErrors = ref(new Set())
const voiceStatus = ref('PENDING')
const reasons = ref({})
const confirmations = ref({})
const rowErrors = ref({})
const weekdays = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']
const voiceStatusLabels = { PENDING: '待审核', APPROVED: '已通过', REJECTED: '未通过', SUPERSEDED: '已替换', DELETED: '已移除' }
const voiceStatusClasses = { PENDING: 'badge-pending', APPROVED: 'badge-approved', REJECTED: 'badge-rejected', SUPERSEDED: 'badge-cancelled', DELETED: 'badge-cancelled' }

function statusMeta(entry) {
  if (tab.value === 'services') {
    const active = entry.is_available && !entry.moderation_hidden
    return active ? { label: '已上架', badge: 'badge-approved' } : { label: '已下架', badge: 'badge-rejected' }
  }
  if (tab.value === 'reviews') {
    return entry.is_hidden ? { label: '已隐藏', badge: 'badge-rejected' } : { label: '公开中', badge: 'badge-approved' }
  }
  if (tab.value === 'boosters') {
    return entry.profile_hidden ? { label: '已隐藏', badge: 'badge-rejected' } : { label: '公开中', badge: 'badge-approved' }
  }
  return { label: voiceStatusLabels[entry.status] || entry.status, badge: voiceStatusClasses[entry.status] || 'badge-cancelled' }
}
let sequence = 0
let disposed = false
async function load(next = 1) {
  if (disposed) return
  const request = ++sequence
  const kind = tab.value
  busy.value = true
  error.value = ''
  message.value = ''
  items.value = []
  voiceErrors.value.clear()
  try {
    const { data } = await api.get(`/admin/moderation/${kind}`, { params: { page: next, page_size: 20, q: q.value.trim() || undefined, ...(kind === 'voices' ? { status: voiceStatus.value } : {}) } })
    if (disposed || request !== sequence) return
    items.value = data.items || []
    confirmations.value = {}
    rowErrors.value = {}
    page.value = next
    pages.value = data.pages || Math.max(1, Math.ceil((data.total || 0) / 20))
  } catch (e) { if (!disposed && request === sequence) error.value = errorText(e) }
  finally { if (!disposed && request === sequence) busy.value = false }
}
function rowBusy(entry) { return actionBusy.value.has(`${tab.value}:${entry.id}`) }
function setRowError(entry, msg) {
  error.value = msg
  rowErrors.value = { ...rowErrors.value, [entry.id]: msg }
}
function reasonFor(entry) {
  const reason = reasons.value[entry.id]?.trim()
  if (!reason) { setRowError(entry, '请先填写本条内容的调整或审核原因'); return null }
  if (reason.length > 500) { setRowError(entry, '调整原因不能超过500字'); return null }
  return reason
}
async function mutate(entry, action) {
  const kind = tab.value
  const key = `${kind}:${entry.id}`
  if (disposed || busy.value || actionBusy.value.has(key)) return
  const context = { sequence, page: page.value, query: q.value.trim() }
  const current = () => !disposed && tab.value === kind && sequence === context.sequence && page.value === context.page && q.value.trim() === context.query
  actionBusy.value.add(key)
  error.value = ''
  delete rowErrors.value[entry.id]
  try {
    const response = await action(kind)
    if (current()) { await load(context.page); if (!disposed && tab.value === kind) message.value = response?.data?.message || '' }
  } catch (e) { if (current()) setRowError(entry, errorText(e)) }
  finally { if (!disposed) actionBusy.value.delete(key) }
}
async function toggle(entry) {
  if (busy.value || rowBusy(entry)) return
  const key = tab.value === 'services' ? 'is_available' : tab.value === 'reviews' ? 'is_hidden' : 'profile_hidden'
  const value = key === 'is_available' ? !(entry.is_available && !entry.moderation_hidden) : !entry[key]
  const reason = reasonFor(entry)
  if (!reason) return
  await mutate(entry, kind => api.patch(`/admin/moderation/${kind}/${entry.id}`, { [key]: value, reason }))
}
async function removeVoice(entry) {
  if (tab.value !== 'boosters' || !entry.voice_url || busy.value || rowBusy(entry)) return
  if (!confirmations.value[entry.id]) { setRowError(entry, '请先勾选确认移除语音或清空资料'); return }
  const reason = reasonFor(entry)
  if (!reason) return
  const expectedVoice = entry.voice_url
  await mutate(entry, () => api.delete(`/admin/moderation/boosters/${entry.id}/voice`, { data: { reason, expected_voice_url: expectedVoice } }))
}
async function reviewVoice(entry, approve) {
  if (tab.value !== 'voices' || entry.status !== 'PENDING' || busy.value || rowBusy(entry)) return
  const reason = reasonFor(entry)
  if (!reason) return
  await mutate(entry, () => api.post(`/admin/moderation/voices/${entry.id}/review`, { version: entry.version, approve, reason }))
}
async function clearDetails(entry, field) {
  const labels = { heroes: '擅长英雄', rank_tags: '段位标签', regular_hours: '常驻时段' }
  if (tab.value !== 'boosters' || !labels[field] || !entry[field]?.length || busy.value || rowBusy(entry)) return
  if (!confirmations.value[entry.id]) { setRowError(entry, '请先勾选确认移除语音或清空资料'); return }
  const reason = reasonFor(entry)
  if (!reason) return
  await mutate(entry, () => api.patch(`/admin/moderation/boosters/${entry.id}/details`, { [field]: [], reason }))
}
function voiceErrorKey(entry) { return `${entry.id}:${entry.voice_url}` }
async function retryVoice() { await load(page.value) }
watch(tab, () => { reasons.value = {}; confirmations.value = {}; rowErrors.value = {}; load() })
watch(voiceStatus, () => { if (tab.value === 'voices') load() })
onMounted(() => load())
onUnmounted(() => { disposed = true; sequence += 1 })
</script>
<template>
  <section class="surface-card space-y-4 p-5 sm:p-8">
    <h2 class="section-title">内容审核与巡检</h2>
    <div class="flex flex-wrap gap-2"><button v-for="entry in [{key:'services',label:'服务卡'},{key:'reviews',label:'评价'},{key:'boosters',label:'达人资料'},{key:'voices',label:'语音审核'}]" :key="entry.key" type="button" :class="tab === entry.key ? 'tab-pill-active' : 'tab-pill'" @click="tab = entry.key">{{ entry.label }}</button></div>
    <label v-if="tab === 'voices'" class="flex items-center gap-3 text-sm">审核状态<select v-model="voiceStatus" class="input !w-auto"><option value="PENDING">待审核</option><option value="APPROVED">已通过</option><option value="REJECTED">未通过</option><option value="">全部历史</option></select></label>
    <form class="flex gap-3" role="search" @submit.prevent="load()"><input v-model="q" class="input flex-1" type="search" maxlength="100" placeholder="搜索内容或用户" aria-label="搜索巡检内容" /><button class="btn-secondary" type="submit">搜索</button></form>
    <p v-if="error" class="message-error" role="alert">{{ error }} <button class="underline" type="button" @click="load(page)">重试</button></p>
    <p v-if="message" class="message-success" role="status">{{ message }}</p>
    <p v-if="busy" role="status" class="text-ink-2">正在加载…</p>
    <p v-else-if="!items.length" class="text-ink-2">暂无匹配内容</p>
    <ul class="space-y-3">
      <li v-for="entry in items" :key="`${tab}:${entry.id}`" class="info-tile space-y-3" :aria-busy="rowBusy(entry)">
        <div class="flex flex-wrap items-start gap-3">
          <img v-if="entry.avatar_url || entry.cover_url" :src="entry.avatar_url || entry.cover_url" class="h-14 w-14 rounded-lg object-cover" alt="" />
          <div class="min-w-0 flex-1">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <p class="break-words font-medium">#{{ entry.id }} · {{ entry.title || entry.username || entry.reviewer?.username || '评价' }}</p>
              <span :class="statusMeta(entry).badge">{{ statusMeta(entry).label }}</span>
            </div>
            <p class="mt-1 break-words text-sm text-ink-2">{{ entry.content || entry.description || entry.bio }}</p>
          </div>
        </div>
        <label v-if="tab !== 'voices' || entry.status === 'PENDING'" class="block space-y-1.5 text-sm"><span class="text-ink-2">调整或审核原因</span><input v-model="reasons[entry.id]" type="text" class="input min-h-[44px]" maxlength="500" :disabled="busy || rowBusy(entry)" placeholder="填写原因，最多500字；拒绝审核时请说明如何修改" /></label>
        <p v-if="rowErrors[entry.id]" class="text-xs text-danger" role="alert">{{ rowErrors[entry.id] }}</p>
        <label v-if="tab === 'boosters'" class="flex items-start gap-2 text-sm text-ink-2"><input v-model="confirmations[entry.id]" type="checkbox" class="mt-1 h-4 w-4 shrink-0" :disabled="busy || rowBusy(entry)" /><span>我确认移除语音或清空资料。清空资料无法恢复；移除公开语音时，申请试音保留，仅本人和审核者可见，其他语音文件将删除。</span></label>
        <template v-if="tab === 'boosters'">
          <div v-if="entry.voice_url" class="space-y-2" data-voice-preview>
            <p class="text-sm font-medium">语音介绍 <span v-if="entry.voice_duration_seconds" class="text-ink-2">{{ Math.ceil(entry.voice_duration_seconds) }} 秒</span></p>
            <audio :key="entry.voice_url" :src="entry.voice_url" controls preload="none" class="w-full max-w-md" :aria-label="`${entry.username} 的语音介绍`" @error="voiceErrors.add(voiceErrorKey(entry))" />
            <p v-if="voiceErrors.has(voiceErrorKey(entry))" role="status" class="text-sm text-ink-2">语音暂时无法播放 <button type="button" class="underline" :disabled="busy" @click="retryVoice">刷新播放地址</button></p>
            <button type="button" class="btn-secondary" :disabled="busy || rowBusy(entry)" @click="removeVoice(entry)">移除公开语音</button>
          </div>
          <div v-if="entry.heroes?.length" class="space-y-2"><p class="break-words text-sm"><span class="font-medium">擅长英雄：</span>{{ entry.heroes.join('、') }}</p><button type="button" class="btn-secondary" :disabled="busy || rowBusy(entry)" @click="clearDetails(entry, 'heroes')">清空擅长英雄</button></div>
          <div v-if="entry.rank_tags?.length" class="space-y-2"><p class="break-words text-sm"><span class="font-medium">段位标签：</span>{{ entry.rank_tags.join('、') }}</p><button type="button" class="btn-secondary" :disabled="busy || rowBusy(entry)" @click="clearDetails(entry, 'rank_tags')">清空段位标签</button></div>
          <div v-if="entry.regular_hours?.length" class="space-y-2"><p class="text-sm font-medium">常驻时段（UTC+8）</p><ul class="text-sm text-ink-2"><li v-for="(slot, index) in entry.regular_hours" :key="index">{{ weekdays[slot.weekday] }} {{ slot.start }}–{{ slot.end < slot.start ? '次日 ' : '' }}{{ slot.end }}</li></ul><button type="button" class="btn-secondary" :disabled="busy || rowBusy(entry)" @click="clearDetails(entry, 'regular_hours')">清空常驻时段</button></div>
        </template>
        <template v-if="tab === 'voices'">
          <p class="text-sm text-ink-2">达人 #{{ entry.user_id }} · 第 {{ entry.version }} 版 · {{ {PENDING:'待审核',APPROVED:'已通过',REJECTED:'未通过',SUPERSEDED:'已替换',DELETED:'已移除'}[entry.status] }} · {{ Math.ceil(entry.duration_seconds) }} 秒</p>
          <audio v-if="entry.url" :key="entry.url" :src="entry.url" controls preload="none" class="w-full max-w-md" :aria-label="`${entry.username} 的第 ${entry.version} 版待审语音`" @error="voiceErrors.add(`${entry.id}:${entry.url}`)" />
          <p v-if="voiceErrors.has(`${entry.id}:${entry.url}`)" class="text-sm text-ink-2" role="status">试听地址暂不可用 <button type="button" class="underline" @click="load(page)">刷新地址</button></p>
          <p v-if="entry.review_note" class="text-sm text-ink-2">审核原因：{{ entry.review_note }}（审核人 #{{ entry.reviewed_by_admin_id }}，{{ formatDateTime(entry.reviewed_at) }}）</p>
          <div v-if="entry.status === 'PENDING'" class="flex gap-3"><button type="button" class="btn-primary" :disabled="busy || rowBusy(entry)" @click="reviewVoice(entry, true)">通过并展示</button><button type="button" class="btn-secondary" :disabled="busy || rowBusy(entry)" @click="reviewVoice(entry, false)">拒绝</button></div>
        </template>
        <button v-else type="button" class="btn-secondary" :disabled="busy || rowBusy(entry)" @click="toggle(entry)">{{ tab === 'services' ? entry.is_available && !entry.moderation_hidden ? '下架' : '上架' : (entry.is_hidden || entry.profile_hidden) ? '恢复展示' : '隐藏' }}</button>
      </li>
    </ul>
    <div v-if="pages > 1" class="flex items-center justify-between"><button type="button" class="btn-secondary" :disabled="page <= 1 || busy" @click="load(page - 1)">上一页</button><span>{{ page }} / {{ pages }}</span><button type="button" class="btn-secondary" :disabled="page >= pages || busy" @click="load(page + 1)">下一页</button></div>
    <div v-if="error || message" class="fixed bottom-20 right-4 z-40 max-w-sm rounded-2xl border border-line-2 bg-elevated px-4 py-3 shadow-pop md:bottom-6" :role="error ? 'alert' : 'status'">
      <div class="flex items-start gap-3 text-sm">
        <p class="flex-1" :class="error ? 'text-danger' : 'text-success'">{{ error || message }}</p>
        <button type="button" class="shrink-0 text-xs text-ink-2 underline" @click="error = ''; message = ''">关闭</button>
      </div>
    </div>
  </section>
</template>
