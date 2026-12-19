import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { adminModuleGroups, resolveAdminTab } from '@/components/admin/adminModules'
import api from '@/utils/api'

/** Role-aware route resolution, module badges and dashboard loading. */
export function useAdminNavigation(context) {
  const { authStore, route, router } = context

  const isAdmin = computed(() => authStore.isAdmin)

  const canManageFunds = computed(() => ['SUPER_ADMIN', 'FINANCE'].includes(authStore.user?.admin_role || 'OPERATOR'))

  const canDispatch = computed(() => ['SUPER_ADMIN', 'OPERATOR'].includes(authStore.user?.admin_role || 'OPERATOR'))

  const visibleGroups = computed(() => adminModuleGroups(isAdmin.value ? authStore.user?.admin_role || 'OPERATOR' : false))

  const activeTab = computed(() => resolveAdminTab(route.query.tab, visibleGroups.value))

  const activeModule = computed(() => visibleGroups.value.flatMap(group => group.items).find(item => item.key === activeTab.value || item.children?.some(child => child.key === activeTab.value)))

  const todos = ref({})

  let todoTimer = null

  async function fetchTodos() {
    if (document.visibilityState !== 'visible') return
    try { todos.value = (await api.get('/admin/todos')).data }
    catch { /* The selected module retains its own visible error and retry. */ }
  }

  function moduleBadge(item) { return (item.children || [item]).reduce((total, child) => total + Number(todos.value[child.key] || 0), 0) }

  function selectModule(tab) {
    if (tab === activeTab.value) return
    router.push({ name: 'admin', query: { tab } })
  }

  function refreshDashboard(tab = activeTab.value) {
    if (tab === 'orders') {
      const statusParam = typeof route.query.status === 'string' ? route.query.status : ''
      if (statusParam && context.orderStatusFilter) {
        context.orderStatusFilter.value = statusParam
      }
      return Promise.all([context.fetchOrders(), context.fetchOrdersOverview()])
    }
    if (tab === 'games') return context.fetchGamesWithFilter()
    if (tab === 'afterSales') return context.fetchAfterSales(1)
    if (tab === 'withdrawals') return context.fetchWithdrawals(1)
    dashboardRefresh.value += 1
  }

  const dashboardRefresh = ref(0)

  function installAdminNavigationEffects() {
    onMounted(() => { fetchTodos(); todoTimer = window.setInterval(fetchTodos, 30_000) })

    onBeforeUnmount(() => window.clearInterval(todoTimer))

    watch(activeTab, (tab) => refreshDashboard(tab), { immediate: true })
  }

  return {
    isAdmin,
    canManageFunds,
    canDispatch,
    visibleGroups,
    activeTab,
    activeModule,
    todos,
    get todoTimer() { return todoTimer },
    set todoTimer(value) { todoTimer = value },
    fetchTodos,
    moduleBadge,
    selectModule,
    refreshDashboard,
    dashboardRefresh,
    installAdminNavigationEffects
  }
}
