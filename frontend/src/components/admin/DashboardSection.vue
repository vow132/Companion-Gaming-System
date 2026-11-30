<script setup>
defineProps({
  status: { type: String, required: true },
  label: { type: String, required: true },
})
defineEmits(['retry'])
</script>

<template>
  <div v-if="status === 'loading'" class="mt-4 skeleton h-20 !rounded-tile" role="status" aria-busy="true">
    <span class="sr-only">正在加载{{ label }}</span>
  </div>
  <div v-else-if="status === 'error'" class="mt-4 flex flex-wrap items-center gap-3" role="status">
    <p class="text-sm text-danger">{{ label }}暂时无法读取</p>
    <button type="button" class="btn-secondary" :aria-label="`重试${label}`" @click="$emit('retry')">重试</button>
  </div>
  <slot v-else />
</template>
