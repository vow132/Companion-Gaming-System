<script setup>
/**
 * 老板端外壳：桌面顶栏 + 移动端底部五栏（首页 · 分类 · 达人 · 消息 · 我的）。
 * - title：移动端子页面标题（显示返回键）；不传则显示品牌
 * - overlay：顶栏悬浮在页面主视觉上（首页用）
 * - hideTabbar：详情 / 下单页隐藏底栏，改用页面自己的底部操作条
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import BxIcon from '@/components/boss/BxIcon.vue'
import { safeHtml } from '@/utils/safeHtml'
import { navigateSafelyBack } from '@/utils/safeBackNavigation'
import { useAuthStore } from '@/stores/auth'
import { useChatStore } from '@/stores/chat'
import { useSettingsStore } from '@/stores/settings'
import { useSiteStore } from '@/stores/site'

const props = defineProps({
  title: { type: String, default: '' },
  overlay: { type: Boolean, default: false },
  hideTabbar: { type: Boolean, default: false },
})

const route = useRoute()
const router = useRouter()
const authStore = useAuthStore()
const chatStore = useChatStore()
const settingsStore = useSettingsStore()
const siteStore = useSiteStore()

const scrolled = ref(false)
const siteName = computed(() => siteStore.settings.site_name || '游戏服务平台')
const siteFooterHtml = computed(() => (siteStore.settings.footer_html || '').trim())
const isDark = computed(() => settingsStore.resolvedTheme === 'dark')
const unread = computed(() => Number(chatStore.unreadTotal || 0))
const user = computed(() => authStore.user)

const tabs = computed(() => [
  { key: 'home', label: '首页', icon: 'home', to: { name: 'home' }, match: ['home'] },
  { key: 'category', label: '分类', icon: 'grid', to: { name: 'boss-category' }, match: ['boss-category', 'boss-product', 'search', 'services', 'service-detail', 'games', 'game-zone'] },
  { key: 'boosters', label: '达人', icon: 'users', to: { name: 'boss-boosters' }, match: ['boss-boosters', 'boss-booster'] },
  { key: 'messages', label: '消息', icon: 'chat', to: { name: 'message-center' }, match: ['message-center', 'chat-detail'], badge: unread.value },
  {
    key: 'me',
    label: '我的',
    icon: 'user',
    to: { name: 'boss-me' },
    // 包进老板端外壳的旧页面（订单详情、钱包、设置等）都归在「我的」下
    match: ['boss-me', 'boss-orders', 'boss-coupons', 'boss-invite', 'boss-apply', 'orders', 'order-detail', 'afterSaleApply', 'order-create', 'publish-permission', 'wallet', 'settings', 'profile'],
  },
])
const desktopNav = computed(() => [
  ...tabs.value.slice(0, 3),
  tabs.value[3],
  { key: 'rank', label: '排行榜', to: { name: 'boss-rank' }, match: ['boss-rank'] },
])
const isActive = (item) => item.match.includes(route.name)

function toggleTheme() {
  settingsStore.setTheme(isDark.value ? 'light' : 'dark')
}

function goBack() {
  navigateSafelyBack(router, route, window.history.state)
}

function onScroll() {
  scrolled.value = window.scrollY > 12
}
onMounted(() => {
  onScroll()
  window.addEventListener('scroll', onScroll, { passive: true })
})
onBeforeUnmount(() => window.removeEventListener('scroll', onScroll))
</script>

<template>
  <div class="bx" :class="{ 'pb-[76px] md:pb-0': !hideTabbar }">
    <header
      class="bx-topbar"
      :class="{ 'bx-topbar--overlay': overlay, 'bx-topbar--solid': !overlay || scrolled }"
    >
      <div class="bx-container flex h-14 items-center gap-3 md:h-16">
        <!-- 移动端：子页面返回 + 标题 -->
        <template v-if="props.title">
          <button type="button" class="bx-icon-btn -ml-2 md:hidden" aria-label="返回" @click="goBack">
            <BxIcon name="back" />
          </button>
          <h1 class="truncate text-base font-semibold md:hidden">{{ props.title }}</h1>
        </template>

        <router-link
          :to="{ name: 'home' }"
          class="items-center gap-2.5"
          :class="props.title ? 'hidden md:flex' : 'flex'"
        >
          <img v-if="siteStore.settings.site_logo_url" :src="siteStore.settings.site_logo_url" class="h-8 w-8 rounded-full object-cover" alt="" />
          <span v-else class="bx-logo" aria-hidden="true" />
          <span class="bx-display max-w-[42vw] truncate text-[22px] leading-none md:max-w-none">{{ siteName }}</span>
        </router-link>

        <nav class="ml-8 hidden items-center gap-1 md:flex" aria-label="主导航">
          <router-link
            v-for="item in desktopNav"
            :key="item.key"
            :to="item.to"
            class="bx-navlink"
            :class="{ 'bx-navlink--active': isActive(item) }"
          ><span>{{ item.label }}</span><span v-if="item.badge" class="bx-nav-badge ml-1.5">{{ item.badge > 99 ? '99+' : item.badge }}</span></router-link>
        </nav>

        <div class="ml-auto flex items-center gap-1">
          <router-link :to="{ name: 'boss-category', query: { focus: 'search' } }" class="bx-icon-btn" aria-label="搜索">
            <BxIcon name="search" :size="20" />
          </router-link>
          <button type="button" class="bx-icon-btn" :aria-label="isDark ? '切换到亮色' : '切换到暗色'" @click="toggleTheme">
            <BxIcon :name="isDark ? 'sun' : 'moon'" :size="20" />
          </button>
          <router-link
            v-if="authStore.isBooster || authStore.isAdmin"
            :to="{ name: authStore.isAdmin ? 'admin' : 'hall' }"
            class="bx-btn bx-btn-ghost bx-btn-sm ml-1 hidden md:inline-flex"
          >{{ authStore.isAdmin ? '管理后台' : '打手工作台' }}</router-link>
          <router-link v-if="!user" :to="{ name: 'login', query: { redirect: route.fullPath } }" class="bx-btn bx-btn-primary bx-btn-sm ml-1">登录</router-link>
          <router-link v-else :to="{ name: 'boss-me' }" class="ml-1 hidden rounded-full ring-1 ring-transparent transition-all hover:ring-[color:var(--bx-line-strong)] md:block" aria-label="我的">
            <img v-if="user.avatar_url" :src="user.avatar_url" class="h-9 w-9 rounded-full object-cover" alt="" />
            <span v-else class="bx-avatar h-9 w-9 text-sm">{{ (user.username || '?').slice(0, 1) }}</span>
          </router-link>
        </div>
      </div>
    </header>

    <main class="relative">
      <slot />
    </main>

    <footer class="mt-12 border-t bx-hairline md:mt-24">
      <div class="bx-container flex items-end justify-between py-10">
        <div>
          <p class="bx-display text-3xl">{{ siteName }}</p>
          <p class="mt-2 text-sm bx-faint">专业电竞护航 · 下单托管 · 完成后结算</p>
        </div>
        <p class="text-xs bx-faint">© {{ new Date().getFullYear() }} {{ siteName }}</p>
      </div>
      <div v-if="siteFooterHtml" class="bx-container pb-6 text-center text-xs bx-faint" v-html="safeHtml(siteFooterHtml)" />
    </footer>

    <nav v-if="!hideTabbar" class="bx-tabbar md:hidden" aria-label="底部导航">
      <router-link
        v-for="item in tabs"
        :key="item.key"
        :to="item.to"
        class="bx-tab"
        :class="{ 'bx-tab--active': isActive(item) }"
      >
        <span class="relative">
          <BxIcon :name="item.icon" :size="22" />
          <span v-if="item.badge" class="bx-badge">{{ item.badge > 99 ? '99+' : item.badge }}</span>
        </span>
        <span class="text-[10px] font-medium">{{ item.label }}</span>
      </router-link>
    </nav>
  </div>
</template>

<style scoped>
.bx-topbar {
  position: sticky;
  top: 0;
  z-index: 40;
  transition: background-color 0.3s, border-color 0.3s;
  border-bottom: 1px solid transparent;
}
.bx-topbar--overlay { position: fixed; left: 0; right: 0; background: transparent; }
.bx-topbar--solid {
  background: var(--bx-glass);
  backdrop-filter: saturate(160%) blur(18px);
  -webkit-backdrop-filter: saturate(160%) blur(18px);
  border-bottom-color: var(--bx-line);
}
.bx-logo {
  width: 26px;
  height: 26px;
  border-radius: 8px;
  background: conic-gradient(from 210deg, var(--bx-accent), #6a6ff0, #f2efe9, var(--bx-accent));
  box-shadow: inset 0 0 0 1px rgba(255, 255, 255, 0.25);
}
.bx-navlink {
  height: 36px;
  padding: 0 14px;
  border-radius: 999px;
  display: inline-flex;
  align-items: center;
  font-size: 14px;
  font-weight: 500;
  color: var(--bx-ink-2);
  transition: color 0.2s, background-color 0.2s;
}
.bx-navlink:hover { color: var(--bx-ink); }
.bx-navlink--active { color: var(--bx-ink); background: var(--bx-surface-2); box-shadow: inset 0 0 0 1px var(--bx-line); }
.bx-nav-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 18px;
  height: 18px;
  padding: 0 5px;
  border-radius: 999px;
  background: var(--bx-accent);
  color: #fff;
  font-size: 10px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}
.bx-icon-btn {
  width: 40px;
  height: 40px;
  border-radius: 999px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: var(--bx-ink-2);
  transition: color 0.2s, background-color 0.2s;
}
.bx-icon-btn:hover { color: var(--bx-ink); background: var(--bx-surface-2); }
.bx-avatar {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: 999px;
  background: var(--bx-surface-2);
  color: var(--bx-ink);
  box-shadow: inset 0 0 0 1px var(--bx-line-strong);
  font-weight: 600;
}
.bx-tabbar {
  position: fixed;
  left: 0;
  right: 0;
  bottom: 0;
  z-index: 40;
  display: grid;
  grid-template-columns: repeat(5, 1fr);
  padding: 6px 4px calc(6px + env(safe-area-inset-bottom));
  background: var(--bx-glass);
  backdrop-filter: saturate(160%) blur(18px);
  -webkit-backdrop-filter: saturate(160%) blur(18px);
  border-top: 1px solid var(--bx-line);
}
@media (min-width: 768px) {
  .bx-tabbar { display: none; }
}
.bx-tab {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 3px;
  padding: 6px 0;
  color: var(--bx-ink-3);
  transition: color 0.2s;
}
.bx-tab--active { color: var(--bx-ink); }
.bx-badge {
  position: absolute;
  top: -4px;
  right: -10px;
  min-width: 16px;
  height: 16px;
  padding: 0 4px;
  border-radius: 999px;
  background: var(--bx-accent);
  color: #fff;
  font-size: 10px;
  line-height: 16px;
  text-align: center;
}
</style>
