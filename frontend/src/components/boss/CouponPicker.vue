<script setup>
/**
 * 下单选券（GET /marketing/checkout-coupons?scope=&total=）。
 *
 * - 自动选中最划算的可用券；用户手动选「不使用」后不再自动选。
 * - 金额变化时重新拉取：选中的券不再可用就换成当前最优（或清空）。
 * - v-model 为选中的券对象（含 id、discount），未选为 null。
 * 自带 .bx 作用域变量的弹层（BottomSheet），老板端 / 工作台外壳都能用。
 */
import { computed, onBeforeUnmount, ref, watch } from 'vue'

import BottomSheet from '@/components/boss/BottomSheet.vue'
import api from '@/utils/api'

const props = defineProps({
  scope: { type: String, required: true },
  total: { type: Number, default: 0 },
  modelValue: { type: Object, default: null },
  disabled: { type: Boolean, default: false },
})
const emit = defineEmits(['update:modelValue', 'ready'])
const status = ref('loading')

const items = ref([])
const open = ref(false)
const optedOut = ref(false)
let timer = null
let seq = 0

const usable = computed(() => items.value.filter((item) => item.usable))
const selected = computed(() => props.modelValue)

function yuan(value) {
  const n = Number(value || 0)
  return Number.isInteger(n) ? String(n) : n.toFixed(2)
}

async function load(current) {
  const total = Number(props.total)
  if (!Number.isFinite(total) || total <= 0) {
    items.value = []
    if (selected.value) emit('update:modelValue', null)
    status.value = 'ready'
    emit('ready', true)
    return
  }
  try {
    const res = await api.get('/marketing/checkout-coupons', { params: { scope: props.scope, total } })
    if (current !== seq) return
    items.value = res.data || []
  } catch {
    if (current !== seq) return
    status.value = 'failed'
    emit('ready', optedOut.value)
    return
  }
  const still = selected.value && items.value.find((item) => item.id === selected.value.id && item.usable)
  if (still) {
    emit('update:modelValue', still)
  } else if (!optedOut.value && usable.value.length) {
    emit('update:modelValue', usable.value[0])
  } else if (selected.value) {
    emit('update:modelValue', null)
  }
  status.value = 'ready'
  emit('ready', true)
}

function scheduleLoad(immediate = false) {
  clearTimeout(timer)
  const current = ++seq
  status.value = 'loading'
  emit('ready', optedOut.value)
  if (immediate) load(current)
  else timer = setTimeout(() => load(current), 300)
}

watch(() => [props.total, props.scope], () => scheduleLoad(), { immediate: true, flush: 'sync' })
onBeforeUnmount(() => { clearTimeout(timer); seq += 1 })

function choose(item) {
  optedOut.value = false
  emit('update:modelValue', item)
  open.value = false
}

function clear() {
  optedOut.value = true
  emit('update:modelValue', null)
  emit('ready', true)
  open.value = false
}
</script>

<template>
  <div class="coupon-row">
    <span class="coupon-row__label">优惠券</span>
    <div v-if="status === 'failed'" class="text-right text-sm" role="status">
      <p>{{ optedOut ? '本单不使用优惠券' : '暂时无法核对可用优惠券' }}</p>
      <button type="button" class="underline" @click="scheduleLoad(true)">重新核对优惠券</button>
      <button v-if="!optedOut" type="button" class="ml-3 underline" @click="clear">本单不用券</button>
    </div>
    <span v-else-if="status === 'loading'" class="text-sm bx-muted" role="status">正在核对优惠券…</span>
    <button
      v-else
      type="button"
      class="coupon-row__value"
      :disabled="disabled || !items.length"
      :aria-label="selected ? `已选优惠券 ${selected.name}，点击更换` : '选择优惠券'"
      data-testid="coupon-picker"
      @click="open = true"
    >
      <template v-if="selected">
        <span class="coupon-row__discount">-¥{{ yuan(selected.discount) }}</span>
        <span class="truncate">{{ selected.name }}</span>
      </template>
      <template v-else-if="usable.length">{{ usable.length }} 张可用</template>
      <template v-else-if="items.length">暂无可用（{{ items.length }} 张不满足条件）</template>
      <template v-else>暂无可用</template>
      <span v-if="items.length" aria-hidden="true">›</span>
    </button>

    <BottomSheet :open="open" title="选择优惠券" @close="open = false">
      <ul class="space-y-2">
        <li v-for="item in items" :key="item.id">
          <button
            type="button"
            class="coupon-option"
            :class="{ 'coupon-option--active': selected?.id === item.id, 'coupon-option--off': !item.usable }"
            :disabled="!item.usable"
            @click="choose(item)"
          >
            <span class="coupon-option__amount">¥{{ yuan(item.discount_amount) }}</span>
            <span class="min-w-0 flex-1 text-left">
              <span class="block truncate font-semibold">{{ item.name }}</span>
              <span class="block text-xs" style="color: var(--bx-ink-2)">
                {{ Number(item.min_order_amount) > 0 ? `满 ${yuan(item.min_order_amount)} 可用` : '无门槛' }}<template v-if="item.first_order_only"> · 仅限首单</template>
              </span>
              <span v-if="!item.usable" class="block text-xs" style="color: var(--bx-busy)">{{ item.reason }}</span>
            </span>
          </button>
        </li>
      </ul>
      <template #footer>
        <button type="button" class="bx-btn bx-btn-ghost bx-btn-block" @click="clear">不使用优惠券</button>
      </template>
    </BottomSheet>
  </div>
</template>

<style scoped>
.coupon-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  font-size: 14px;
}
.coupon-row__label { color: var(--bx-ink-2, var(--text-2)); flex-shrink: 0; }
.coupon-row__value {
  display: inline-flex;
  min-width: 0;
  align-items: center;
  gap: 6px;
  color: var(--bx-ink, var(--text-1));
}
.coupon-row__value:disabled { color: var(--bx-ink-3, var(--text-3)); cursor: default; }
.coupon-row__discount { font-weight: 600; color: var(--bx-accent, var(--price)); }
.coupon-option {
  display: flex;
  width: 100%;
  align-items: center;
  gap: 12px;
  padding: 12px 14px;
  border-radius: 16px;
  border: 1px solid var(--bx-line);
  background: var(--bx-surface-2);
}
.coupon-option--active { border-color: var(--bx-accent); background: var(--bx-accent-soft); }
.coupon-option--off { opacity: 0.6; }
.coupon-option__amount {
  min-width: 56px;
  font-family: var(--bx-font-display);
  font-size: 26px;
  color: var(--bx-accent);
}
</style>
