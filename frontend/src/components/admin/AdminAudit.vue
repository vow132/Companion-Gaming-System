<script setup>
import { computed, onMounted, ref } from 'vue'
import api from '@/utils/api'
import { formatDateTime } from '@/utils/display'

const page = ref(1)
const pageSize = 25
const total = ref(0)
const items = ref([])
const error = ref('')
const actor = ref('')
const query = ref('')
const loading = ref(false)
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
  } catch (e) {
    error.value = e.message || '读取审计日志失败'
  } finally {
    loading.value = false
  }
}

onMounted(() => load(1))
</script>

<template>
  <section class="surface-card p-5 sm:p-6">
    <h2 class="text-xl font-semibold">审计日志</h2>
    <form class="mt-4 flex flex-wrap gap-2" @submit.prevent="load(1)">
      <input v-model="actor" type="number" min="1" class="input" aria-label="管理员 ID" placeholder="管理员 ID">
      <input v-model="query" type="search" maxlength="100" class="input" aria-label="操作或说明" placeholder="操作、批次号或变更字段">
      <button type="submit" class="btn-secondary" :disabled="loading">查询</button>
    </form>
    <p v-if="error" class="message-error mt-3" role="alert">{{ error }}</p>
    <p v-if="loading" class="mt-3 text-ink-3" role="status">正在读取日志…</p>
    <div v-else-if="items.length" class="mt-4 overflow-x-auto">
      <table class="w-full text-left text-sm">
        <thead><tr class="text-ink-3"><th>时间</th><th>管理员</th><th>操作</th><th>说明</th></tr></thead>
        <tbody>
          <tr v-for="entry in items" :key="entry.id" class="border-t border-line-1">
            <td class="py-3 pr-4 whitespace-nowrap">{{ formatDateTime(entry.created_at) }}</td>
            <td class="pr-4">#{{ entry.actor_id }}</td>
            <td class="pr-4 break-all">{{ entry.method }} {{ entry.path }}</td>
            <td class="break-words">{{ entry.reason || '—' }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-else-if="!error" class="mt-4 text-ink-3">暂无操作记录</p>
    <div class="mt-4 flex items-center gap-3">
      <button class="btn-secondary" :disabled="loading || page <= 1" @click="load(page - 1)">上一页</button>
      <span class="text-sm text-ink-2">{{ page }} / {{ pages }} · 共 {{ total }} 条</span>
      <button class="btn-secondary" :disabled="loading || page >= pages" @click="load(page + 1)">下一页</button>
      <button v-if="error" class="btn-secondary" @click="load(page)">重试</button>
    </div>
  </section>
</template>
