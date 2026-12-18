<script setup>
import { computed, ref } from 'vue'

const props = defineProps({
  modelValue: { type: String, default: '' },
  label: { type: String, default: '' },
  placeholder: { type: String, default: '输入后按回车或点击添加' },
  maxItems: { type: Number, default: 20 },
  maxItemLength: { type: Number, default: 40 },
  disabled: { type: Boolean, default: false },
  required: { type: Boolean, default: false },
  variant: { type: String, default: 'bx' },
})

const emit = defineEmits(['update:modelValue'])

const draft = ref('')
const hint = ref('')

const tags = computed(() => {
  const seen = new Set()
  const result = []
  for (const raw of String(props.modelValue || '').split(/[，,]/)) {
    const trimmed = raw.trim()
    if (trimmed && !seen.has(trimmed)) {
      seen.add(trimmed)
      result.push(trimmed)
    }
  }
  return result
})

function emitTags(next) {
  emit('update:modelValue', next.join('，'))
}

function addFromText(rawText) {
  if (props.disabled) return
  hint.value = ''
  const parts = String(rawText || '').split(/[，,]/).map(item => item.trim()).filter(Boolean)
  if (!parts.length) {
    draft.value = ''
    return
  }
  const next = [...tags.value]
  let skippedDuplicate = false
  for (const part of parts) {
    if (Array.from(part).length > props.maxItemLength) {
      hint.value = `单项不超过 ${props.maxItemLength} 字`
      return
    }
    if (next.includes(part)) {
      skippedDuplicate = true
      continue
    }
    if (next.length >= props.maxItems) {
      hint.value = `最多添加 ${props.maxItems} 项`
      return
    }
    next.push(part)
  }
  if (next.length !== tags.value.length) {
    emitTags(next)
  } else if (skippedDuplicate) {
    hint.value = '该标签已存在'
  }
  draft.value = ''
}

function onKeydown(event) {
  if (event.isComposing || event.keyCode === 229) return
  if (event.key === 'Enter' || event.key === ',' || event.key === '，') {
    event.preventDefault()
    addFromText(draft.value)
  } else if (event.key === 'Backspace' && !draft.value && tags.value.length) {
    removeTag(tags.value.length - 1)
  }
}

function onBlur() {
  if (draft.value.trim()) addFromText(draft.value)
}

function removeTag(index) {
  if (props.disabled) return
  hint.value = ''
  const next = tags.value.filter((_, idx) => idx !== index)
  emitTags(next)
}

defineExpose({ tags, draft, hint, addFromText, removeTag, onKeydown })
</script>

<template>
  <div class="space-y-2">
    <div v-if="label" class="flex items-center justify-between gap-2">
      <span :class="variant === 'bx' ? 'bx-field-label !mb-0' : 'text-sm font-medium text-ink-1'">{{ label }}</span>
      <span :class="variant === 'bx' ? 'bx-num text-xs bx-faint' : 'tabular-nums text-xs text-ink-3'">{{ tags.length }}/{{ maxItems }}</span>
    </div>

    <div v-if="tags.length" class="flex flex-wrap gap-2">
      <span
        v-for="(tag, index) in tags"
        :key="tag"
        :class="variant === 'bx'
          ? 'inline-flex max-w-full items-center gap-1.5 rounded-full border bx-hairline bg-[var(--bx-surface-2)] py-1 pl-3 pr-1.5 text-sm text-[var(--bx-ink)]'
          : 'inline-flex max-w-full items-center gap-1.5 rounded-full border border-line-1 bg-surface-3 py-1 pl-3 pr-1.5 text-sm text-ink-1'"
      >
        <span class="break-words">{{ tag }}</span>
        <button
          type="button"
          :disabled="disabled"
          :aria-label="`移除 ${tag}`"
          :class="variant === 'bx'
            ? 'inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs bx-muted transition hover:bg-[var(--bx-line)] hover:text-[var(--bx-ink)]'
            : 'inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs text-ink-2 transition hover:bg-line-1 hover:text-ink-1'"
          @click="removeTag(index)"
        >
          ×
        </button>
      </span>
    </div>

    <div class="flex gap-2">
      <input
        v-model="draft"
        type="text"
        :disabled="disabled || tags.length >= maxItems"
        :required="required && tags.length === 0"
        :maxlength="maxItemLength * 2"
        :placeholder="tags.length >= maxItems ? `已达 ${maxItems} 项上限` : placeholder"
        :aria-label="label || '添加标签'"
        :class="variant === 'bx' ? 'bx-input min-h-[44px] flex-1' : 'input min-h-[44px] flex-1'"
        @keydown="onKeydown"
        @blur="onBlur"
      />
      <button
        type="button"
        :disabled="disabled || !draft.trim() || tags.length >= maxItems"
        :class="variant === 'bx' ? 'bx-btn bx-btn-ghost shrink-0' : 'btn-secondary shrink-0 min-h-[44px]'"
        @click="addFromText(draft)"
      >
        添加
      </button>
    </div>

    <p v-if="hint" role="status" :class="variant === 'bx' ? 'text-xs text-[var(--bx-danger)]' : 'text-xs text-danger'">{{ hint }}</p>
  </div>
</template>
