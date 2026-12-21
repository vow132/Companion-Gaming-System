<script setup>
import { onBeforeUnmount, onMounted, ref } from 'vue'
import api from '@/utils/api'
import { errorText } from '@/api/boss'
import { useAuthStore } from '@/stores/auth'

const props = defineProps({ variant: { type: String, default: 'default' } })
const auth = useAuthStore()
const state = ref(null)
const busy = ref(false)
const error = ref('')
const message = ref('')
const hours = ref([])
const weekdays = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']
const reasons = {
  OPERATOR_RESTRICTED: '运营已限制接单，请联系平台。', MANUAL_RESTING: '手动休息优先于自动模式。',
  NO_SCHEDULE: '尚未配置常驻时段，自动模式当前为休息。', OUTSIDE_SCHEDULE: '当前不在常驻时段。',
  IN_SCHEDULE: '当前在常驻时段，自动接单已生效。', MANUAL: '自动模式已关闭，沿用手动状态。',
  QUOTA_FULL: '进行中订单已达配额上限，当前自动显示为忙碌。',
}
const labels = { AVAILABLE: '可接单', BUSY: '忙碌', RESTING: '休息' }
let timer
let alive = true
let sequence = 0
async function load(syncHours = false) {
  const request = ++sequence
  try {
    const { data } = await api.get('/work-availability')
    if (!alive || request !== sequence) return
    state.value = data
    if (syncHours) hours.value = data.regular_hours.map(row => ({ ...row }))
    error.value = ''
  } catch (e) { if (alive && request === sequence) error.value = errorText(e, '接单状态读取失败') }
}
async function save(patch, syncHours = false) {
  if (busy.value) return
  const request = ++sequence
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    const { data } = await api.put('/work-availability', patch)
    if (!alive || request !== sequence) return
    state.value = data
    if (syncHours) hours.value = data.regular_hours.map(row => ({ ...row }))
    await auth.fetchCurrentUser()
    if (alive && request === sequence) message.value = '接单设置已保存并立即生效'
  } catch (e) { if (alive && request === sequence) error.value = errorText(e, '接单设置保存失败') }
  finally { busy.value = false }
}
function saveHours() {
  return save({ regular_hours: hours.value.map(row => ({ weekday: Number(row.weekday), start: row.start, end: row.end })) }, true)
}
onMounted(async () => { await load(true); if (alive) timer = setInterval(() => { if (!busy.value) load() }, 30000) })
onBeforeUnmount(() => { alive = false; clearInterval(timer) })
</script>

