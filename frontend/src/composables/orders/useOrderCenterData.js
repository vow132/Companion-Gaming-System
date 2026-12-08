import { computed } from 'vue'

/** Claims/published request context, cached state and empty-state presentation. */
export function useOrderCenterData(context) {
  const { authStore, siteStore, ordersStore, chatStore } = context

  const isAuthenticated = computed(() => authStore.isAuthenticated)

  // 发单门禁：没有权限时隐藏所有跳转 /orders/create 的入口，改为申请/联系管理员引导。
  const canPublish = computed(() => authStore.canPublish)

  const canManageFunds = computed(() => !authStore.isAdmin || ['SUPER_ADMIN', 'FINANCE'].includes(authStore.user?.admin_role || 'OPERATOR'))

  const publishApplyEnabled = computed(() => siteStore.settings.publish_permission_apply_enabled !== false)

  const orders = computed(() => ordersStore.orders)

  const myClaims = computed(() => ordersStore.myClaims)

  const claimsLoading = computed(() => ordersStore.myClaimsLoading)

  const claimsError = computed(() => ordersStore.myClaimsError)

  const hasClaimsCache = computed(() => ordersStore.hasMyClaimsCache(
    context.claimStatus.value || undefined,
    claimsPagination.value.page || 1,
    20,
    context.claimSearch.value.trim(),
    context.claimBossContact.value.trim(),
  ))

  const claimsPagination = computed(() => ordersStore.myClaimsPagination)

  const loading = computed(() => ordersStore.loading)

  const pagination = computed(() => ordersStore.pagination)

  const publishedCacheFilters = computed(() => ({
    gameName: '',
    q: context.searchGame.value.trim(),
    status: context.selectedStatus.value,
    bossContact: context.searchBossContact.value.trim(),
  }))

  const hasPublishedOrders = computed(() => ordersStore.hasOrdersForContext('minePublished', {
    filters: publishedCacheFilters.value,
  }))

  const error = computed(() => ordersStore.error)

  // 我的派单列表由服务端 mine_published=true 保证仅包含当前用户发布的订单
  const publishedOrders = computed(() => orders.value)

  const unreadMap = computed(() => {
    return chatStore.conversations.reduce((result, conversation) => {
      const orderId = Number(conversation.order?.id || conversation.order_id || 0)
      if (!orderId) {
        return result
      }
      result[orderId] = Number(result[orderId] || 0) + Number(conversation.unread_count || 0)
      return result
    }, {})
  })

  const claimStatusOptions = [
    { value: '', label: '全部状态' },
    { value: 'CLAIMED', label: '进行中' },
    { value: 'CANCELLING', label: '申请取消中' },
    { value: 'DELIVERED', label: '待确认' },
    { value: 'SETTLED', label: '已结算' },
    { value: 'AFTER_SALE', label: '售后中' },
    { value: 'CANCELLED', label: '已取消' },
    { value: 'DISPUTED', label: '争议中' },
  ]

  const displayedClaims = myClaims

  // 空状态文案：有筛选条件（状态/搜索/老板ID）时说明「没有符合条件的」，避免误报
  // 「还没接过单 / 还没有派过单」。（老板 2026-10-18：筛「售后中」0 条时会被误读成没数据）
  const hasClaimFilters = computed(() =>
    Boolean(context.claimStatus.value || context.claimSearch.value.trim() || context.claimBossContact.value.trim()),
  )

  const claimsEmptyTitle = computed(() =>
    hasClaimFilters.value ? '没有符合条件的接单' : '还没接过单',
  )

  const claimsEmptyCopy = computed(() => {
    if (hasClaimFilters.value) {
      return context.claimStatus.value === 'AFTER_SALE'
        ? '暂无售后中的订单；有订单被发起售后时会出现在这里。'
        : '换个关键词或状态试试。'
    }
    // 无筛选且接单权限未开通：不要引导去大厅白跑一趟
    if (authStore.canAccept === false) {
      return '接单权限未开通，请联系管理员开通后再来接单。'
    }
    return '去大厅看看，有合适的单子直接接。'
  })

  const hasPublishedFilters = computed(() =>
    Boolean(context.selectedStatus.value || context.searchGame.value.trim() || context.searchBossContact.value.trim()),
  )

  const publishedEmptyTitle = computed(() =>
    hasPublishedFilters.value ? '没有符合条件的订单' : '还没有派过单',
  )

  const publishedEmptyCopy = computed(() => {
    if (hasPublishedFilters.value) {
      return context.selectedStatus.value === 'AFTER_SALE'
        ? '暂无售后中的订单；有订单被发起售后时会出现在这里。'
        : '换个关键词或状态试试。'
    }
    if (!authStore.canPublish) {
      return publishApplyEnabled.value
        ? '你还没有发单权限，可在上方「申请发单权限」提交申请。'
        : '你还没有发单权限，请联系管理员开通。'
    }
    return '点右上角「发布订单」，把需求挂到大厅让打手接。'
  })

  async function fetchOrders() {
    ordersStore.setOrdersContext('minePublished', {
      filters: publishedCacheFilters.value,
    })
    ordersStore.setFilters({
      // 订单号、游戏、标题、需求统一走 q，保证老板侧也能按订单主编号查到同一条记录。
      gameName: '',
      q: context.searchGame.value.trim(),
      status: context.selectedStatus.value,
      bossContact: context.searchBossContact.value.trim(),
    })
    // slim：列表卡片只用到 title/intro/ai_tags/首图，大字段（description/notes/
    // 凭证等）详情页单独拿；跨境链路下响应体小一个量级，详情页不受影响。
    await ordersStore.refreshOrdersContext('minePublished', {
      slim: true,
      filters: publishedCacheFilters.value,
    })
  }

  async function fetchClaims(page = 1) {
    const serverStatus = context.claimStatus.value || undefined
    await ordersStore.fetchMyClaims(serverStatus, page, 20, context.claimSearch.value.trim(), context.claimBossContact.value.trim())
  }

  return {
    isAuthenticated,
    canPublish,
    canManageFunds,
    publishApplyEnabled,
    orders,
    myClaims,
    claimsLoading,
    claimsError,
    hasClaimsCache,
    claimsPagination,
    loading,
    pagination,
    publishedCacheFilters,
    hasPublishedOrders,
    error,
    publishedOrders,
    unreadMap,
    claimStatusOptions,
    displayedClaims,
    hasClaimFilters,
    claimsEmptyTitle,
    claimsEmptyCopy,
    hasPublishedFilters,
    publishedEmptyTitle,
    publishedEmptyCopy,
    fetchOrders,
    fetchClaims
  }
}
