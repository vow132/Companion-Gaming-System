<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { CornerDownLeft, Search, X } from 'lucide-vue-next'
import AdminIcon from '@/components/admin/AdminIcon.vue'
import { flattenAdminModules } from '@/components/admin/adminModules'

const props = defineProps({
  open: { type: Boolean, default: false },
  groups: { type: Array, default: () => [] },
  todos: { type: Object, default: () => ({}) },
})

const emit = defineEmits(['close', 'select', 'toggle'])

const query = ref('')
const activeIndex = ref(0)
const inputRef = ref(null)

const allItems = computed(() => flattenAdminModules(props.groups))

const filteredItems = computed(() => {
  const q = query.value.trim().toLowerCase()
  if (!q) return allItems.value
  return allItems.value.filter((entry) => {
    const haystack = [
      entry.label,
      entry.parentLabel,
      entry.groupLabel,
      entry.key,
      ...(entry.keywords || []),
    ]
      .join(' ')
      .toLowerCase()
    return haystack.includes(q)
  })
})

watch(query, () => {
  activeIndex.value = 0
})

watch(
  () => props.open,
  async (isOpen) => {
    if (isOpen) {
      query.value = ''
      activeIndex.value = 0
      await nextTick()
      inputRef.value?.focus()
    }
  },
)

function choose(entry) {
  if (!entry) return
  emit('select', entry.key)
  emit('close')
}

function handleKeydown(event) {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
    event.preventDefault()
    emit('toggle')
    return
  }
  if (!props.open) return
  if (event.key === 'Escape') {
    event.preventDefault()
    emit('close')
  } else if (event.key === 'ArrowDown') {
    event.preventDefault()
    if (filteredItems.value.length) {
      activeIndex.value = (activeIndex.value + 1) % filteredItems.value.length
    }
  } else if (event.key === 'ArrowUp') {
    event.preventDefault()
    if (filteredItems.value.length) {
      activeIndex.value = (activeIndex.value - 1 + filteredItems.value.length) % filteredItems.value.length
    }
  } else if (event.key === 'Enter') {
    event.preventDefault()
    choose(filteredItems.value[activeIndex.value])
  }
}

onMounted(() => {
  if (typeof window !== 'undefined') {
    window.addEventListener('keydown', handleKeydown)
  }
})

onBeforeUnmount(() => {
  if (typeof window !== 'undefined') {
    window.removeEventListener('keydown', handleKeydown)
  }
})
</script>

<template>
  <div v-if="open" class="modal-scrim z-[115] items-start pt-[12vh] p-4">
    <div class="absolute inset-0" aria-hidden="true" @click="emit('close')"></div>

    <div
      class="relative z-10 w-full max-w-xl overflow-hidden rounded-[16px] border border-line-1 bg-surface shadow-pop"
      role="dialog"
      aria-modal="true"
      aria-label="管理台快捷跳转"
    >
      <div class="flex items-center gap-3 border-b border-line-1 px-4 py-3">
        <Search :size="16" class="shrink-0 text-ink-3" aria-hidden="true" />
        <input
          ref="inputRef"
          v-model="query"
          type="text"
          class="w-full bg-transparent text-sm text-ink-1 placeholder:text-ink-3 focus:outline-none"
          placeholder="搜索后台模块、功能或关键词（如：提现、风控、备份）…"
          aria-label="搜索后台模块"
        />
        <button
          v-if="query"
          type="button"
          class="flex h-6 w-6 shrink-0 items-center justify-center rounded-md text-ink-3 transition-colors hover:bg-surface-2 hover:text-ink-1"
          aria-label="清空搜索"
          @click="query = ''; inputRef?.focus()"
        >
          <X :size="14" aria-hidden="true" />
        </button>
        <kbd class="admin-kbd shrink-0">ESC</kbd>
      </div>

      <ul v-if="filteredItems.length" class="max-h-[52vh] overflow-y-auto p-2" role="listbox">
        <li v-for="(entry, index) in filteredItems" :key="entry.key">
          <button
            type="button"
            role="option"
            :aria-selected="index === activeIndex"
            class="flex w-full items-center gap-3 rounded-[10px] px-3 py-2.5 text-left transition-colors"
            :class="index === activeIndex ? 'bg-primary-soft text-primary' : 'text-ink-1 hover:bg-surface-2'"
            @mouseenter="activeIndex = index"
            @click="choose(entry)"
          >
            <span
              class="flex h-8 w-8 shrink-0 items-center justify-center rounded-[8px] border border-line-1"
              :class="index === activeIndex ? 'bg-surface text-primary' : 'bg-surface-2 text-ink-2'"
            >
              <AdminIcon :name="entry.icon" :size="15" />
            </span>
            <span class="min-w-0 flex-1">
              <span class="block truncate text-sm font-medium">{{ entry.label }}</span>
              <span class="block truncate text-xs text-ink-3">
                {{ entry.groupLabel }}<template v-if="entry.parentLabel"> / {{ entry.parentLabel }}</template>
              </span>
            </span>
            <span v-if="todos[entry.key]" class="admin-badge-count">{{ todos[entry.key] }}</span>
            <CornerDownLeft v-if="index === activeIndex" :size="14" class="shrink-0 opacity-70" aria-hidden="true" />
          </button>
        </li>
      </ul>

      <div v-else class="px-4 py-10 text-center text-sm text-ink-3">
        未找到匹配「{{ query }}」的后台模块
      </div>

      <div class="flex items-center justify-between border-t border-line-1 bg-surface-2 px-4 py-2 text-[11px] text-ink-3">
        <span>↑ ↓ 选择 · Enter 跳转</span>
        <span>共 {{ filteredItems.length }} 项</span>
      </div>
    </div>
  </div>
</template>
