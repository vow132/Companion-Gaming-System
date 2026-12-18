<script setup>
import { ref } from 'vue'
import { clearOrderMemory, setOrderMemoryEnabled } from '@/utils/orderMemory'

const props = defineProps({ userId: { type: [Number, String], required: true }, modelValue: { type: Boolean, default: false } })
const emit = defineEmits(['update:modelValue', 'cleared'])
const feedback = ref('')
function toggle(event) {
  const enabled = event.target.checked
  const saved = setOrderMemoryEnabled(props.userId, enabled)
  emit('update:modelValue', enabled && saved)
  feedback.value = saved ? (enabled ? '成功下单后会记住常用字段' : '已关闭并清除本机记忆') : '浏览器未允许本机存储，你仍可正常下单'
  if (!enabled && saved) emit('cleared')
}
function clear() {
  const saved = clearOrderMemory(props.userId)
  emit('update:modelValue', false)
  if (saved) emit('cleared')
  feedback.value = saved ? '已清除本机记忆' : '浏览器未允许访问本机存储'
}
</script>

<template>
  <div class="mt-4 space-y-2 border-t border-current/10 pt-3">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <label class="flex items-center gap-2 text-sm">
        <input type="checkbox" :checked="modelValue" @change="toggle" />
        记住常用开单信息（仅本机）
      </label>
      <button type="button" class="text-xs underline underline-offset-4" @click="clear">清除记忆</button>
    </div>
    <p class="text-xs opacity-70">仅保存游戏、服务类型、老板 ID 和区服；账号密码、图片和支付信息不会记忆。</p>
    <p v-if="feedback" class="text-xs" role="status">{{ feedback }}</p>
  </div>
</template>