<template>
  <section
    :class="variant === 'bx' ? 'space-y-4 rounded-[22px] border bx-hairline p-5' : 'surface-card space-y-4 p-4 sm:p-5'"
    :style="variant === 'bx' ? 'background: var(--bx-surface)' : undefined"
    aria-label="常驻时段与自动接单"
  >
    <div class="flex flex-wrap items-center justify-between gap-3">
      <h2 :class="variant === 'bx' ? 'font-semibold' : 'font-semibold text-ink-1'">接单状态</h2>
      <span
        v-if="state"
        :class="variant === 'bx' ? ['bx-status', `bx-status-${state.effective_status}`] : 'text-sm text-ink-2'"
        role="status"
      >
        {{ variant === 'bx' ? `当前：${labels[state.effective_status]}` : `当前生效：${labels[state.effective_status]}` }}
      </span>
    </div>
    <template v-if="state">
      <div class="flex flex-wrap gap-2">
        <button
          v-for="(label, value) in labels"
          :key="value"
          type="button"
          class="min-h-[44px]"
          :class="variant === 'bx'
            ? ['bx-chip', { 'bx-chip-active': state.manual_status === value }]
            : ['filter-pill', { 'filter-pill-active': state.manual_status === value }]"
          :aria-pressed="state.manual_status === value"
          :disabled="busy"
          @click="save({ manual_status: value })"
        >{{ label }}</button>
      </div>
      <label :class="variant === 'bx' ? 'flex min-h-[44px] items-center gap-3 text-sm' : 'flex min-h-[44px] items-center gap-3 text-sm text-ink-1'">
        <input type="checkbox" :checked="state.auto_enabled" :disabled="busy"
               @change="save({ auto_enabled: $event.target.checked })" />按常驻时段自动切换接单
      </label>
      <p :class="variant === 'bx' ? 'text-sm bx-muted' : 'text-sm text-ink-2'">{{ reasons[state.reason] }} 时段切换只影响新接单，在途订单继续履约。</p>
      <label :class="variant === 'bx' ? 'flex min-h-[44px] items-center gap-3 text-sm' : 'flex min-h-[44px] items-center gap-3 text-sm text-ink-1'">
        <input type="checkbox" :checked="state.auto_busy_at_quota" :disabled="busy"
               @change="save({ auto_busy_at_quota: $event.target.checked })" />进行中订单达配额上限时自动显示忙碌
      </label>
      <p v-if="state.auto_busy_at_quota" :class="variant === 'bx' ? 'text-sm bx-muted' : 'text-sm text-ink-2'" role="status">
        当前进行中 {{ state.active_claims }} / {{ state.quota_limit }}，剩余可接 {{ state.remaining_slots }} 单
      </p>
      <details :class="variant === 'bx' ? 'rounded-xl border bx-hairline p-3.5' : 'rounded-tile border border-line-1 p-3'">
        <summary :class="variant === 'bx' ? 'cursor-pointer font-medium' : 'cursor-pointer font-medium text-ink-1'">常驻时段（UTC+8）</summary>
        <p :class="variant === 'bx' ? 'mt-3 text-xs bx-faint' : 'mt-3 text-xs text-ink-3'">开始时间包含，结束时间不包含；结束早于开始表示跨午夜。最多14段，不能重叠。</p>
        <div
          v-for="(row, index) in hours"
          :key="index"
          :class="variant === 'bx'
            ? 'mt-3 grid grid-cols-2 items-end gap-2 rounded-xl border bx-hairline p-3 sm:grid-cols-[1fr_1fr_1fr_auto]'
            : 'mt-3 flex flex-wrap items-center gap-2'"
        >
          <div>
            <span v-if="variant === 'bx'" class="bx-field-label">星期</span>
            <select v-model="row.weekday" :class="variant === 'bx' ? 'bx-input min-h-[44px]' : 'input min-h-[44px] !w-auto'" :aria-label="`时段${index + 1}星期`" :disabled="busy">
              <option v-for="(day, value) in weekdays" :key="value" :value="value">{{ day }}</option>
            </select>
          </div>
          <div>
            <span v-if="variant === 'bx'" class="bx-field-label">开始</span>
            <input v-model="row.start" type="time" :class="variant === 'bx' ? 'bx-input min-h-[44px]' : 'input min-h-[44px] !w-auto'" :aria-label="`时段${index + 1}开始`" :disabled="busy" />
          </div>
          <div>
            <span v-if="variant === 'bx'" class="bx-field-label">{{ row.end < row.start ? '次日结束' : '结束' }}</span>
            <span v-else class="mr-2 text-ink-3">至</span>
            <input v-model="row.end" type="time" :class="variant === 'bx' ? 'bx-input min-h-[44px]' : 'input min-h-[44px] !w-auto'" :aria-label="`时段${index + 1}结束`" :disabled="busy" />
          </div>
          <button
            type="button"
            :class="variant === 'bx' ? 'bx-btn bx-btn-ghost min-h-[44px]' : 'min-h-[44px] px-2 text-sm text-danger'"
            :disabled="busy"
            @click="hours.splice(index, 1)"
          >删除</button>
        </div>
        <div class="mt-3 flex flex-wrap gap-2">
          <button type="button" :class="variant === 'bx' ? 'bx-btn bx-btn-ghost bx-btn-sm min-h-[44px]' : 'btn-secondary min-h-[44px]'" :disabled="busy || hours.length >= 14" @click="hours.push({ weekday: 0, start: '09:00', end: '18:00' })">添加时段</button>
          <button type="button" :class="variant === 'bx' ? 'bx-btn bx-btn-primary bx-btn-sm min-h-[44px]' : 'btn-primary min-h-[44px]'" :disabled="busy" @click="saveHours">保存时段</button>
        </div>
      </details>
    </template>
    <p v-else-if="!error" :class="variant === 'bx' ? 'text-sm bx-muted' : 'text-sm text-ink-3'">正在读取接单设置…</p>
    <p v-if="message" class="text-sm text-success" role="status">{{ message }}</p>
    <p v-if="error" class="text-sm text-danger" role="alert">{{ error }} <button type="button" class="underline" @click="load(true)">重试</button></p>
  </section>
</template>
