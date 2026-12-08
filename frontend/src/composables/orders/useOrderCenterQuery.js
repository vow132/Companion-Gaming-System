import { nextTick, ref, watch } from 'vue'

/** Remembered tabs, URL restoration, search debounce and pagination navigation. */
export function useOrderCenterQuery(context) {
  const { route, authStore, ordersStore, afterSalesStore, router } = context

  // 双栏：我的接单（claims/mine）/ 我的派单（自己发布的订单）
  // 搜索与 Tab 状态同步进 URL query：从详情页/其他页面返回、刷新、前进后退都能恢复，
  // 否则组件重建即清空搜索，列表闪回全量（老板反馈的"搜索失效回归大厅"）。
  //
  // 老板 2026-10-19：页面要**记住上次打开的 Tab**。URL 只在页面内导航时带 tab，
  // 从导航栏/「返回列表」这类入口进来是没有 query 的，以前一律回落 claims，
  // 想看派单的人每次都得手动再点一下。现在无 query 时读本地存储。
  const ORDER_TAB_STORAGE_KEY = 'gb.orders.lastTab'

  function readRememberedTab() {
    try {
      const saved = localStorage.getItem(ORDER_TAB_STORAGE_KEY)
      return saved === 'claims' || saved === 'published' ? saved : null
    } catch {
      // 隐私模式/存储被禁用：读不到就当没有，退回默认逻辑
      return null
    }
  }

  function rememberTab(tab) {
    if (tab !== 'claims' && tab !== 'published') return
    try {
      localStorage.setItem(ORDER_TAB_STORAGE_KEY, tab)
    } catch {
      // 写不进去不影响功能，只是下次回到默认
    }
  }

  const initialQueryTab = route.query.tab === 'claims' || route.query.tab === 'published'
    ? route.query.tab
    : null

  // 初始优先级的完整链条：URL 显式指定 > 上次记忆 > 默认 claims。
  // rememberedAtMount 要留一份：下面管理员的「默认切派单」逻辑必须知道
  // 「这次是用户自己记得的选择」，不能把它当成从来没选过而强行改掉。
  const rememberedAtMount = initialQueryTab ? null : readRememberedTab()

  const activeTab = ref(authStore.isBooster ? initialQueryTab || rememberedAtMount || 'claims' : 'published')

  let userTouchedTab = false

  const searchGame = ref(String(route.query.game || ''))

  const searchBossContact = ref(String(route.query.boss || ''))

  const selectedStatus = ref(String(route.query.status || ''))

  const claimStatus = ref(String(route.query.claim_status || ''))

  const claimSearch = ref(String(route.query.claim_q || ''))

  const claimBossContact = ref(String(route.query.claim_boss || ''))

  // 管理员默认"我的派单"：整页刷新时用户信息可能晚于挂载到达，用 watch 兜底切换。
  // URL 已指定 tab、用户手动点过 tab、**或上次明确选过 Tab** 时，一律以用户选择为准。
  // - 初始就是管理员（immediate 首次调用，wasAdmin 为 undefined）：只切默认 tab，
  //   首屏数据仍由 onMounted 拉一次，这里再请求会重复。
  // - 身份在挂载前晚到：onMounted 会按最终 published tab 只拉一次。
  // - 身份在挂载后晚到：首屏已按打手身份拉过 claims，这里补拉派单。
  let listMounted = false

  function switchTab(tab) {
    activeTab.value = tab
    userTouchedTab = true
    // 记住用户的选择：下次从导航栏/「返回列表」进（无 tab query）时恢复到这里
    rememberTab(tab)
    if (tab === 'published') {
      ordersStore.setFilters(context.publishedCacheFilters.value)
      ordersStore.setPage(1)
      ordersStore.setOrdersContext('minePublished', {
        filters: context.publishedCacheFilters.value,
        page: 1,
      })
      context.fetchOrders()
    } else if (!authStore.isAdmin) {
      context.fetchClaims(1)
      // 售后兜底数据随 claims tab 一起刷新，避免「联系平台协助」停在旧状态
      afterSalesStore.fetchMyAfterSales({ role: 'booster', status: 'pending' })
    }
    syncQuery(1)
  }

  // 身份晚到的管理员：tab 是数据上下文的一部分，必须连同 minePublished
  // context/filters/页码一起切换并补拉一次列表；只改 activeTab 会让页面停在
  // "我的派单"却展示 claims 上下文的数据（老板反馈的空列表）。
  function applyAdminDefaultTab() {
    activeTab.value = 'published'
    ordersStore.setFilters(context.publishedCacheFilters.value)
    ordersStore.setPage(1)
    ordersStore.setOrdersContext('minePublished', {
      filters: context.publishedCacheFilters.value,
      page: 1,
    })
    context.fetchOrders()
    syncQuery(1)
  }

  // 把当前 Tab/搜索/筛选/页码写进 URL（replace 不产生历史噪音）
  function syncQuery(page = ordersStore.pagination.page) {
    // 顺手记住 Tab：所有改 tab 的路径（用户点击、URL 恢复、管理员默认切换）
    // 最终都会走到这里，记忆点集中在一处，不会漏。
    rememberTab(activeTab.value)
    router.replace({
      query: {
        tab: activeTab.value,
        game: searchGame.value || undefined,
        boss: searchBossContact.value || undefined,
        status: selectedStatus.value || undefined,
        claim_status: claimStatus.value || undefined,
        claim_q: claimSearch.value.trim() || undefined,
        claim_boss: claimBossContact.value.trim() || undefined,
        page: page > 1 ? page : undefined,
      },
    })
  }

  // 浏览器前进/后退只改 query 不重建组件：从这里恢复状态并重拉列表。
  // 同步写入（syncQuery）产生的 query 变化各字段与 refs 相同，不会触发多余请求。
  let restoringFromQuery = false

  function handleSearch() {
    ordersStore.setPage(1)
    context.fetchOrders()
    syncQuery(1)
  }

  function resetFilters() {
    searchGame.value = ''
    searchBossContact.value = ''
    selectedStatus.value = ''
    claimStatus.value = ''
    claimSearch.value = ''
    claimBossContact.value = ''
    ordersStore.setPage(1)
    context.fetchOrders()
    context.fetchClaims()
    syncQuery(1)
  }

  function changeClaimPage(page) {
    context.fetchClaims(page)
    syncQuery(page)
  }

  function handleClaimSearch() {
    context.fetchClaims(1)
    syncQuery(1)
  }

  // 快捷拉黑入口已迁到订单详情「打手」卡片（2026-11-12 老板要求）：
  // 列表不再承载拉黑操作，避免每张派单卡片都出现红色按钮。
  function handlePageChange(page) {
    if (page < 1 || page > context.pagination.value.pages || page === context.pagination.value.page) {
      return
    }
    ordersStore.setPage(page)
    context.fetchOrders()
    syncQuery(page)
  }

  let searchTimeout = null

  function installOrderCenterQueryEffects() {
    watch(() => authStore.isAdmin, (isAdmin, wasAdmin) => {
      // rememberedAtMount 有值 = 用户上次自己选过（含选过 claims），这是明确的
      // 用户意图，比「管理员默认看派单」优先。否则老板选了「我的接单」，
      // 下次进来又被强行切回派单——等于记忆功能对管理员失效。
      if (!isAdmin || userTouchedTab || route.query.tab || rememberedAtMount) {
        return
      }
      if (wasAdmin === undefined) {
        activeTab.value = 'published'
        syncQuery()
        return
      }
      if (wasAdmin === false) {
        activeTab.value = 'published'
        if (!listMounted) {
          syncQuery()
          return
        }
        applyAdminDefaultTab()
      }
    }, { immediate: true })
    
    watch(() => route.query, (query) => {
      const qTab = query.tab === 'claims' && authStore.isBooster ? 'claims' : query.tab === 'published' ? 'published' : null
      const qGame = String(query.game || '')
      const qBoss = String(query.boss || '')
      const qStatus = String(query.status || '')
      const qClaim = String(query.claim_status || '')
      const qClaimSearch = String(query.claim_q || '')
      const qClaimBoss = String(query.claim_boss || '')
      const qPage = Math.max(1, Number(query.page) || 1)
    
      restoringFromQuery = true
      let changed = false
      if (qTab && activeTab.value !== qTab) { activeTab.value = qTab; changed = true }
      // URL 明确指定了 tab（含前进/后退）也记一次：用户最后停在哪一栏就该记住哪一栏
      if (qTab) rememberTab(qTab)
      if (searchGame.value !== qGame) { searchGame.value = qGame; changed = true }
      if (searchBossContact.value !== qBoss) { searchBossContact.value = qBoss; changed = true }
      if (selectedStatus.value !== qStatus) { selectedStatus.value = qStatus; changed = true }
      if (claimStatus.value !== qClaim) { claimStatus.value = qClaim; changed = true }
      if (claimSearch.value !== qClaimSearch) { claimSearch.value = qClaimSearch; changed = true }
      if (claimBossContact.value !== qClaimBoss) { claimBossContact.value = qClaimBoss; changed = true }
      if (activeTab.value === 'published' && ordersStore.pagination.page !== qPage) {
        ordersStore.setPage(qPage)
        changed = true
      }
      if (activeTab.value === 'claims' && context.claimsPagination.value.page !== qPage) changed = true
      nextTick(() => { restoringFromQuery = false })
    
      if (changed) {
        if (activeTab.value === 'claims') {
          context.fetchClaims(qPage)
        } else {
          context.fetchOrders()
        }
      }
    })
    
    watch(searchGame, () => {
      window.clearTimeout(searchTimeout)
      // URL 恢复触发的变化已由 restore 流程直接拉取，防抖不必再补一枪
      const fromRestore = restoringFromQuery
      searchTimeout = window.setTimeout(() => {
        if (fromRestore) return
        ordersStore.setPage(1)
        context.fetchOrders()
        syncQuery(1)
      }, 300)
    })
    
    watch(claimStatus, () => {
      if (!restoringFromQuery) handleClaimSearch()
    })
  }

  return {
    ORDER_TAB_STORAGE_KEY,
    readRememberedTab,
    rememberTab,
    initialQueryTab,
    rememberedAtMount,
    activeTab,
    get userTouchedTab() { return userTouchedTab },
    set userTouchedTab(value) { userTouchedTab = value },
    searchGame,
    searchBossContact,
    selectedStatus,
    claimStatus,
    claimSearch,
    claimBossContact,
    get listMounted() { return listMounted },
    set listMounted(value) { listMounted = value },
    switchTab,
    applyAdminDefaultTab,
    syncQuery,
    get restoringFromQuery() { return restoringFromQuery },
    set restoringFromQuery(value) { restoringFromQuery = value },
    handleSearch,
    resetFilters,
    changeClaimPage,
    handleClaimSearch,
    handlePageChange,
    get searchTimeout() { return searchTimeout },
    set searchTimeout(value) { searchTimeout = value },
    installOrderCenterQueryEffects
  }
}
