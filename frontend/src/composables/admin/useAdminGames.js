import { computed, ref } from 'vue'
import { GAME_CATEGORY_META, GAME_PLATFORM_META } from '@/utils/gameCatalog'

/** Game filters, selections, logos, service templates and CRUD forms. */
export function useAdminGames(context) {
  const { gamesStore } = context

  const loadingGames = computed(() => gamesStore.adminLoading)

  // ── 游戏管理（GET/POST/PUT/DELETE /admin/games，全量含未上架）──

  const gameStatusFilter = ref('')

  const gameModal = ref(null)

  const gameDeleteModal = ref(null)

  const selectedGameIds = ref([])

  const logoInputs = ref({})

  const gameStatusOptions = [
    { value: '', label: '全部状态' },
    { value: 'active', label: '已上架' },
    { value: 'inactive', label: '未上架' },
  ]

  const gameCategoryOptions = GAME_CATEGORY_META.map((meta) => ({ value: meta.value, label: meta.label }))

  const gamePlatformOptions = Object.entries(GAME_PLATFORM_META).map(([value, meta]) => ({ value, label: meta.label }))

  async function fetchGamesWithFilter(page = 1) {
    await gamesStore.fetchAdminGames({
      page,
      pageSize: 200,
      isActive:
        gameStatusFilter.value === 'active'
          ? true
          : gameStatusFilter.value === 'inactive'
            ? false
            : undefined,
    })
  }

  function handleGamePageChange(page) {
    const pagination = gamesStore.adminPagination
    if (page < 1 || page > pagination.pages || page === pagination.page) {
      return
    }
    fetchGamesWithFilter(page)
  }

  // 新建游戏默认模板：按分类推导（后端 GameCreate 必填 service_template）
  function buildDefaultServiceTemplate(category) {
    const hasRankSystem = ['MOBA', 'FPS', 'RACING', 'CARD'].includes(category)
    return {
      service_types: ['代练上分', '陪玩', '教学'],
      has_rank_system: hasRankSystem,
      rank_tiers: hasRankSystem ? ['青铜', '白银', '黄金', '铂金', '钻石', '大师', '王者'] : [],
      servers: [],
      roles: [],
      custom_fields: [],
    }
  }

  function toggleGameSelection(id) {
    selectedGameIds.value = selectedGameIds.value.includes(id) ? selectedGameIds.value.filter((item) => item !== id) : [...selectedGameIds.value, id]
  }

  function toggleAllGames() {
    selectedGameIds.value = selectedGameIds.value.length === gamesStore.adminGames.length ? [] : gamesStore.adminGames.map((game) => game.id)
  }

  async function bulkGameAction(action) {
    const result = await gamesStore.bulkAction(action, selectedGameIds.value)
    if (result.success) {
      context.message.value = { type: 'success', text: action === 'delete' ? '游戏已批量删除' : action === 'activate' ? '游戏已批量上架' : '游戏已批量下架' }
      selectedGameIds.value = []
    } else context.message.value = { type: 'error', text: context.formatApiError(result.error) || '批量操作失败' }
  }

  function handleLogoChange(gameId, event) {
    const file = event.target.files?.[0]
    if (!file) return
    context.submittingKey.value = `logo-${gameId}`
    gamesStore.uploadLogo(gameId, file).then((result) => {
      context.message.value = result.success ? { type: 'success', text: 'Logo 已更新' } : { type: 'error', text: result.error || 'Logo 上传失败' }
      context.submittingKey.value = ''
      event.target.value = ''
    })
  }

  function openGameCreateModal() {
    gameModal.value = {
      mode: 'create',
      id: null,
      name: '',
      english_name: '',
      category: 'MOBA',
      platform: 'MOBILE',
      sort_order: gamesStore.adminPagination.total,
      description: '',
      logo: null,
      error: '',
      submitting: false,
    }
  }

  function openGameEditModal(game) {
    gameModal.value = {
      mode: 'edit',
      id: game.id,
      name: game.name || '',
      english_name: game.english_name || '',
      category: game.category,
      platform: game.platform,
      sort_order: game.sort_order ?? 0,
      error: '',
      submitting: false,
    }
  }

  function closeGameModal() {
    gameModal.value = null
  }

  async function submitGameModal() {
    const state = gameModal.value
    if (!state) return
    state.error = ''

    if (!state.name.trim()) {
      state.error = '请填写游戏名称'
      return
    }

    state.submitting = true

    if (state.mode === 'create') {
      const result = await gamesStore.createGame({
        name: state.name.trim(),
        english_name: state.english_name.trim() || null,
        category: state.category,
        platform: state.platform,
        sort_order: Number(state.sort_order) || 0,
        description: state.description.trim() || null,
        service_template: buildDefaultServiceTemplate(state.category),
      })
      state.submitting = false
      if (!result.success) {
        state.error = context.formatApiError(result.error) || '创建失败'
        return
      }
      if (state.logo) {
        const logoResult = await gamesStore.uploadLogo(result.data.id, state.logo)
        if (!logoResult.success) {
          state.error = `游戏已创建，但 Logo 上传失败：${logoResult.error || '请稍后重试'}`
          state.submitting = false
          return
        }
      }
      context.message.value = { type: 'success', text: `已创建「${result.data.name}」（默认下架，需手动上架）` }
      closeGameModal()
      return
    }

    const result = await gamesStore.updateGame(state.id, {
      name: state.name.trim(),
      sort_order: Number(state.sort_order) || 0,
    })
    state.submitting = false
    if (!result.success) {
      state.error = context.formatApiError(result.error) || '保存失败'
      return
    }
    context.message.value = { type: 'success', text: `已更新「${result.data.name}」` }
    closeGameModal()
  }

  function openGameDeleteModal(game) {
    gameDeleteModal.value = {
      id: game.id,
      name: game.name,
      error: '',
      submitting: false,
    }
  }

  function closeGameDeleteModal() {
    gameDeleteModal.value = null
  }

  async function confirmDeleteGame() {
    const state = gameDeleteModal.value
    if (!state) return
    state.submitting = true
    const result = await gamesStore.deleteGame(state.id)
    state.submitting = false
    if (!result.success) {
      state.error = context.formatApiError(result.error) || '删除失败'
      return
    }
    context.message.value = { type: 'success', text: `已删除「${state.name}」` }
    closeGameDeleteModal()
  }

  async function toggleGameStatus(game) {
    context.submittingKey.value = `game-${game.id}`
    const result = await gamesStore.updateGame(game.id, { is_active: !game.is_active })
    if (result.success) {
      context.message.value = { type: 'success', text: game.is_active ? '已下架' : '已上架' }
    } else {
      context.message.value = { type: 'error', text: context.formatApiError(result.error) || '操作失败' }
    }
    context.submittingKey.value = ''
  }

  return {
    loadingGames,
    gameStatusFilter,
    gameModal,
    gameDeleteModal,
    selectedGameIds,
    logoInputs,
    gameStatusOptions,
    gameCategoryOptions,
    gamePlatformOptions,
    fetchGamesWithFilter,
    handleGamePageChange,
    buildDefaultServiceTemplate,
    toggleGameSelection,
    toggleAllGames,
    bulkGameAction,
    handleLogoChange,
    openGameCreateModal,
    openGameEditModal,
    closeGameModal,
    submitGameModal,
    openGameDeleteModal,
    closeGameDeleteModal,
    confirmDeleteGame,
    toggleGameStatus
  }
}
