<script setup>
import { nextTick, onBeforeUnmount, ref, watch } from 'vue'

import { cancelDialog, dialogState, submitDialog } from '@/utils/dialog'

const inputRef = ref(null)

function handleKeydown(event) {
  if (event.key === 'Escape' && dialogState.open) {
    event.preventDefault()
    event.stopImmediatePropagation()
    cancelDialog()
  }
}

watch(
  () => dialogState.open,
  async (open) => {
    if (typeof window === 'undefined') return
    if (open) {
      window.addEventListener('keydown', handleKeydown)
      await nextTick()
      if (dialogState.mode !== 'confirm') {
        inputRef.value?.focus()
      }
    } else {
      window.removeEventListener('keydown', handleKeydown)
    }
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  if (typeof window !== 'undefined') {
    window.removeEventListener('keydown', handleKeydown)
  }
  if (dialogState.open) {
    cancelDialog()
  }
})
</script>

<template>
  <div v-if="dialogState.open" class="modal-scrim z-[110] p-4">
    <div class="absolute inset-0" aria-hidden="true" @click="cancelDialog"></div>

    <div
      class="modal-card relative z-10 w-full max-w-md p-6"
      role="dialog"
      aria-modal="true"
      aria-labelledby="app-dialog-title"
    >
      <h3 id="app-dialog-title" class="text-xl font-semibold text-ink-1">
        {{ dialogState.title }}
      </h3>
      <p v-if="dialogState.message" class="mt-2 whitespace-pre-line text-sm leading-6 text-ink-2">
        {{ dialogState.message }}
      </p>

      <form class="mt-4 space-y-4" @submit.prevent="submitDialog">
        <div v-if="dialogState.mode !== 'confirm'">
          <input
            ref="inputRef"
            v-model="dialogState.value"
            type="text"
            class="input min-h-[44px]"
            :maxlength="dialogState.maxLength || undefined"
            :placeholder="dialogState.placeholder"
            @input="dialogState.error = ''"
          />
          <p v-if="dialogState.error" class="mt-1.5 text-xs text-danger" role="alert">
            {{ dialogState.error }}
          </p>
        </div>

        <label
          v-if="dialogState.mode === 'prompt-check' && dialogState.checkboxLabel"
          class="flex min-h-[44px] cursor-pointer items-center gap-2.5 rounded-tile border border-line-1 px-3 py-2 text-sm text-ink-1"
        >
          <input v-model="dialogState.checked" type="checkbox" class="h-4 w-4 accent-primary" />
          <span>{{ dialogState.checkboxLabel }}</span>
        </label>

        <div class="flex flex-wrap justify-end gap-2.5 pt-1">
          <button
            type="button"
            class="btn-ghost min-h-[44px] !px-4"
            @click="cancelDialog"
          >
            {{ dialogState.cancelText }}
          </button>
          <button
            type="submit"
            :class="dialogState.tone === 'danger' ? 'btn-danger' : 'btn-primary'"
            class="min-h-[44px] !px-5"
          >
            {{ dialogState.confirmText }}
          </button>
        </div>
      </form>
    </div>
  </div>
</template>
