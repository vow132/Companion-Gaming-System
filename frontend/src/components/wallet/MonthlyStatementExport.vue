<script setup>
import { ref } from 'vue'
import api from '@/utils/api'
import { errorText } from '@/api/boss'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const today = new Date()
const month = ref(`${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}`)
const busy = ref(false)
const error = ref('')

async function download() {
  if (!/^\d{4}-(0[1-9]|1[0-2])$/.test(month.value) || busy.value) return
  busy.value = true
  error.value = ''
  const session = auth.getSessionContext()
  const selectedMonth = month.value
  try {
    const { data } = await api.get('/wallet/spending-statement', { params: { month: selectedMonth }, responseType: 'blob' })
    if (!auth.isCurrentSession(session, { requireSameToken: false })) return
    const url = URL.createObjectURL(data)
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = `消费账单-${selectedMonth}.csv`
    anchor.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  } catch (e) { error.value = errorText(e, '账单导出失败，请重试') }
  finally { busy.value = false }
}
</script>

<template>
  <form class="mt-4 flex flex-wrap items-end gap-3" @submit.prevent="download">
    <label class="text-sm text-ink-2">消费月份
      <input v-model="month" type="month" class="input mt-1" required aria-label="消费账单月份" />
    </label>
    <button class="btn-secondary !px-4 !py-2" type="submit" :disabled="busy || !month">{{ busy ? '导出中…' : '导出消费账单 CSV' }}</button>
    <p class="w-full text-xs text-ink-3">包含托管支出、打赏与退款，按北京时间统计。</p>
    <p v-if="error" class="text-sm text-danger" role="alert">{{ error }}</p>
  </form>
</template>
