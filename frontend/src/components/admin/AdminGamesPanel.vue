<script>
import { inject } from 'vue'
import { Gamepad2 } from 'lucide-vue-next'

export default { name: 'AdminGamesPanel', components: { Gamepad2 }, setup() { return inject('admin-panel-context') } }
</script>

<template>
<section  class="surface-card p-6 sm:p-8">
      <div class="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
        <div>
          <h2 class="text-2xl font-semibold text-ink-1">游戏管理</h2>
          <p class="mt-2 text-sm text-ink-2">
            全量 {{ gamesStore.adminPagination.total }} 款游戏（含未上架）· 对外游戏专区只展示已上架游戏。
          </p>
        </div>
        <div class="flex flex-wrap items-center gap-3">
          <select v-model="gameStatusFilter" class="input min-w-[140px]" @change="fetchGamesWithFilter">
            <option v-for="option in gameStatusOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
          </select>
          <button v-if="selectedGameIds.length" class="btn-secondary min-h-[44px] !px-4 !py-2" @click="bulkGameAction('activate')">批量上架</button>
          <button v-if="selectedGameIds.length" class="btn-secondary min-h-[44px] !px-4 !py-2" @click="bulkGameAction('deactivate')">批量下架</button>
          <button v-if="selectedGameIds.length" class="btn-danger min-h-[44px] !px-4 !py-2" @click="bulkGameAction('delete')">批量删除</button>
          <button class="btn-primary min-h-[44px] shrink-0 !px-5 !py-2" @click="openGameCreateModal">新建游戏</button>
        </div>
      </div>

      <div v-if="loadingGames" class="mt-6 grid gap-4 xl:grid-cols-2" aria-busy="true">
        <div v-for="n in 6" :key="`game-skeleton-${n}`" class="skeleton h-28 !rounded-card"></div>
      </div>

      <div v-else-if="!gamesStore.adminGames.length" class="empty-state mt-6">
        <div class="empty-state__icon" aria-hidden="true"><Gamepad2 :size="22" class="text-ink-3" /></div>
        <h3 class="empty-state__title">{{ gameStatusFilter ? '该状态下暂无游戏' : '暂无游戏' }}</h3>
        <p class="empty-state__copy">
          {{ gameStatusFilter ? '换个状态筛选试试；也可以新建游戏（默认下架，需手动上架）。' : '点击右上角「新建游戏」创建第一款游戏；新游戏默认下架，需手动上架后才对外展示。' }}
        </p>
      </div>

      <div v-else class="mt-6 grid gap-4 xl:grid-cols-2">
        <article v-for="game in gamesStore.adminGames" :key="game.id" class="catalog-card">
          <div class="mb-3 flex items-center gap-3"><input v-model="selectedGameIds" type="checkbox" :value="game.id" aria-label="选择游戏" /><img v-if="game.logo_url" :src="game.logo_url" class="h-10 w-10 rounded-tile object-cover" alt="" /><span v-else class="flex h-10 w-10 items-center justify-center rounded-tile bg-surface-3 text-ink-2">{{ game.name.slice(0, 1) }}</span></div>
          <div class="flex items-start justify-between gap-4">
            <div class="min-w-0">
              <div class="flex flex-wrap items-center gap-2">
                <h3 class="text-xl font-semibold text-ink-1">{{ game.name }}</h3>
                <span :class="game.is_active ? 'badge-approved' : 'badge-cancelled'">{{ game.is_active ? '已上架' : '未上架' }}</span>
              </div>
              <p class="mt-2 truncate text-sm text-ink-2">
                {{ getGameCategoryMeta(game.category).label }} · {{ getGamePlatformLabel(game.platform) }}<template v-if="game.english_name"> · {{ game.english_name }}</template>
              </p>
              <p v-if="game.description" class="mt-1.5 truncate text-[13px] text-ink-3">{{ game.description }}</p>
            </div>
            <p class="shrink-0 text-sm tabular-nums text-ink-3">排序 {{ game.sort_order }}</p>
          </div>

          <div class="mt-5 flex items-center justify-end gap-2">
            <label class="btn-ghost min-h-[44px] !px-4 !py-2"><input type="file" accept="image/*" class="sr-only" @change="handleLogoChange(game.id, $event)" />{{ submittingKey === `logo-${game.id}` ? '上传中...' : '上传 Logo' }}</label>
            <button
              class="btn-secondary min-h-[44px] !px-4 !py-2"
              :disabled="submittingKey === `game-${game.id}`"
              @click="toggleGameStatus(game)"
            >
              {{ submittingKey === `game-${game.id}` ? '处理中...' : (game.is_active ? '下架' : '上架') }}
            </button>
            <button class="btn-ghost !px-4 !py-2" @click="openGameEditModal(game)">编辑</button>
            <button class="btn-danger !px-4 !py-2" @click="openGameDeleteModal(game)">删除</button>
          </div>
        </article>
      </div>

      <div v-if="gamesStore.adminPagination.pages > 1" class="mt-6 flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <p class="text-sm tabular-nums text-ink-2">
          {{ gamesStore.adminPagination.page }} / {{ gamesStore.adminPagination.pages }} · 共 {{ gamesStore.adminPagination.total }} 款
        </p>
        <div class="flex items-center gap-2">
          <button
            class="btn-secondary !px-4 !py-2"
            :disabled="gamesStore.adminPagination.page <= 1"
            @click="handleGamePageChange(gamesStore.adminPagination.page - 1)"
          >
            上一页
          </button>
          <button
            class="btn-secondary !px-4 !py-2"
            :disabled="gamesStore.adminPagination.page >= gamesStore.adminPagination.pages"
            @click="handleGamePageChange(gamesStore.adminPagination.page + 1)"
          >
            下一页
          </button>
        </div>
      </div>
    </section>
</template>
