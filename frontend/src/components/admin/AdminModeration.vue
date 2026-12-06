<script setup>
import { onMounted, ref, watch } from 'vue'
import api from '@/utils/api'
import { errorText } from '@/api/boss'
const tab = ref('services')
const q = ref('')
const items = ref([])
const page = ref(1)
const pages = ref(1)
const busy = ref(false)
const error = ref('')
let sequence = 0
async function load(next = 1) {
  const request = ++sequence
  busy.value = true
  error.value = ''
  try {
    const { data } = await api.get(`/admin/moderation/${tab.value}`, { params: { page: next, page_size: 20, q: q.value.trim() || undefined } })
    if (request !== sequence) return
    items.value = data.items || []
    page.value = next
    pages.value = data.pages || Math.max(1, Math.ceil((data.total || 0) / 20))
  } catch (e) { if (request === sequence) error.value = errorText(e) }
  finally { if (request === sequence) busy.value = false }
}
async function toggle(entry) {
  const key = tab.value === 'services' ? 'is_available' : tab.value === 'reviews' ? 'is_hidden' : 'profile_hidden'
  const value = key === 'is_available' ? !(entry.is_available && !entry.moderation_hidden) : !entry[key]
  const reason = window.prompt('填写调整展示状态的原因')
  if (!reason?.trim()) return
  try { await api.patch(`/admin/moderation/${tab.value}/${entry.id}`, { [key]: value, reason: reason.trim() }); await load(page.value) }
  catch (e) { error.value = errorText(e) }
}
watch(tab, () => load())
onMounted(() => load())
</script>
<template>
  <section class="surface-card space-y-4 p-5 sm:p-8">
    <h2 class="section-title">公开内容巡检</h2>
    <div class="flex flex-wrap gap-2"><button v-for="entry in [{key:'services',label:'服务卡'},{key:'reviews',label:'评价'},{key:'boosters',label:'达人资料'}]" :key="entry.key" type="button" :class="tab === entry.key ? 'tab-pill-active' : 'tab-pill'" @click="tab = entry.key">{{ entry.label }}</button></div>
    <form class="flex gap-3" role="search" @submit.prevent="load()"><input v-model="q" class="input flex-1" type="search" placeholder="搜索内容或用户" aria-label="搜索巡检内容" /><button class="btn-secondary" type="submit">搜索</button></form>
    <p v-if="error" class="message-error" role="alert">{{ error }} <button class="underline" type="button" @click="load(page)">重试</button></p>
    <p v-if="busy" role="status" class="text-ink-2">正在加载…</p>
    <p v-else-if="!items.length" class="text-ink-2">暂无匹配内容</p>
    <ul class="space-y-3"><li v-for="entry in items" :key="entry.id" class="info-tile space-y-2"><div class="flex items-center gap-3"><img v-if="entry.avatar_url || entry.cover_url" :src="entry.avatar_url || entry.cover_url" class="h-14 w-14 rounded-lg object-cover" alt="" /><div class="min-w-0"><p class="break-words font-medium">#{{ entry.id }} · {{ entry.title || entry.username || entry.reviewer?.username || '评价' }}</p><p class="text-sm text-ink-2">{{ entry.content || entry.description || entry.bio }}</p></div></div><button type="button" class="btn-secondary" @click="toggle(entry)">{{ tab === 'services' ? entry.is_available && !entry.moderation_hidden ? '下架' : '上架' : (entry.is_hidden || entry.profile_hidden) ? '恢复展示' : '隐藏' }}</button></li></ul>
    <div v-if="pages > 1" class="flex items-center justify-between"><button type="button" class="btn-secondary" :disabled="page <= 1 || busy" @click="load(page - 1)">上一页</button><span>{{ page }} / {{ pages }}</span><button type="button" class="btn-secondary" :disabled="page >= pages || busy" @click="load(page + 1)">下一页</button></div>
  </section>
</template>
