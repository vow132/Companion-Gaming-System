<script setup>
import { computed, onMounted, ref } from 'vue'
import { FileSearch, Search } from 'lucide-vue-next'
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

function methodBadgeClass(method) {
  const m = String(method || '').toUpperCase()
  if (m === 'DELETE') return 'bg-danger-soft text-danger'
  if (m === 'POST') return 'bg-primary-soft text-primary'
  if (m === 'PUT' || m === 'PATCH') return 'bg-info-soft text-info'
  return 'bg-surface-3 text-ink-2'
}

async function load(next) {
  if (loading.value) return
  loading.value = true
  error.value = ''
  try {
    const { data } = await api.get('/admin/audit', {
      params: {
        page: next,
        page_size: pageSize,
        actor_id: actor.value || undefined,
        q: query.value.trim() || undefined,
      },
    })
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
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div>
        <h2 class="text-lg font-semibold text-ink-1">审计日志</h2>
        <p class="mt-0.5 text-xs text-ink-3">记录管理员敏感操作、客户端 IP 与字段变更前后快照</p>
      </div>
      <span v-if="total" class="text-xs tabular-nums text-ink-3">共 {{ total }} 条</span>
    </div>

    <form class="mt-4 flex flex-wrap items-center gap-2" @submit.prevent="load(1)">
      <input
        v-model="actor"
        type="number"
        min="1"
        class="input !w-36 min-h-[40px]"
        aria-label="管理员 ID"
        placeholder="管理员 ID"
      />
      <div class="relative min-w-[220px] flex-1">
        <Search :size="15" class="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-ink-3" aria-hidden="true" />
        <input
          v-model="query"
          type="search"
          maxlength="100"
          class="input min-h-[40px] !pl-9"
          aria-label="操作或说明"
          placeholder="操作路径、批次号或说明"
        />
      </div>
      <button type="submit" class="btn-secondary min-h-[40px] !px-4" :disabled="loading">查询</button>
    </form>

    <p v-if="error" class="message-error mt-3" role="alert">{{ error }}</p>
    <div v-if="loading" class="mt-4 space-y-2.5" aria-busy="true">
      <div v-for="n in 4" :key="n" class="skeleton h-12 !rounded-tile"></div>
    </div>

    <div v-else-if="items.length" class="mt-4 hidden overflow-x-auto md:block">
      <table class="data-table min-w-[840px]">
        <thead>
          <tr>
            <th>时间</th>
            <th class="whitespace-nowrap">管理员</th>
            <th>客户端 IP</th>
            <th class="min-w-[280px]">操作 / 目标</th>
            <th>说明</th>
            <th class="text-right">详情</th>
          </tr>
        </thead>
        <tbody>
          <template v-for="entry in items" :key="entry.id">
            <tr>
              <td class="whitespace-nowrap tabular-nums text-ink-2">{{ formatDateTime(entry.created_at) }}</td>
              <td class="whitespace-nowrap font-mono text-xs text-ink-1">#{{ entry.actor_id }}</td>
              <td class="whitespace-nowrap font-mono text-xs text-ink-2">{{ entry.ip_address || '未记录' }}</td>
              <td class="break-all">
                <div class="flex items-start gap-2">
                  <span class="admin-method-badge mt-0.5 shrink-0" :class="methodBadgeClass(entry.method)">{{ entry.method }}</span>
                  <span class="font-mono text-xs leading-5 text-ink-1">{{ entry.path }}</span>
                </div>
                <span class="mt-1 block font-mono text-[11px] text-ink-3">{{ auditTargets(entry.target_ids) }}</span>
              </td>
              <td class="max-w-[240px] break-words text-ink-2">{{ entry.reason || '—' }}</td>
              <td class="text-right">
                <button
                  type="button"
                  class="btn-ghost min-h-[34px] whitespace-nowrap !px-3 text-xs"
                  :aria-expanded="expanded.has(entry.id)"
                  :aria-controls="`audit-details-${entry.id}`"
                  @click="toggleDetails(entry.id)"
                >
                  {{ expanded.has(entry.id) ? '收起' : '查看变更' }}
                </button>
              </td>
            </tr>
            <tr v-if="expanded.has(entry.id)" :id="`audit-details-${entry.id}`" class="bg-surface-2">
              <td colspan="6" class="p-4 sm:p-5">
                <AuditEntryDetails :entry="entry" />
              </td>
            </tr>
          </template>
        </tbody>
      </table>
    </div>

    <div v-else-if="!error" class="empty-state mt-6 !py-12">
      <div class="empty-state__icon !h-12 !w-12" aria-hidden="true">
        <FileSearch :size="22" class="text-ink-3" />
      </div>
      <h3 class="empty-state__title">暂无操作记录</h3>
      <p class="empty-state__copy">当前筛选条件下没有审计日志。</p>
    </div>

    <ul v-if="!loading && items.length" class="mt-4 space-y-3 md:hidden">
      <li v-for="entry in items" :key="entry.id" class="rounded-[14px] border border-line-1 bg-surface p-4">
        <div class="flex items-center justify-between gap-3 text-xs text-ink-2">
          <span class="tabular-nums">{{ formatDateTime(entry.created_at) }}</span>
          <span class="font-mono">管理员 #{{ entry.actor_id }}</span>
        </div>
        <div class="mt-2.5 flex flex-wrap items-center gap-1.5 break-all">
          <span class="admin-method-badge" :class="methodBadgeClass(entry.method)">{{ entry.method }}</span>
          <span class="font-mono text-xs text-ink-1">{{ entry.path }}</span>
        </div>
        <dl class="mt-3 space-y-2 text-xs">
          <div>
            <dt class="text-ink-3">客户端 IP</dt>
            <dd class="mt-0.5 break-all font-mono text-ink-2">{{ entry.ip_address || '未记录' }}</dd>
          </div>
          <div>
            <dt class="text-ink-3">目标 ID</dt>
            <dd class="mt-0.5 break-all font-mono text-ink-2">{{ auditTargets(entry.target_ids) }}</dd>
          </div>
        </dl>
        <p class="mt-3 break-words text-sm text-ink-1">{{ entry.reason || '—' }}</p>
        <button
          type="button"
          class="btn-ghost mt-3 !px-3 text-xs"
          :aria-expanded="expanded.has(entry.id)"
          :aria-controls="`audit-mobile-details-${entry.id}`"
          @click="toggleDetails(entry.id)"
        >
          {{ expanded.has(entry.id) ? '收起' : '查看变更' }}
        </button>
        <div v-if="expanded.has(entry.id)" :id="`audit-mobile-details-${entry.id}`" class="mt-4 border-t border-line-1 pt-4">
          <AuditEntryDetails :entry="entry" />
        </div>
      </li>
    </ul>

    <div class="mt-5 flex flex-wrap items-center gap-3 border-t border-line-1 pt-4">
      <button class="btn-secondary min-h-[38px] !px-4 text-sm" :disabled="loading || page <= 1" @click="load(page - 1)">上一页</button>
      <span class="text-xs tabular-nums text-ink-2">{{ page }} / {{ pages }} · 共 {{ total }} 条</span>
      <button class="btn-secondary min-h-[38px] !px-4 text-sm" :disabled="loading || page >= pages" @click="load(page + 1)">下一页</button>
      <button v-if="error" class="btn-secondary min-h-[38px] !px-4 text-sm" @click="load(page)">重试</button>
    </div>
  </section>
</template>
