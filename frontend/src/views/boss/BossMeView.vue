<script setup>
/** 我的：账户卡（余额 / 充值）、订单入口、申请入驻 / 打手工作台、设置。 */
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'

import BossShell from '@/components/boss/BossShell.vue'
import BxIcon from '@/components/boss/BxIcon.vue'
import { bossApi, formatMoney } from '@/api/boss'
import { getUserRoleLabel } from '@/utils/order'
import { useAuthStore } from '@/stores/auth'

const router = useRouter()
const authStore = useAuthStore()

const wallet = ref(null)
const walletError = ref('')
const walletLoading = ref(false)
const counts = ref({ PENDING: 0, LOCKED: 0, DELIVERED: 0, COMPLETED: 0, AFTER_SALE: 0 })
const application = ref(null)

const user = computed(() => authStore.user)
const ORDER_TABS = [
  { key: 'PENDING', label: '待接单' },
  { key: 'LOCKED', label: '进行中' },
  { key: 'DELIVERED', label: '待确认' },
  { key: 'COMPLETED', label: '已完成' },
  { key: 'AFTER_SALE', label: '售后中' },
]
const APP_STATUS = { NONE: '', PENDING: '审核中', APPROVED: '已通过', REJECTED: '未通过' }

const links = computed(() => [
  { key: 'custom', label: '发布需求', hint: authStore.canPublish ? '自定义发单到大厅' : '需先开通发单权限', icon: 'plus', to: { name: authStore.canPublish ? 'order-create' : 'publish-permission' } },
  !authStore.isAdmin && (authStore.isBooster
    ? { key: 'desk', label: '打手工作台', hint: '去大厅接单', icon: 'briefcase', to: { name: 'hall' } }
    : { key: 'apply', label: '申请入驻', hint: APP_STATUS[application.value?.status] || '成为达人赚取收益', icon: 'spark', to: { name: 'boss-apply' } }),
  authStore.isBooster && { key: 'profile', label: '达人资料', hint: '接单状态与可接服务', icon: 'user', to: { name: 'booster-desk' } },
  authStore.isBooster && { key: 'claims', label: '我的接单', hint: '已接订单与交付', icon: 'briefcase', to: { name: 'orders', query: { tab: 'claims' } } },
  authStore.isBooster && { key: 'services', label: '我的个人服务卡', hint: '管理报价与上下架', icon: 'receipt', to: { name: 'booster-desk', hash: '#services' } },
  authStore.isBooster && { key: 'deposit', label: '我的保证金', hint: '接单额度与权益', icon: 'shield', to: { name: 'deposit' } },
  !authStore.isBooster && !authStore.isAdmin && Number(wallet.value?.deposit_balance) > 0 && { key: 'deposit-return', label: '退回历史保证金', hint: '仅可转回可用余额', icon: 'wallet', to: { name: 'deposit' } },
  { key: 'account', label: '个人资料与密码', hint: '账号安全', icon: 'user', to: { name: 'settings', query: { tab: 'account' } } },
  { key: 'afterSales', label: '我的售后', hint: '进度与退款', icon: 'receipt', to: { name: 'orders', query: { tab: 'published', status: 'AFTER_SALE' } } },
  (authStore.canPublish || authStore.isBooster) && { key: 'blacklist', label: '黑名单管理', hint: '管理限制联系的用户', icon: 'shield', to: { name: 'blacklist' } },
  { key: 'permission', label: '发单权限', hint: authStore.canPublish ? '已开通' : '尚未开通', icon: 'check', to: { name: 'publish-permission' } },
  { key: 'analytics', label: '我的发单数据', hint: '发单与消费统计', icon: 'receipt', to: { name: 'my-order-analytics' } },
  authStore.isAdmin && { key: 'admin', label: '管理后台', hint: '', icon: 'settings', to: { name: 'admin' } },
  !authStore.isAdmin && { key: 'favorites', label: '我的关注', hint: '常用达人', icon: 'star', to: { name: 'boss-favorites' } },
  { key: 'coupons', label: '我的优惠券', hint: '领券与用券', icon: 'receipt', to: { name: 'boss-coupons' } },
  { key: 'invite', label: '邀请好友', hint: '好友首单后得返利', icon: 'users', to: { name: 'boss-invite' } },
  { key: 'wallet', label: '我的钱包', hint: '充值与流水', icon: 'wallet', to: { name: 'wallet' } },
  { key: 'rank', label: '排行榜', hint: '', icon: 'trophy', to: { name: 'boss-rank' } },
  { key: 'settings', label: '设置', hint: '', icon: 'settings', to: { name: 'settings' } },
].filter(Boolean))

async function loadCounts() {
  try { counts.value = { ...counts.value, ...await bossApi.myOrderCounts() } }
  catch { /* The order links remain usable when badges cannot be refreshed. */ }
}

async function loadWallet() {
  walletLoading.value = true
  walletError.value = ''
  try { wallet.value = await bossApi.wallet() }
  catch { walletError.value = '余额读取失败，请重试'; wallet.value = null }
  finally { walletLoading.value = false }
}

async function logout() {
  await authStore.signOut().catch(() => {})
  router.push({ name: 'home' })
}

onMounted(async () => {
  if (!authStore.accessToken) return
  loadWallet()
  loadCounts()
  if (!authStore.isBooster && !authStore.isAdmin) {
    application.value = await bossApi.boosterApplication().catch(() => null)
  }
})
</script>

