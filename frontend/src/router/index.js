/**
 * Vue Router configuration.
 */

import { createRouter, createWebHistory } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { useSiteStore } from '@/stores/site'
import { isChunkLoadError } from '@/utils/appVersion'

const routes = [
  // ── 老板端（2026-11-29，docs/ROADMAP.md 第五节）：layout=boss 使用新设计外壳 ──
  // 另外：带 meta.bossShell（标题）的旧页面，老板 / 游客访问时由 App.vue 包进 BossShell，
  // 打手和管理员仍用工作台外壳。
  {
    path: '/',
    name: 'home',
    component: () => import('@/views/boss/BossHomeView.vue'),
    meta: { title: '首页', layout: 'boss' },
  },
  {
    path: '/category',
    name: 'boss-category',
    component: () => import('@/views/boss/BossCategoryView.vue'),
    meta: { title: '分类', layout: 'boss' },
  },
  {
    path: '/boosters',
    name: 'boss-boosters',
    component: () => import('@/views/boss/BossBoostersView.vue'),
    meta: { title: '达人', layout: 'boss' },
  },
  {
    path: '/boosters/:id',
    name: 'boss-booster',
    component: () => import('@/views/boss/BossBoosterView.vue'),
    meta: { title: '达人主页', layout: 'boss', objectView: true },
  },
  {
    path: '/products/:id',
    name: 'boss-product',
    component: () => import('@/views/boss/BossProductView.vue'),
    meta: { title: '服务详情', layout: 'boss', objectView: true },
  },
  {
    path: '/checkout/:id',
    name: 'boss-checkout',
    component: () => import('@/views/boss/BossCheckoutView.vue'),
    meta: { title: '确认下单', layout: 'boss', requiresAuth: true, objectView: true },
  },
  {
    path: '/me',
    name: 'boss-me',
    component: () => import('@/views/boss/BossMeView.vue'),
    meta: { title: '我的', layout: 'boss' },
  },
  {
    path: '/me/orders',
    name: 'boss-orders',
    redirect: to => ({ name: 'orders', query: { ...to.query, tab: 'published' } }),
  },
  {
    path: '/me/coupons',
    name: 'boss-coupons',
    component: () => import('@/views/boss/BossCouponsView.vue'),
    meta: { title: '我的优惠券', layout: 'boss', requiresAuth: true },
  },
  {
    path: '/me/favorites',
    name: 'boss-favorites',
    component: () => import('@/views/boss/BossFavoritesView.vue'),
    meta: { title: '我的关注', layout: 'boss', requiresAuth: true },
  },
  {
    path: '/me/invite',
    name: 'boss-invite',
    component: () => import('@/views/boss/BossInviteView.vue'),
    meta: { title: '邀请好友', layout: 'boss', requiresAuth: true },
  },
  {
    path: '/apply',
    name: 'boss-apply',
    component: () => import('@/views/boss/BossApplyView.vue'),
    meta: { title: '陪玩入驻', layout: 'boss', requiresAuth: true },
  },
  {
    path: '/rank',
    name: 'boss-rank',
    component: () => import('@/views/boss/BossRankView.vue'),
    meta: { title: '排行榜', layout: 'boss' },
  },
  {
    path: '/booster-desk',
    name: 'booster-desk',
    component: () => import('@/views/boss/BoosterDeskView.vue'),
    meta: { title: '达人资料', layout: 'boss', requiresAuth: true, boosterOnly: true, strictBooster: true },
  },
  // ── 打手端：订单大厅（原 /，2026-11-29 起移到 /hall，只对打手和管理员开放）──
  {
    path: '/hall',
    name: 'hall',
    component: () => import('@/views/OrderHallView.vue'),
    meta: { title: '订单大厅', requiresAuth: true, boosterOnly: true },
  },
  {
    // 旧访问路径兼容：/home 301 到 /
    path: '/home',
    redirect: { name: 'home' },
  },
  {
    path: '/login',
    name: 'login',
    component: () => import('@/views/LoginView.vue'),
    meta: { title: '登录', guest: true, layout: 'boss' },
  },
  {
    path: '/forgot-password',
    name: 'forgot-password',
    component: () => import('@/views/ForgotPasswordView.vue'),
    meta: { title: '找回密码', guest: true, layout: 'boss' },
  },
  {
    path: '/register',
    name: 'register',
    component: () => import('@/views/RegisterView.vue'),
    meta: { title: '注册', guest: true, layout: 'boss' },
  },
  {
    // “我的订单”入口（不在主导航，从用户区 /profile 进入）
    path: '/orders',
    name: 'orders',
    component: () => import('@/views/OrderList.vue'),
    meta: { title: '我的订单', requiresAuth: true, bossShell: '我的订单' },
  },
  {
    path: '/my-order-analytics',
    name: 'my-order-analytics',
    component: () => import('@/views/MyOrderAnalyticsView.vue'),
    meta: { title: '我的发单数据', requiresAuth: true, bossShell: '我的发单数据' },
  },
  {
    // 发单人黑名单（入口只对 canPublish 用户显示；后端同样按权限 403 兜底）
    path: '/blacklist',
    name: 'blacklist',
    component: () => import('@/views/BlacklistView.vue'),
    meta: { title: '黑名单', requiresAuth: true, bossShell: '黑名单' },
  },
  {
    // 游戏专区（次级页面，原首页内容权重收敛）
    path: '/games',
    name: 'games',
    redirect: { name: 'boss-category' },
  },
  {
    path: '/games/:id',
    name: 'game-zone',
    redirect: { name: 'boss-category' },
  },
  {
    path: '/services',
    name: 'services',
    redirect: () => useAuthStore().isBooster ? { name: 'booster-desk' } : { name: 'boss-boosters' },
  },
  {
    path: '/services/:id',
    name: 'service-detail',
    component: () => import('@/views/ServiceDetailView.vue'),
    meta: { title: '服务详情', bossShell: '服务详情', objectView: true },
    props: true,
  },
  {
    path: '/booster/:id',
    name: 'booster-profile',
    redirect: to => ({ name: 'boss-booster', params: { id: to.params.id } }),
  },
  {
    path: '/search',
    name: 'search',
    component: () => import('@/views/SearchResultView.vue'),
    meta: { title: '搜索结果', bossShell: '搜索结果' },
  },
  {
    // 发单权限自助申请 / 查询（无发单权限的用户也可访问）
    path: '/publish-permission',
    name: 'publish-permission',
    component: () => import('@/views/PublishPermissionView.vue'),
    meta: { title: '发单权限', requiresAuth: true, bossShell: '发单权限' },
  },
  {
    path: '/orders/create',
    name: 'order-create',
    component: () => import('@/views/OrderCreate.vue'),
    meta: { title: '发布订单', requiresAuth: true, requiresPublishPermission: true, bossShell: '自定义发单' },
  },
  {
    path: '/orders/:id',
    name: 'order-detail',
    component: () => import('@/views/OrderDetail.vue'),
    meta: { title: '订单详情', requiresAuth: true, bossShell: '订单详情' },
    props: true,
  },
  {
    // 售后申请（我的派单卡片「售后」按钮进入）
    path: '/orders/:id/after-sale/apply',
    name: 'afterSaleApply',
    component: () => import('@/views/AfterSaleApplyView.vue'),
    meta: { title: '售后申请', requiresAuth: true, bossShell: '售后申请', objectView: true },
    props: true,
  },
  {
    path: '/messages',
    name: 'message-center',
    component: () => import('@/views/MessageCenterView.vue'),
    meta: { title: '消息中心', requiresAuth: true, bossShell: '消息' },
  },
  {
    path: '/chat',
    name: 'chat-list',
    redirect: { name: 'message-center', query: { tab: 'chat' } },
  },
  {
    path: '/chat/:id',
    name: 'chat-detail',
    component: () => import('@/views/ChatDetailView.vue'),
    meta: { title: '聊天详情', requiresAuth: true, bossShell: '消息' },
    props: true,
  },
  {
    path: '/notifications',
    name: 'notifications',
    redirect: { name: 'message-center', query: { tab: 'notifications' } },
  },
  {
    path: '/settings',
    name: 'settings',
    component: () => import('@/views/SettingsView.vue'),
    meta: { title: '设置', requiresAuth: true, bossShell: '设置' },
  },
  {
    path: '/profile',
    name: 'profile',
    redirect: { name: 'settings', query: { tab: 'account' } },
  },
  {
    path: '/wallet',
    name: 'wallet',
    component: () => import('@/views/WalletView.vue'),
    meta: { title: '我的钱包', requiresAuth: true, bossShell: '我的钱包' },
  },
  {
    path: '/deposit',
    name: 'deposit',
    component: () => import('@/views/DepositView.vue'),
    meta: { title: '保证金', requiresAuth: true, boosterOnly: true, strictBooster: true, bossShell: '历史保证金退回' },
  },
  {
    path: '/admin',
    name: 'admin',
    component: () => import('@/views/AdminView.vue'),
    meta: { title: '管理台', requiresAuth: true, adminOnly: true },
  },
  {
    path: '/admin/dispatch/:id',
    name: 'admin-dispatch-detail',
    component: () => import('@/views/AdminDispatchDetail.vue'),
    meta: { title: '派单处理', requiresAuth: true, adminOnly: true },
    props: true,
  },
  {
    path: '/:pathMatch(.*)*',
    name: 'not-found',
    component: () => import('@/views/NotFound.vue'),
    meta: { title: '页面不存在' },
  },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
  scrollBehavior(to, from, savedPosition) {
    if (savedPosition) {
      return savedPosition
    }

    if (to.hash) {
      return {
        el: to.hash,
        top: 96,
        behavior: 'smooth',
      }
    }

    return { top: 0 }
  },
})

