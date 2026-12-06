<script setup>
import { computed, onMounted, ref } from 'vue'
import { useAuthStore } from '@/stores/auth'
import { useWalletStore } from '@/stores/wallet'
import { bossApi, errorText } from '@/api/boss'
import api from '@/utils/api'
const auth = useAuthStore()
const wallet = useWalletStore()
const quota = ref(null)
const busy = ref(false)
const error = ref('')
const daily = computed(() => wallet.depositOverview)
async function load() {
  error.value = ''
  try {
    const [response, deposit] = await Promise.all([api.get('/orders/my-quota'), wallet.fetchDepositOverview()])
    quota.value = response.data
    if (!deposit.success) error.value = deposit.error || '今日配额读取失败'
  } catch (e) { error.value = errorText(e, '接单配额读取失败') }
}
async function setStatus(work_status) {
  busy.value = true
  error.value = ''
  try { await bossApi.updateMyBoosterProfile({ work_status }); await auth.fetchCurrentUser() }
  catch (e) { error.value = errorText(e) }
  finally { busy.value = false }
}
onMounted(load)
</script>
<template>
  <section class="surface-card space-y-3 p-4" aria-label="接单状态与配额">
    <div class="flex flex-wrap items-center gap-2"><span class="mr-2 text-sm font-medium">接单状态</span><button v-for="entry in [{value:'AVAILABLE',label:'可接单'},{value:'BUSY',label:'忙碌'},{value:'RESTING',label:'休息'}]" :key="entry.value" type="button" class="filter-pill" :class="{ 'filter-pill-active': auth.user?.work_status === entry.value }" :aria-pressed="auth.user?.work_status === entry.value" :disabled="busy" @click="setStatus(entry.value)">{{ entry.label }}</button></div>
    <div class="grid gap-3 sm:grid-cols-2">
      <div v-if="daily"><p class="text-sm text-ink-2">今日已接 {{ daily.daily_accepted_count }} / {{ daily.daily_accept_limit == null ? '不限' : daily.daily_accept_limit }}</p><progress v-if="daily.daily_accept_limit != null" class="mt-1 h-2 w-full accent-primary" :max="Math.max(1,daily.daily_accept_limit)" :value="daily.daily_accepted_count" aria-label="今日接单配额" /></div>
      <div v-if="quota"><p class="text-sm text-ink-2">同时在途 {{ quota.active_count }} / {{ quota.active_limit }}</p><progress class="mt-1 h-2 w-full accent-primary" :max="Math.max(1,quota.active_limit)" :value="quota.active_count" aria-label="同时在途配额" /></div>
    </div>
    <p v-if="error" class="text-sm text-danger" role="alert">{{ error }} <button type="button" class="underline" @click="load">重试</button></p>
  </section>
</template>
