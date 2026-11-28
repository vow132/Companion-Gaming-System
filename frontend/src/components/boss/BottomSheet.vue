<script setup>
/** 底部弹层：手机从底部滑出，桌面居中显示。Esc / 点遮罩关闭。 */
import { onBeforeUnmount, watch } from 'vue'

import BxIcon from '@/components/boss/BxIcon.vue'

const props = defineProps({
  open: { type: Boolean, default: false },
  title: { type: String, default: '' },
})
const emit = defineEmits(['close'])

function onKey(event) {
  if (event.key === 'Escape') emit('close')
}
watch(
  () => props.open,
  (open) => {
    document.body.style.overflow = open ? 'hidden' : ''
    if (open) window.addEventListener('keydown', onKey)
    else window.removeEventListener('keydown', onKey)
  },
)
onBeforeUnmount(() => {
  document.body.style.overflow = ''
  window.removeEventListener('keydown', onKey)
})
</script>

<template>
  <teleport to="body">
    <transition name="sheet">
      <div v-if="open" class="bx sheet-root" role="dialog" aria-modal="true" :aria-label="title">
        <div class="sheet-scrim" @click="emit('close')" />
        <div class="sheet-panel">
          <div class="mx-auto mb-2 h-1 w-10 rounded-full md:hidden" style="background: var(--bx-line-strong)" />
          <header v-if="title" class="flex items-center justify-between pb-3">
            <h2 class="text-lg font-semibold">{{ title }}</h2>
            <button type="button" class="sheet-close" aria-label="关闭" @click="emit('close')">
              <BxIcon name="close" :size="18" />
            </button>
          </header>
          <div class="sheet-body">
            <slot />
          </div>
          <footer v-if="$slots.footer" class="pt-4">
            <slot name="footer" />
          </footer>
        </div>
      </div>
    </transition>
  </teleport>
</template>

<style scoped>
.sheet-root {
  position: fixed;
  inset: 0;
  z-index: 70;
  display: flex;
  align-items: flex-end;
  justify-content: center;
  min-height: 0;
  background: transparent;
}
.sheet-scrim { position: absolute; inset: 0; background: rgba(5, 5, 6, 0.55); backdrop-filter: blur(4px); }
.sheet-panel {
  position: relative;
  width: 100%;
  max-height: 88vh;
  display: flex;
  flex-direction: column;
  padding: 12px 20px calc(20px + env(safe-area-inset-bottom));
  border-radius: 28px 28px 0 0;
  background: var(--bx-raised);
  border: 1px solid var(--bx-line);
  box-shadow: var(--bx-shadow-pop);
}
.sheet-body { overflow-y: auto; }
.sheet-close {
  display: inline-flex;
  height: 36px;
  width: 36px;
  align-items: center;
  justify-content: center;
  border-radius: 999px;
  color: var(--bx-ink-2);
  background: var(--bx-surface-2);
}
@media (min-width: 768px) {
  .sheet-root { align-items: center; }
  .sheet-panel { max-width: 520px; border-radius: 28px; padding: 24px 28px 28px; }
}
.sheet-enter-active, .sheet-leave-active { transition: opacity 0.3s ease; }
.sheet-enter-active .sheet-panel, .sheet-leave-active .sheet-panel { transition: transform 0.45s var(--bx-ease); }
.sheet-enter-from, .sheet-leave-to { opacity: 0; }
.sheet-enter-from .sheet-panel, .sheet-leave-to .sheet-panel { transform: translateY(40px); }
</style>