router.beforeEach(async (to, from, next) => {
  const siteStore = useSiteStore()
  const authStore = useAuthStore()

  // 站点设置不阻塞导航：先用默认品牌渲染，后台取到后更新标题。
  // 弱网下串行等待它会推迟整个页面的首个绘制。
  const setDocTitle = () => {
    const brand = siteStore.settings.site_name || '游戏服务平台'
    document.title = `${to.meta.title || brand} - ${brand}`
  }
  setDocTitle()
  siteStore.fetchSettings().then(setDocTitle)

  // 新标签页：向以「未勾选免登录」方式登录的其他标签页借令牌（有令牌或
  // 从未这样登录过时立即返回，否则最多等约 300ms，每个页面只做一次）
  await authStore.hydrateFromOtherTabs()

  // 记录本次导航内是否已经强制刷新过 /auth/me：冷加载分支刚拉过时，
  // 发单权限判定直接复用，避免同一导航重复请求。
  let userRefreshedForNavigation = false

  if (!authStore.accessToken && authStore.refreshToken && !authStore.user) {
    // 冷加载时 access 已过期/丢失但 refresh 还在：先恢复会话再判断，
    // 否则带着有效凭证访问受保护页会被误踹到登录页（"不自动登录"）。
    await authStore.initialize()
    userRefreshedForNavigation = true
  } else if (authStore.accessToken && !authStore.user) {
    if (to.meta.requiresAuth || to.meta.guest) {
      // 私有页面按身份选择外壳并读取账号缓存，首次挂载前先确定用户。
      // 否则身份返回时的旧外壳卸载会清掉新详情页刚取得的订单。
      await authStore.fetchCurrentUser()
      userRefreshedForNavigation = true
    } else {
      // 普通页面不阻塞渲染：后台补全用户信息；会话失效由 401 拦截器兜底（刷新令牌或跳登录）
      authStore.fetchCurrentUser()
    }
  }

  // 没有访问令牌时保留私有页地址，供重新登录后恢复。
  if (to.meta.requiresAuth && !authStore.accessToken) {
    next({ name: 'login', query: { redirect: to.fullPath } })
    return
  }

  if (to.meta.adminOnly && !authStore.isAdmin) {
    next({ name: 'home' })
    return
  }

  if (to.meta.strictBooster && authStore.isAdmin) {
    next({ name: 'admin' })
    return
  }

  let historicalDepositReturn = false
  if (to.name === 'deposit' && authStore.user?.role === 'USER') {
    const { useWalletStore } = await import('@/stores/wallet')
    const result = await useWalletStore().fetchDepositOverview()
    historicalDepositReturn = result.success && Number(result.data?.deposit_balance) > 0 && result.data?.return_only === true
    if (!historicalDepositReturn) {
      next({ name: 'wallet' })
      return
    }
  }

  // 打手页面（大厅等）：老板访问时引导去申请入驻；身份未就绪时先拉一次 /auth/me
  if (to.meta.boosterOnly) {
    if (!authStore.user && !userRefreshedForNavigation) {
      await authStore.fetchCurrentUser()
      userRefreshedForNavigation = true
    }
    if (!authStore.isBooster && !authStore.isAdmin && !historicalDepositReturn) {
      next({ name: 'boss-apply', query: { from: to.fullPath } })
      return
    }
  }

  if (to.meta.requiresPublishPermission) {
    // 发单权限必须以服务端最新快照为准：管理员可能刚切换全站管控/封禁某个用户，
    // 长驻会话里的 user 缓存会过期。进入发单页时总是刷新 /auth/me（冷加载分支
    // 刚拉过则复用），再检查 canPublish。
    if (!userRefreshedForNavigation) {
      await authStore.fetchCurrentUser()
    }
    // user 为空说明 /auth/me 没拿到有效身份（失败/未就绪），不能按默认放行；
    // 后端仍会兜底 403，但前端也不应把未验证会话放进发单页。
    if (!authStore.user || !authStore.canPublish) {
      next({ name: 'publish-permission', query: { redirect: to.fullPath } })
      return
    }
  }

  if (to.meta.guest && authStore.isAuthenticated) {
    next({ name: 'home' })
    return
  }

  next()
})

// 懒加载 chunk 404：旧 index.html 引用了已不存在的旧 chunk（发版后客户端仍
// 停留在旧页面）。页面已无法继续工作，直接强制重载一次拿到新入口；用
// sessionStorage 做 30 秒防抖，避免异常情况下反复刷新。
router.onError((error) => {
  if (!isChunkLoadError(error)) return
  try {
    const key = 'chunk_reload_at'
    const now = Date.now()
    const last = Number(window.sessionStorage.getItem(key) || 0)
    if (now - last < 30_000) return
    window.sessionStorage.setItem(key, String(now))
  } catch {
    // sessionStorage 不可用（隐私模式）时仍然刷新，但无法防抖
  }
  window.location.reload()
})

export default router
