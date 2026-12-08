import { onMounted, onUnmounted } from 'vue'

/** Initial authenticated loading and teardown. */
export function useOrderCenterLifecycle(context) {
  const { ordersStore, route, authStore, chatStore, afterSalesStore } = context



  function installOrderCenterLifecycleEffects() {
    onMounted(async () => {
      context.listMounted = true
      // 首屏落定后补记一次 Tab：走 URL 直达（/orders?tab=published）时，
      // watch(route.query) 不会在挂载瞬间触发，不补这一步「URL 指定过」的
      // 选择就不会进记忆，下次回来又回默认值。
      // 此处 activeTab 已是最终值（含管理员默认切换），记录安全。
      context.rememberTab(context.activeTab.value)
      // 从 URL 恢复页码后再拉首屏，避免返回/刷新时搜索条件在但页码被重置
      if (context.activeTab.value === 'published') {
        ordersStore.setFilters(context.publishedCacheFilters.value)
        ordersStore.setOrdersContext('minePublished', {
          filters: context.publishedCacheFilters.value,
          page: Math.max(1, Number(route.query.page) || 1),
        })
      }
    
      // 管理员不拉报名列表；若用户信息晚到（false → true），watch 会切到
      // "我的派单"并补拉一次派单列表（初始管理员的首屏请求只在这里发，不重复）。
      // 三个请求互不依赖，全部并行发出：跨境链路上每消掉一个串行 RTT，
      // 首屏就快一秒（实测会话列表 100 条服务端 ~310ms、20 条 ~76ms，
      // 且订单卡片仅用它做聊天未读徽章，20 条足够覆盖首屏订单）。
      await Promise.all([
        context.activeTab.value === 'published' ? context.fetchOrders() : Promise.resolve(),
        authStore.isBooster && context.activeTab.value === 'claims' ? context.fetchClaims(Math.max(1, Number(route.query.page) || 1)) : Promise.resolve(),
        chatStore.fetchConversations({ pageSize: 20 }),
        chatStore.fetchUnreadSummary(),
        // 售后兜底：打手进行中售后 → claims 卡片「联系平台协助」（按 order_id 匹配）
        authStore.isBooster && context.activeTab.value === 'claims'
          ? afterSalesStore.fetchMyAfterSales({ role: 'booster', status: 'pending' })
          : Promise.resolve(),
      ])
    })
    
    onUnmounted(() => {
      window.clearTimeout(context.searchTimeout)
    })
  }

  return {
    installOrderCenterLifecycleEffects
  }
}
