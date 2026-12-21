<script setup>
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import api from '@/utils/api'

const router = useRouter()
const items = ref([]), templates = ref([]), error = ref(''), message = ref(''), busy = ref(false)
const title = ref(''), content = ref('')
let timer
async function load() {
  if (document.visibilityState === 'hidden' || busy.value) return
  busy.value = true; error.value = ''
  try { const [queue, replies] = await Promise.all([api.get('/admin/support/queue'), api.get('/admin/support/templates')]); items.value = queue.data.items; templates.value = replies.data.items }
  catch (e) { error.value = e.message || '加载客服队列失败' }
  finally { busy.value = false }
}
async function open(item) {
  if (item.kind !== 'CHAT') { router.push({ name: 'admin', query: { tab: item.kind === 'AFTER_SALE' ? 'afterSales' : 'chat-risk' } }); return }
  try { await api.post(`/admin/support/conversations/${item.id}/claim`); router.push({ name: 'chat-detail', params: { id: item.id } }) }
  catch (e) { error.value = e.message || '接入客服会话失败' }
}
async function copy(reply) {
  try { await navigator.clipboard.writeText(reply.content); message.value = '回复已复制，可在客服会话中粘贴发送' }
  catch { message.value = reply.content }
}
async function saveTemplate() {
  try { await api.post('/admin/support/templates', { title: title.value, content: content.value }); title.value = ''; content.value = ''; await load() }
  catch (e) { error.value = e.message || '保存回复模板失败' }
}
onMounted(() => { load(); timer = setInterval(load, 30000) })
onBeforeUnmount(() => clearInterval(timer))
</script>

<template>
  <section class="surface-card p-5 sm:p-8"><div class="flex items-center justify-between gap-3"><div><h2 class="text-2xl font-semibold">客服待办</h2><p class="mt-2 text-sm text-ink-2">待回复会话、售后申请和聊天风控按等待时间排列，超时会话高亮提醒。</p></div><button class="btn-secondary" :disabled="busy" @click="load">刷新</button></div><p v-if="error" class="message-error mt-4" role="alert">{{ error }}</p><p v-if="message" class="message-success mt-4" role="status">{{ message }}</p>
    <div class="mt-5 space-y-3"><button v-for="item in items" :key="`${item.kind}:${item.id}`" class="info-tile block w-full p-4 text-left" :class="item.overdue ? 'border-danger bg-danger-soft' : ''" @click="open(item)"><div class="flex justify-between gap-3"><strong>{{ item.title }}</strong><span class="text-sm" :class="item.overdue ? 'text-danger' : 'text-ink-3'">{{ item.overdue ? '超时未回复 · ' : '' }}等待 {{ item.waiting_minutes }} 分钟</span></div><p class="mt-2 truncate text-sm text-ink-2">{{ item.preview }}</p></button><p v-if="!items.length && !busy" class="py-8 text-center text-ink-3">当前没有待处理的客服事项</p></div>
    <details class="mt-6 border-t border-line-1 pt-5"><summary class="cursor-pointer font-semibold">快捷回复模板</summary><div class="mt-3 flex flex-wrap gap-2"><button v-for="reply in templates" :key="reply.id" class="btn-secondary" @click="copy(reply)">{{ reply.title }}</button></div><form class="mt-4 space-y-3" @submit.prevent="saveTemplate"><input v-model="title" class="input" placeholder="模板名称" aria-label="回复模板名称" maxlength="100" required /><textarea v-model="content" class="input" rows="3" placeholder="回复内容" aria-label="回复模板内容" maxlength="2000" required /><button class="btn-primary">保存新模板</button></form></details>
  </section>
</template>
