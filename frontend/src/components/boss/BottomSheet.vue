<script setup>
/** 底部弹层：手机从底部滑出，桌面居中显示。Esc / 点遮罩关闭。 */
import { nextTick, onBeforeUnmount, ref, watch } from 'vue'

import BxIcon from '@/components/boss/BxIcon.vue'

const props = defineProps({
  open: { type: Boolean, default: false },
  title: { type: String, default: '' },
})
const emit = defineEmits(['close'])

const dialog = ref(null)
let origin
let oldOverflow
const focusable = 'button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), a[href], [tabindex="0"]'

function onKey(event) {
  if (event.key !== 'Tab' || !dialog.value) return
  const controls = [...dialog.value.querySelectorAll(focusable)].filter((el) => el.getClientRects().length)
  if (!controls.length) { event.preventDefault(); dialog.value.focus(); return }
  const first = controls[0], last = controls[controls.length - 1]
  if (event.shiftKey && (document.activeElement === first || document.activeElement === dialog.value)) {
    event.preventDefault()
    last.focus()
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault()
    first.focus()
  }
}

function restore() {
  if (oldOverflow == null) return
  dialog.value?.close()
  document.body.style.overflow = oldOverflow
  oldOverflow = undefined
  if (origin?.isConnected) origin.focus({ preventScroll: true })
  origin = null
}

watch(() => props.open, async (open) => {
  if (!open) { restore(); return }
  origin = document.activeElement
  oldOverflow = document.body.style.overflow
  document.body.style.overflow = 'hidden'
  await nextTick()
  if (props.open && dialog.value && !dialog.value.open) {
    dialog.value.showModal()
    const first = dialog.value.querySelector(focusable) || dialog.value
    first.focus({ preventScroll: true })
  }
}, { immediate: true })
onBeforeUnmount(restore)
</script>

<template>
  <teleport to="body">
    <transition name="sheet">
      <dialog v-if="open" ref="dialog" class="bx sheet-root" :aria-label="title" tabindex="-1" @cancel.prevent="emit('close')" @keydown="onKey">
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
      </dialog>
    </transition>
  </teleport>
</template>

<style scoped>
.sheet-root {
  width: 100%; height: 100%; max-width: none; max-height: none; margin: 0; padding: 0; border: 0; color: inherit;
  position: fixed;
  inset: 0;
  z-index: 70;
  display: flex;
  align-items: flex-end;
  justify-content: center;
  min-height: 0;
  background: transparent;
}
.sheet-root::backdrop { background: transparent; }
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
