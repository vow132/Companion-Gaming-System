<script setup>
defineProps({
  title: { type: String, default: '这里还没有内容' },
  hint: { type: String, default: '' },
})
</script>

<template>
  <div class="flex flex-col items-center justify-center px-6 py-16 text-center">
    <div class="empty-orb" aria-hidden="true" />
    <p class="mt-6 bx-display text-2xl">{{ title }}</p>
    <p v-if="hint" class="mt-2 max-w-xs text-sm bx-muted">{{ hint }}</p>
    <div v-if="$slots.default" class="mt-6"><slot /></div>
  </div>
</template>

<style scoped>
.empty-orb {
  width: 72px;
  height: 72px;
  border-radius: 999px;
  background:
    radial-gradient(circle at 30% 30%, rgb(var(--bx-accent-rgb) / 0.55), transparent 60%),
    radial-gradient(circle at 70% 70%, rgba(106, 111, 240, 0.45), transparent 60%),
    var(--bx-surface-2);
  box-shadow: inset 0 0 0 1px var(--bx-line-strong);
  filter: saturate(1.1);
}
</style>
