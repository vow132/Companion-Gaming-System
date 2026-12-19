<script setup>
import { PanelLeftClose, PanelLeftOpen, Search, Shield } from 'lucide-vue-next'
import AdminIcon from '@/components/admin/AdminIcon.vue'

defineProps({
  groups: { type: Array, required: true },
  activeModuleKey: { type: String, default: '' },
  collapsed: { type: Boolean, default: false },
  moduleBadge: { type: Function, required: true },
  roleLabel: { type: String, default: '管理员' },
})

const emit = defineEmits(['select', 'toggle-collapse', 'open-palette'])
</script>

<template>
  <aside
    class="admin-sidebar"
    :aria-label="collapsed ? '管理台导航（已收起）' : '管理台导航'"
  >
    <div
      class="mb-3 flex items-center gap-2 px-1"
      :class="collapsed ? 'flex-col justify-center' : 'justify-between'"
    >
      <div v-if="!collapsed" class="flex min-w-0 items-center gap-2.5">
        <span class="flex h-8 w-8 shrink-0 items-center justify-center rounded-[10px] bg-primary-soft text-primary">
          <Shield :size="16" :stroke-width="1.9" aria-hidden="true" />
        </span>
        <div class="min-w-0">
          <p class="truncate text-sm font-semibold text-ink-1">运营管理台</p>
          <p class="truncate text-[11px] text-ink-3">{{ roleLabel }}</p>
        </div>
      </div>

      <button
        type="button"
        class="flex h-8 w-8 shrink-0 items-center justify-center rounded-[9px] text-ink-2 transition-colors hover:bg-surface-2 hover:text-ink-1"
        :title="collapsed ? '展开侧边栏' : '收起侧边栏'"
        :aria-label="collapsed ? '展开侧边栏' : '收起侧边栏'"
        @click="emit('toggle-collapse')"
      >
        <PanelLeftOpen v-if="collapsed" :size="16" :stroke-width="1.75" aria-hidden="true" />
        <PanelLeftClose v-else :size="16" :stroke-width="1.75" aria-hidden="true" />
      </button>
    </div>

    <button
      type="button"
      class="admin-cmd-trigger mb-2.5 w-full"
      :class="collapsed ? 'justify-center !px-0' : 'justify-between'"
      :title="collapsed ? '快捷跳转 (Ctrl+K)' : undefined"
      aria-label="打开快捷跳转面板"
      @click="emit('open-palette')"
    >
      <span class="flex min-w-0 items-center gap-2">
        <Search :size="14" :stroke-width="1.75" aria-hidden="true" />
        <span v-if="!collapsed" class="truncate">快捷跳转…</span>
      </span>
      <kbd v-if="!collapsed" class="admin-kbd">Ctrl K</kbd>
    </button>

    <nav class="space-y-2.5" aria-label="管理台模块">
      <div
        v-for="(group, gIdx) in groups"
        :key="group.label"
        role="group"
        :aria-label="group.label"
      >
        <p v-if="!collapsed" class="admin-nav-group-label">{{ group.label }}</p>
        <div v-else-if="gIdx > 0" class="mx-2 mb-2 border-t border-line-1" aria-hidden="true"></div>

        <ul class="space-y-0.5">
          <li v-for="item in group.items" :key="item.key">
            <button
              type="button"
              class="admin-nav-item"
              :class="{
                'admin-nav-item--active': activeModuleKey === item.key,
                'admin-nav-item--collapsed': collapsed,
              }"
              :title="collapsed ? item.label : undefined"
              :aria-label="collapsed ? item.label : undefined"
              :aria-current="activeModuleKey === item.key ? 'page' : undefined"
              @click="emit('select', item.key)"
            >
              <AdminIcon :name="item.icon" :size="16" class="shrink-0" />
              <span v-if="!collapsed" class="min-w-0 flex-1 truncate text-left">{{ item.label }}</span>
              <span
                v-if="!collapsed && moduleBadge(item)"
                class="admin-badge-count"
              >
                {{ moduleBadge(item) > 99 ? '99+' : moduleBadge(item) }}
              </span>
              <span
                v-else-if="collapsed && moduleBadge(item)"
                class="absolute right-2 top-1.5 h-2 w-2 rounded-full bg-warning"
                aria-hidden="true"
              ></span>
            </button>
          </li>
        </ul>
      </div>
    </nav>
  </aside>
</template>