<template>
  <BossShell>
    <div class="bx-container max-w-3xl pt-6 md:pt-12">
      <!-- 未登录 -->
      <section v-if="!authStore.accessToken" class="bx-black-card">
        <div class="bx-black-card__glow" aria-hidden="true" />
        <div class="bx-grain" aria-hidden="true" />
        <p class="relative bx-eyebrow !text-[rgba(247,245,241,0.52)]">Welcome</p>
        <h1 class="relative bx-display mt-2 text-5xl">登录后开始下单</h1>
        <p class="relative mt-3 text-sm bx-black-card__muted">注册即为老板账号，余额托管，完成后结算。</p>
        <div class="relative mt-6 flex gap-3">
          <router-link :to="{ name: 'login', query: { redirect: '/me' } }" class="bx-black-card__cta">登录</router-link>
          <router-link :to="{ name: 'register' }" class="bx-btn !border-[rgba(255,255,255,0.22)] !text-[#f7f5f1] hover:!bg-[rgba(255,255,255,0.08)]">注册</router-link>
        </div>
      </section>

      <template v-else>
        <section class="bx-black-card">
          <div class="bx-black-card__glow" aria-hidden="true" />
          <div class="bx-grain" aria-hidden="true" />
          <div class="relative flex items-center gap-4">
            <img v-if="user?.avatar_url" :src="user.avatar_url" class="h-16 w-16 rounded-2xl border border-white/15 object-cover" alt="" />
            <span v-else class="account__avatar">{{ (user?.username || '?').slice(0, 1) }}</span>
            <div class="min-w-0">
              <p class="truncate text-xl font-semibold">{{ user?.username }}</p>
              <p class="mt-1.5 flex items-center gap-2 text-xs bx-black-card__muted">
                <span class="bx-black-card__pill">{{ getUserRoleLabel(user?.role) }}</span>
                <span class="bx-num">ID {{ user?.id }}</span>
              </p>
            </div>
          </div>
          <div class="relative mt-8 flex items-end justify-between gap-4 border-t border-white/10 pt-5">
            <div>
              <p class="text-xs tracking-[0.06em] bx-black-card__faint">可用余额</p>
              <p class="mt-1 flex items-baseline gap-1">
                <span v-if="wallet" class="bx-display text-xl text-[#f3dfb0]">¥</span>
                <span class="bx-display text-5xl bx-num">{{ wallet ? formatMoney(wallet.available_balance) : '—' }}</span>
              </p>
              <p v-if="walletLoading" class="mt-2 text-xs bx-black-card__muted" role="status">正在读取余额…</p>
              <p v-else-if="walletError" class="mt-2 text-xs bx-black-card__muted" role="alert">{{ walletError }} <button type="button" class="underline" @click="loadWallet">重试</button></p>
              <p v-if="Number(wallet?.frozen_balance) > 0" class="mt-1 text-xs bx-black-card__faint bx-num">托管中 ¥{{ formatMoney(wallet.frozen_balance) }}</p>
            </div>
            <router-link :to="{ name: 'wallet', query: { recharge: '1' } }" class="bx-black-card__cta shrink-0">充值</router-link>
          </div>
        </section>

        <section class="mt-3 bx-card-flat p-5">
          <div class="flex items-center justify-between">
            <h2 class="font-semibold">我的订单</h2>
            <router-link :to="{ name: 'boss-orders' }" class="flex items-center gap-1 text-sm bx-muted transition-colors hover:text-[color:var(--bx-ink)]">全部 <BxIcon name="chevron" :size="14" /></router-link>
          </div>
          <div class="mt-4 grid grid-cols-5 divide-x divide-[color:var(--bx-line)] text-center">
            <router-link
              v-for="tab in ORDER_TABS"
              :key="tab.key"
              :to="{ name: 'boss-orders', query: { status: tab.key } }"
              class="px-1 py-2 transition-colors hover:bg-[color:var(--bx-surface-2)]"
            >
              <span class="bx-display block text-3xl bx-num">{{ counts[tab.key] }}</span>
              <span class="mt-1 block text-xs bx-muted">{{ tab.label }}</span>
            </router-link>
          </div>
        </section>

        <ul class="mt-3 overflow-hidden bx-card-flat">
          <li v-for="(link, index) in links" :key="link.key" :class="{ 'border-t bx-hairline': index > 0 }">
            <router-link :to="link.to" class="group flex items-center gap-4 px-5 py-4 transition-colors hover:bg-[color:var(--bx-surface-2)]">
              <span class="icon transition-colors group-hover:text-[color:var(--bx-accent)]"><BxIcon :name="link.icon" :size="18" /></span>
              <span class="flex-1 font-medium">{{ link.label }}</span>
              <span v-if="link.hint" class="text-xs bx-faint">{{ link.hint }}</span>
              <BxIcon name="chevron" :size="16" class="bx-faint transition-transform group-hover:translate-x-0.5" />
            </router-link>
          </li>
        </ul>

        <button type="button" class="bx-btn bx-btn-ghost bx-btn-block mt-6" @click="logout">退出登录</button>
      </template>
    </div>
  </BossShell>
</template>

<style scoped>
.account__avatar {
  display: inline-flex;
  height: 64px;
  width: 64px;
  align-items: center;
  justify-content: center;
  border-radius: 20px;
  font-family: var(--bx-font-display);
  font-size: 32px;
  color: #f7f5f1;
  background: rgba(255, 255, 255, 0.08);
  box-shadow: inset 0 0 0 1px rgba(255, 255, 255, 0.16);
}
.icon {
  display: inline-flex;
  height: 36px;
  width: 36px;
  align-items: center;
  justify-content: center;
  border-radius: 10px;
  background: var(--bx-surface-2);
  box-shadow: inset 0 0 0 1px var(--bx-line);
}
</style>
