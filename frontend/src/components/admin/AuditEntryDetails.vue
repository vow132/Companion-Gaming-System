<script setup>
import { auditChanges, auditValue, maskAuditSession } from '@/utils/adminAudit'
defineProps({ entry: { type: Object, required: true } })
</script>
<template>
  <div>
              <dl class="grid gap-3 text-xs sm:grid-cols-4"><div><dt class="font-medium text-ink-2">客户端 IP</dt><dd class="mt-1 break-all text-ink-1">{{ entry.ip_address || '未记录' }}</dd></div><div><dt class="font-medium text-ink-2">设备会话（脱敏）</dt><dd class="mt-1 break-all font-mono text-ink-1">{{ maskAuditSession(entry.session_id) }}</dd></div><div><dt class="font-medium text-ink-2">响应状态</dt><dd class="mt-1 font-mono text-ink-1">{{ entry.status_code ?? '未记录' }}</dd></div><div><dt class="font-medium text-ink-2">目标 ID</dt><dd class="mt-1"><pre class="whitespace-pre-wrap break-all">{{ auditValue(entry.target_ids) }}</pre></dd></div></dl>
              <div v-if="auditChanges(entry).length" class="mt-4 max-h-96 overflow-auto" tabindex="0" aria-label="字段变更明细">
                <section v-for="change in auditChanges(entry)" :key="change.key" class="mb-4">
                  <h3 class="text-sm font-medium">{{ change.action }} · {{ change.table }} · #{{ change.ids }}</h3>
                  <table v-if="change.fields.length" class="mt-2 w-full table-fixed text-left text-xs"><thead><tr class="text-ink-2"><th class="w-1/4 py-2 pr-3">字段</th><th class="pr-3">变更前</th><th>变更后</th></tr></thead><tbody><tr v-for="field in change.fields" :key="field.field" class="border-t border-line-1 align-top"><td class="break-all py-2 pr-3 font-mono">{{ field.field }}</td><td class="py-2 pr-3"><pre class="whitespace-pre-wrap break-all">{{ field.before }}</pre></td><td class="py-2"><pre class="whitespace-pre-wrap break-all">{{ field.after }}</pre></td></tr></tbody></table>
                  <p v-else class="mt-2 text-xs text-ink-2">未记录字段值</p>
                </section>
              </div>
              <p v-else class="mt-4 text-xs text-ink-2">此历史记录未保存字段级变更，请参考操作说明。</p>

  </div>
</template>
