<script setup>
import { computed, onMounted, ref } from 'vue'
import api from '@/utils/api'
import { formatDateTime } from '@/utils/display'
import { auditTargets } from '@/utils/adminAudit'
import AuditEntryDetails from '@/components/admin/AuditEntryDetails.vue'

const page = ref(1)
const pageSize = 25
const total = ref(0)
const items = ref([])
const error = ref('')
const actor = ref('')
const query = ref('')
const loading = ref(false)
const expanded = ref(new Set())
const pages = computed(() => Math.max(1, Math.ceil(total.value / pageSize)))

async function load(next) {
  if (loading.value) return
  loading.value = true
  error.value = ''
  try {
    const { data } = await api.get('/admin/audit', { params: { page: next, page_size: pageSize, actor_id: actor.value || undefined, q: query.value.trim() || undefined } })
    items.value = data.items
    total.value = data.total
    page.value = next
    expanded.value = new Set()
  } catch (e) {
    error.value = e.message || '读取审计日志失败'
  } finally {
    loading.value = false
  }
}

function toggleDetails(id) {
  const next = new Set(expanded.value)
  next.has(id) ? next.delete(id) : next.add(id)
  expanded.value = next
}

onMounted(() => load(1))
</script>

<template>
  <section class="surface-card p-5 sm:p-6">
    <h2 class="text-xl font-semibold">审计日志</h2>
    <form class="mt-4 flex flex-wrap gap-2" @submit.prevent="load(1)">
      <input v-model="actor" type="number" min="1" class="input" aria-label="管理员 ID" placeholder="管理员 ID">
      <input v-model="query" type="search" maxlength="100" class="input" aria-label="操作或说明" placeholder="操作路径、批次号或说明">
      <button type="submit" class="btn-secondary" :disabled="loading">查询</button>
    </form>
    <p v-if="error" class="message-error mt-3" role="alert">{{ error }}</p>
    <p v-if="loading" class="mt-3 text-ink-3" role="status">正在读取日志…</p>
    <div v-else-if="items.length" class="mt-4 hidden overflow-x-auto md:block">
      <table class="w-full min-w-[840px] text-left text-sm">
        <thead><tr class="text-ink-3"><th>时间</th><th>管理员</th><th>客户端 IP</th><th>操作 / 目标</th><th>说明</th><th>详情</th></tr></thead>
        <tbody>
          <template v-for="entry in items" :key="entry.id">
          <tr class="border-t border-line-1">
            <td class="py-3 pr-4 whitespace-nowrap">{{ formatDateTime(entry.created_at) }}</td>
            <td class="pr-4">#{{ entry.actor_id }}</td>
            <td class="pr-4 whitespace-nowrap">{{ entry.ip_address || '未记录' }}</td>
            <td class="pr-4 break-all"><span>{{ entry.method }} {{ entry.path }}</span><span class="mt-1 block text-xs text-ink-2">{{ auditTargets(entry.target_ids) }}</span></td>
            <td class="break-words">{{ entry.reason || '—' }}</td>
            <td class="pl-3"><button type="button" class="btn-ghost whitespace-nowrap" :aria-expanded="expanded.has(entry.id)" :aria-controls="`audit-details-${entry.id}`" @click="toggleDetails(entry.id)">{{ expanded.has(entry.id) ? '收起' : '查看变更' }}</button></td>
          </tr>
          <tr v-if="expanded.has(entry.id)" :id="`audit-details-${entry.id}`" class="border-t border-line-1 bg-surface-2">
            <td colspan="6" class="p-4 sm:p-5">
              <AuditEntryDetails :entry="entry" />
            </td>
          </tr>
          </template>
        </tbody>
      </table>
    </div>
    <p v-else-if="!error" class="mt-4 text-ink-3">暂无操作记录</p>
    <ul v-if="!loading && items.length" class="mt-4 space-y-3 md:hidden"><li v-for="entry in items" :key="entry.id" class="rounded-xl border border-line-1 p-4"><div class="flex items-center justify-between gap-3 text-xs text-ink-2"><span>{{ formatDateTime(entry.created_at) }}</span><span>管理员 #{{ entry.actor_id }}</span></div><p class="mt-3 break-all font-mono text-xs">{{ entry.method }} {{ entry.path }}</p><dl class="mt-3 space-y-2 text-xs"><div><dt class="text-ink-2">客户端 IP</dt><dd class="mt-1 break-all">{{ entry.ip_address || '未记录' }}</dd></div><div><dt class="text-ink-2">目标 ID</dt><dd class="mt-1 break-all">{{ auditTargets(entry.target_ids) }}</dd></div></dl><p class="mt-3 break-words text-sm">{{ entry.reason || '—' }}</p><button type="button" class="btn-ghost mt-3" :aria-expanded="expanded.has(entry.id)" :aria-controls="`audit-mobile-details-${entry.id}`" @click="toggleDetails(entry.id)">{{ expanded.has(entry.id) ? '收起' : '查看变更' }}</button><div v-if="expanded.has(entry.id)" :id="`audit-mobile-details-${entry.id}`" class="mt-4 border-t border-line-1 pt-4"><AuditEntryDetails :entry="entry" /></div></li></ul>
    <div class="mt-4 flex items-center gap-3">
      <button class="btn-secondary" :disabled="loading || page <= 1" @click="load(page - 1)">上一页</button>
      <span class="text-sm text-ink-2">{{ page }} / {{ pages }} · 共 {{ total }} 条</span>
      <button class="btn-secondary" :disabled="loading || page >= pages" @click="load(page + 1)">下一页</button>
      <button v-if="error" class="btn-secondary" @click="load(page)">重试</button>
    </div>
  </section>
</template>
