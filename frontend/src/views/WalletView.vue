<script setup>



import SignedImage from '@/components/SignedImage.vue'
import DeliveredClaimsPanel from '@/components/wallet/DeliveredClaimsPanel.vue'
import BoosterIncomePanel from '@/components/wallet/BoosterIncomePanel.vue'
import MonthlyStatementExport from '@/components/wallet/MonthlyStatementExport.vue'
import { ref } from 'vue'
import {
  ArrowDownLeft,
  ArrowUpRight,
  Banknote,
  BarChart3,
  ChevronRight,
  CreditCard,
  Gift,
  Headphones,
  Lock,
  Plus,
  ReceiptText,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Ticket,
  TrendingUp,
  Upload,
  Wallet,
} from 'lucide-vue-next'







import { getChannelLabel, getRechargeStatusMeta, getTransactionTypeLabel, getWithdrawalStatusLabel, getWithdrawalStatusTagClass } from '@/stores/wallet'


import { formatCount, formatDateTime, formatPrice } from '@/utils/display'
import { describeRefreshRule } from '@/utils/withdrawRules'

import { useWalletPage } from '@/composables/wallet/useWalletPage'

const {
  route,
  router,
  walletStore,
  authStore,
  ordersStore,
  afterSalesStore,
  chatStore,
  withdrawalSettings,
  now,
  countdownTimer,
  balanceText,
  balanceReady,
  statCards,
  txCategory,
  txCategoryOptions,
  setTxCategory,
  transactions,
  transactionsPagination,
  myWithdrawals,
  myWithdrawalsPagination,
  myRecharges,
  myRechargesPagination,
  messageClass,
  transactionDirection,
  transactionAmountText,
  transactionAmountClass,
  handleTransactionsPage,
  handleWithdrawalsPage,
  refreshAll,
  inviteRecoveryDue,
  inviteRecoveryBusy,
  inviteRecoveryError,
  inviteRecoveryPayment,
  fetchInviteRecovery,
  repayInviteRecovery,
  reviewClaims,
  pendingReviewClaims,
  pendingSettlementClaims,
  reviewLoading,
  reviewPagination,
  fetchReviewClaims,
  handleReviewPage,
  checkoutRecharge,
  resumeCheckout,
  rechargeConfig,
  rechargeForm,
  rechargeError,
  rechargeMessage,
  submittingRecharge,
  showRechargeModal,
  RECHARGE_PRESETS,
  openRecharge,
  openRechargeWithAmount,
  closeRecharge,
  getRechargeMethodLabel,
  submitPayForm,
  validateRechargeForm,
  submitRecharge,
  handleRechargesPage,
  fetchRechargeData,
  paymentPollTimer,
  checkingPayment,
  walletMounted,
  paymentChecks,
  checkCheckoutPayment,
  resumePaymentCheck,
  depositOverview,
  canReturnHistoricalDeposit,
  depositForm,
  depositError,
  depositMessage,
  submittingDeposit,
  showDepositCard,
  depositWaitText,
  depositSettleText,
  depositTierText,
  submitDepositTransfer,
  fetchDepositData,
  depositReturnForm,
  depositReturnError,
  submittingDepositReturn,
  hasDepositBalance,
  submitDepositReturn,
  afterSaleBlockedByServer,
  afterSaleWithdrawBlocked,
  fetchAfterSaleGuard,
  pendingAfterSale,
  afterSaleAssistLoading,
  contactPlatformForAfterSale,
  bossInsights,
  bossInsightsLoading,
  supportLoading,
  supportError,
  fetchBossInsights,
  contactClubSupport,
  withdrawSectionRef,
  withdrawHighlighted,
  withdrawHighlightTimer,
  scrollToWithdraw,
  withdrawForm,
  formErrors,
  withdrawMessage,
  submittingWithdrawal,
  channelOptions,
  currentChannelDisabled,
  emptyQrcode,
  channelQrcodes,
  channelQrcode,
  QRCODE_TYPES,
  QRCODE_MAX_SIZE,
  handleQrcodeChange,
  withdrawQuotaNotice,
  withdrawalFeeRate,
  withdrawalAmountValue,
  withdrawalFeeAmount,
  withdrawalNetAmount,
  validateWithdrawForm,
  withdrawalDisabled,
  submitWithdrawal
} = useWalletPage()

const STAT_ICON_MAP = {
  available_balance: Wallet,
  frozen_balance: Lock,
  total_income: TrendingUp,
  total_withdrawn: ArrowUpRight,
  total_spent: ReceiptText,
  total_recharged: CreditCard,
}

function statIcon(field) {
  return STAT_ICON_MAP[field] || Wallet
}

const WITHDRAW_PRESETS = [50, 100, 200]

function applyWithdrawPreset(amount) {
  if (submittingWithdrawal.value) return
  withdrawForm.amount = String(amount)
  formErrors.amount = ''
}

function applyWithdrawAll() {
  if (submittingWithdrawal.value) return
  const available = Math.floor(Number(walletStore.wallet?.available_balance || 0))
  if (available >= 1) {
    withdrawForm.amount = String(available)
    formErrors.amount = ''
  }
}
</script>

<template>
  <div class="page-shell space-y-6">
    <!-- 老板端专属：黑金俱乐部会员资产卡（无提现功能） -->
    <section v-if="authStore.isBoss" class="wallet-boss-hero p-5 sm:p-7 lg:p-8">
      <div class="wallet-boss-hero__glow" aria-hidden="true" />
      <div class="relative flex flex-col gap-6 lg:flex-row lg:items-end lg:justify-between">
        <div class="space-y-4">
          <div class="flex flex-wrap items-center gap-2.5">
            <p class="text-xs font-medium tracking-[0.18em] text-[#f3dfb0]/80">俱乐部会员资金中心</p>
            <span class="wallet-boss-trust">
              <ShieldCheck :size="12" class="text-[#f3dfb0]" aria-hidden="true" />
              平台全额托管 · 验收后结算
            </span>
          </div>

          <div>
            <p class="text-xs tracking-[0.06em] text-[#f7f5f1]/60">可用余额</p>
            <p class="mt-1 flex items-baseline gap-1.5" :aria-busy="walletStore.walletLoading">
              <span v-if="walletStore.wallet" class="text-2xl font-medium text-[#f3dfb0]">¥</span>
              <span class="text-4xl font-bold tracking-tight tabular-nums text-[#f7f5f1] sm:text-5xl">
                {{ walletStore.wallet ? balanceText('available_balance').replace(/^(?:CN)?[¥￥]\s*/, '') : '—' }}
              </span>
            </p>
          </div>

          <div class="flex flex-wrap items-center gap-2.5">
            <button
              v-if="rechargeConfig.enabled"
              type="button"
              class="wallet-boss-cta"
              @click="openRecharge"
            >
              <Plus :size="16" aria-hidden="true" />
              <span>立即充值</span>
            </button>
            <button
              v-else
              type="button"
              class="wallet-boss-cta"
              :disabled="supportLoading"
              @click="contactClubSupport"
            >
              <Headphones :size="16" aria-hidden="true" />
              <span>{{ supportLoading ? '连接中…' : '联系客服充值' }}</span>
            </button>
            <router-link :to="{ name: 'home' }" class="wallet-boss-cta-ghost">
              <Sparkles :size="15" aria-hidden="true" />
              <span>去点单</span>
            </router-link>
            <router-link :to="{ name: 'my-order-analytics' }" class="wallet-boss-cta-ghost">
              <BarChart3 :size="15" aria-hidden="true" />
              <span>消费统计</span>
            </router-link>
            <router-link
              v-if="resumeCheckout"
              class="wallet-boss-cta-ghost"
              :to="{ name: 'boss-checkout', params: { id: resumeCheckout.productId }, query: { resume: '1' } }"
            >返回结算</router-link>
            <router-link
              v-if="canReturnHistoricalDeposit"
              :to="{ name: 'deposit' }"
              class="wallet-boss-cta-ghost"
            >退回历史保证金</router-link>
          </div>

          <p v-if="supportError" class="text-xs text-[#ffb4a2]" role="alert">{{ supportError }}</p>
        </div>

        <div class="grid w-full grid-cols-3 gap-2 sm:gap-3 lg:max-w-[460px]" :aria-busy="walletStore.walletLoading">
          <article class="wallet-boss-kpi min-w-0">
            <p class="truncate text-[11px] tracking-[0.04em] text-[#f7f5f1]/60">订单托管中</p>
            <p class="mt-2 truncate text-[15px] font-semibold tabular-nums text-[#f3dfb0] sm:text-xl">{{ balanceText('frozen_balance') }}</p>
          </article>
          <article class="wallet-boss-kpi min-w-0">
            <p class="truncate text-[11px] tracking-[0.04em] text-[#f7f5f1]/60">累计消费</p>
            <p class="mt-2 truncate text-[15px] font-semibold tabular-nums text-[#f7f5f1] sm:text-xl">{{ balanceText('total_spent') }}</p>
          </article>
          <article class="wallet-boss-kpi min-w-0">
            <p class="truncate text-[11px] tracking-[0.04em] text-[#f7f5f1]/60">累计充值</p>
            <p class="mt-2 truncate text-[15px] font-semibold tabular-nums text-[#9fe3c0] sm:text-xl">{{ balanceText('total_recharged') }}</p>
          </article>
        </div>
      </div>
      <p v-if="walletStore.walletError || walletStore.walletLoading" class="relative mt-4 text-sm text-[#f7f5f1]/70" role="status">
        {{ walletStore.walletLoading ? '正在读取余额…' : '余额暂时无法读取。' }}
        <template v-if="walletStore.walletUpdatedAt">上次更新 {{ formatDateTime(walletStore.walletUpdatedAt) }}。</template>
        <button v-if="walletStore.walletError && !walletStore.walletLoading" type="button" class="underline text-[#f3dfb0]" @click="walletStore.fetchWallet()">重试读取余额</button>
      </p>
    </section>

    <!-- 打手/管理员：保留原资金中心 Hero 与提现快捷入口 -->
    <section v-else class="wallet-hero p-5 sm:p-6 lg:p-8">
      <div class="flex flex-col gap-6 lg:flex-row lg:items-center lg:justify-between">
        <div class="space-y-3 lg:min-w-[240px] lg:shrink-0">
          <div class="flex flex-wrap items-center gap-2.5">
            <p class="eyebrow">资金中心</p>
            <span class="inline-flex items-center gap-1 rounded-full border border-line-1 bg-surface-2 px-2.5 py-0.5 text-[11px] font-medium text-ink-2">
              <ShieldCheck :size="12" class="text-success" aria-hidden="true" />
              资金平台托管 · 账目实时可查
            </span>
          </div>
          <h1 class="section-title">我的钱包</h1>
          <div class="flex flex-wrap items-center gap-2.5">
            <router-link v-if="canReturnHistoricalDeposit" :to="{ name: 'deposit' }" class="btn-secondary min-h-[44px] !px-6">退回历史保证金</router-link>
            <router-link v-if="resumeCheckout" class="btn-secondary" :to="{ name: 'boss-checkout', params: { id: resumeCheckout.productId }, query: { resume: '1' } }">返回结算</router-link>
            <button
              v-if="rechargeConfig.enabled"
              type="button"
              class="btn-primary inline-flex min-h-[44px] items-center gap-1.5 !px-6"
              @click="openRecharge"
            >
              <Plus :size="16" aria-hidden="true" />
              <span>充值</span>
            </button>
            <button
              type="button"
              class="btn-secondary min-h-[44px] !px-6"
              @click="scrollToWithdraw"
            >
              提现
            </button>
          </div>
          <!-- 后台没配置在线充值时给出去路 -->
          <p v-if="!rechargeConfig.enabled && !authStore.isAdmin" class="text-sm text-ink-2">
            在线充值暂未开放，如需充值请联系管理员。
          </p>
        </div>

        <!-- 手机 2×2 统计卡，桌面端一行四张 -->
        <div class="grid w-full grid-cols-2 gap-3 sm:gap-4 xl:grid-cols-4" :aria-busy="walletStore.walletLoading">
          <article
            v-for="card in statCards"
            :key="card.field"
            class="wallet-stat-card"
            :class="{ 'wallet-stat-card--primary': card.field === 'available_balance' }"
          >
            <div class="flex items-center justify-between gap-2">
              <p class="text-xs font-medium tracking-[0.06em] text-ink-2">{{ card.label }}</p>
              <span class="wallet-stat-icon" aria-hidden="true">
                <component :is="statIcon(card.field)" :size="14" :stroke-width="1.8" />
              </span>
            </div>
            <p class="mt-2.5 text-xl font-bold tracking-tight tabular-nums sm:text-2xl" :class="card.valueClass">{{ balanceText(card.field) }}</p>
          </article>
        </div>
      </div>
      <p v-if="walletStore.walletError || walletStore.walletLoading" class="mt-3 text-sm text-ink-2" role="status">
        {{ walletStore.walletLoading ? '正在读取余额…' : '余额暂时无法读取。' }}
        <template v-if="walletStore.walletUpdatedAt">上次更新 {{ formatDateTime(walletStore.walletUpdatedAt) }}。</template>
        <button v-if="walletStore.walletError && !walletStore.walletLoading" type="button" class="underline" @click="walletStore.fetchWallet()">重试读取余额</button>
      </p>
    </section>

    <!-- 老板端：快捷充值与俱乐部保障 -->
    <section v-if="authStore.isBoss && rechargeConfig.enabled" class="surface-card p-5 sm:p-6">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 class="text-lg font-semibold text-ink-1">快捷充值</h2>
          <p class="mt-0.5 text-xs text-ink-2">余额仅用于俱乐部下单、打赏，下单时自动托管、确认验收后才结算给达人。</p>
        </div>
        <button type="button" class="btn-ghost !px-3 !py-1.5 text-xs" @click="openRecharge">自定义金额</button>
      </div>
      <div class="mt-4 grid grid-cols-3 gap-2.5 sm:grid-cols-6">
        <button
          v-for="preset in RECHARGE_PRESETS"
          :key="`boss-rc-${preset}`"
          type="button"
          class="wallet-preset-tile"
          @click="openRechargeWithAmount(preset)"
        >
          <span class="text-base font-bold">¥{{ preset }}</span>
          <span class="text-[11px] text-ink-3">即时到账</span>
        </button>
        <button type="button" class="wallet-preset-tile" @click="openRecharge">
          <span class="text-sm font-semibold">其他金额</span>
          <span class="text-[11px] text-ink-3">最低 ¥{{ rechargeConfig.min_amount }}</span>
        </button>
      </div>
    </section>

    <section v-else-if="authStore.isBoss" class="surface-card p-5 sm:p-6">
      <div class="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div class="space-y-1">
          <h2 class="text-lg font-semibold text-ink-1">余额充值与资金保障</h2>
          <p class="text-sm text-ink-2">在线自助充值暂未开放，请联系俱乐部客服办理充值；如需核对或退回账户余额，也可直接发起客服沟通。</p>
        </div>
        <button
          type="button"
          class="btn-primary inline-flex min-h-[44px] shrink-0 items-center justify-center gap-1.5 !px-5"
          :disabled="supportLoading"
          @click="contactClubSupport"
        >
          <Headphones :size="15" aria-hidden="true" />
          <span>{{ supportLoading ? '连接中…' : '联系俱乐部客服' }}</span>
        </button>
      </div>
      <p v-if="supportError" class="mt-2 text-xs text-danger" role="alert">{{ supportError }}</p>
    </section>

    <!-- 老板端：会员权益与托管订单总览 -->
    <section v-if="authStore.isBoss" class="grid gap-4 md:grid-cols-3" :aria-busy="bossInsightsLoading">
      <router-link :to="{ name: 'boss-coupons' }" class="wallet-perk-card group">
        <div class="flex items-start justify-between gap-3">
          <span class="wallet-perk-icon" aria-hidden="true"><Ticket :size="18" /></span>
          <ChevronRight :size="16" class="text-ink-3 transition-transform group-hover:translate-x-0.5" aria-hidden="true" />
        </div>
        <div>
          <p class="text-sm font-semibold text-ink-1">我的优惠券</p>
          <p class="mt-1 flex flex-wrap items-center gap-2 text-xs text-ink-2 tabular-nums">
            <span>{{ bossInsights.unusedCoupons }} 张可用</span>
            <span v-if="bossInsights.claimableCoupons > 0" class="tag !bg-warning-soft !text-warning">{{ bossInsights.claimableCoupons }} 张可领</span>
          </p>
        </div>
      </router-link>

      <router-link :to="{ name: 'boss-invite' }" class="wallet-perk-card group">
        <div class="flex items-start justify-between gap-3">
          <span class="wallet-perk-icon" aria-hidden="true"><Gift :size="18" /></span>
          <ChevronRight :size="16" class="text-ink-3 transition-transform group-hover:translate-x-0.5" aria-hidden="true" />
        </div>
        <div>
          <p class="text-sm font-semibold text-ink-1">邀请好友返利</p>
          <p class="mt-1 text-xs text-ink-2 tabular-nums">
            已邀 {{ bossInsights.invited }} 人 · 返利 {{ bossInsights.rewarded }} 单
          </p>
        </div>
      </router-link>

      <router-link :to="{ name: 'orders', query: { tab: 'published' } }" class="wallet-perk-card group">
        <div class="flex items-start justify-between gap-3">
          <span class="wallet-perk-icon" aria-hidden="true"><ShieldCheck :size="18" /></span>
          <ChevronRight :size="16" class="text-ink-3 transition-transform group-hover:translate-x-0.5" aria-hidden="true" />
        </div>
        <div>
          <p class="text-sm font-semibold text-ink-1">托管中订单</p>
          <p class="mt-1 flex flex-wrap items-center gap-2 text-xs text-ink-2 tabular-nums">
            <span>{{ bossInsights.activeOrders }} 笔进行中</span>
            <span v-if="bossInsights.pendingConfirm > 0" class="tag !bg-info-soft !text-info">{{ bossInsights.pendingConfirm }} 笔待确认</span>
          </p>
        </div>
      </router-link>
    </section>

    <section v-if="inviteRecoveryDue > 0" class="message-warning space-y-3" role="status">
      <p>邀请返利待退还 {{ formatPrice(inviteRecoveryDue) }}。好友首单已退款，对应已使用返利需追回；钱包会保留这部分金额。</p>
      <button type="button" class="btn-secondary" :disabled="inviteRecoveryBusy || inviteRecoveryPayment <= 0 || walletStore.walletLoading" @click="repayInviteRecovery">
        {{ inviteRecoveryBusy ? '处理中…' : `用余额偿还${inviteRecoveryPayment > 0 ? ` ${formatPrice(inviteRecoveryPayment)}` : ''}` }}
      </button>
      <p v-if="inviteRecoveryPayment <= 0" class="text-sm">暂无可用于偿还的余额，充值后可继续偿还。</p>
      <p v-if="inviteRecoveryError" class="text-sm text-danger" role="alert">{{ inviteRecoveryError }}</p>
    </section>

    <!-- 审核中订单：已交付汇报、等待订单发布人审核打款的接单记录 -->
    <DeliveredClaimsPanel v-if="authStore.isBooster" :claims="reviewClaims" :loading="reviewLoading" :pagination="reviewPagination" :now="now" @page="handleReviewPage" />

    <!-- 打手收入与保证金权益全宽展示，避免挤进提现双栏网格导致月报列折行 -->
    <BoosterIncomePanel v-if="authStore.isBooster" />

    <section v-if="authStore.isBooster && showDepositCard" class="surface-card border-primary/30 p-4 sm:p-6 lg:p-8">
      <div class="flex items-center justify-between gap-4">
        <div>
          <h2 class="text-2xl font-semibold text-ink-1">保证金权益</h2>
          <p class="mt-1 text-sm text-ink-2">余额越充足，接单等待越短、结账越快。</p>
        </div>
        <router-link :to="{ name: 'deposit' }" class="btn-primary !px-4 !py-2 text-sm">查看权益 →</router-link>
      </div>

      <div class="mt-6 grid gap-4 sm:grid-cols-3">
        <article class="info-tile !p-4">
          <p class="text-xs uppercase tracking-[0.16em] text-ink-2">保证金余额</p>
          <p class="mt-2 text-xl font-semibold tabular-nums text-ink-1">{{ formatPrice(depositOverview?.deposit_balance) }}</p>
        </article>
        <article class="info-tile !p-4">
          <p class="text-xs uppercase tracking-[0.16em] text-ink-2">当前档位</p>
          <p class="mt-2 text-xl font-semibold tabular-nums text-ink-1">{{ depositTierText }}</p>
        </article>
        <article class="info-tile !p-4">
          <p class="text-xs uppercase tracking-[0.16em] text-ink-2">可用余额</p>
          <p class="mt-2 text-xl font-semibold tabular-nums text-ink-1">{{ formatPrice(depositOverview?.available_balance) }}</p>
        </article>
      </div>

      <p class="mt-4 text-sm text-ink-2">
        当前档位权益：接单等待 <span class="font-semibold text-ink-1">{{ depositWaitText }}</span>
        · 接单免冻结赔付金 <span class="font-semibold text-ink-1">{{ depositOverview?.exempt_compensation ? '是' : '否' }}</span>
        · 结账时效 <span class="font-semibold text-ink-1">{{ depositSettleText }}</span>
      </p>

      <div v-if="depositMessage.text" class="mt-4" :class="messageClass(depositMessage.type)">
        {{ depositMessage.text }}
      </div>

      <div class="mt-6 grid max-w-3xl gap-6 sm:grid-cols-2">
        <form v-if="authStore.isBooster && depositOverview?.enabled && !depositOverview?.return_only" class="grid content-start gap-3" @submit.prevent="submitDepositTransfer">
          <div>
            <label class="label" for="deposit-amount">转入保证金（元）</label>
            <input
              id="deposit-amount"
              v-model="depositForm.amount"
              type="number"
              min="0.01"
              step="0.01"
              class="input min-h-[44px]"
              :class="{ 'input-error': depositError }"
              placeholder="例如 100"
            />
            <p v-if="depositError" class="mt-2 text-xs text-danger">{{ depositError }}</p>
            <p class="helper-text">从可用余额转入，转入后即冻结。</p>
          </div>
          <button
            class="btn-primary min-h-[44px]"
            :disabled="submittingDeposit || walletStore.depositSubmitting"
          >
            {{ submittingDeposit ? '转入中...' : '转入保证金' }}
          </button>
        </form>
        <p v-else class="text-sm text-ink-3">保证金功能未开启，暂时不能缴纳。</p>

        <form v-if="hasDepositBalance" class="grid content-start gap-3" @submit.prevent="submitDepositReturn">
          <div>
            <label class="label" for="deposit-return-amount">转回余额（元）</label>
            <input
              id="deposit-return-amount"
              v-model="depositReturnForm.amount"
              type="number"
              min="0.01"
              step="0.01"
              class="input min-h-[44px]"
              :class="{ 'input-error': depositReturnError }"
              :disabled="!depositOverview?.can_return"
              placeholder="例如 100"
            />
            <p v-if="depositReturnError" class="mt-2 text-xs text-danger">{{ depositReturnError }}</p>
            <p v-if="!depositOverview?.can_return && depositOverview?.return_block_reason" class="mt-2 text-xs text-warning">
              {{ depositOverview.return_block_reason }}
            </p>
            <p v-else class="helper-text">
              转回后保证金减少，档位权益会随之变化。最后一单完结后冷却
              {{ depositOverview?.return_cooldown_days ?? 7 }} 天即可转回。
            </p>
          </div>
          <button
            class="btn-secondary min-h-[44px]"
            :disabled="!depositOverview?.can_return || submittingDepositReturn || walletStore.depositSubmitting"
          >
            {{ submittingDepositReturn ? '转回中...' : '转回余额' }}
          </button>
        </form>
      </div>
    </section>

    <div class="wallet-grid" :class="{ 'wallet-grid--single': authStore.isBoss }">
    <section
      v-if="!authStore.isBoss"
      id="withdraw-section"
      ref="withdrawSectionRef"
      class="surface-card scroll-mt-24 p-4 transition-shadow duration-base sm:p-6 lg:p-8"
      :class="{ 'ring-2 ring-primary/40': withdrawHighlighted }"
    >
      <div class="flex items-center justify-between gap-4">
        <h2 class="text-2xl font-semibold text-ink-1">申请提现</h2>
        <button class="btn-secondary inline-flex items-center gap-1.5 !px-4 !py-2 text-sm" :disabled="walletStore.walletLoading" @click="refreshAll">
          <RefreshCw :size="14" aria-hidden="true" />
          <span>刷新</span>
        </button>
      </div>

      <div v-if="withdrawMessage.text" class="mt-4" :class="messageClass(withdrawMessage.type)">
        {{ withdrawMessage.text }}
      </div>

      <div v-if="withdrawQuotaNotice.text" class="message-info mt-4">{{ withdrawQuotaNotice.text }}</div>

      <!-- 售后进行中冻结提现：与提现机会提示同款位置/样式 -->
      <div v-if="afterSaleWithdrawBlocked" class="message-warning mt-4">有待处理的售后。如涉及退款，提现后需保留相应金额。<button
        v-if="pendingAfterSale"
        type="button"
        class="btn-ghost ml-2 !px-3 !py-1 !text-xs"
        :disabled="afterSaleAssistLoading"
        @click="contactPlatformForAfterSale"
      >
        {{ afterSaleAssistLoading ? '打开中...' : '联系平台协助处理' }}
      </button></div>

      <form class="mt-6 grid gap-5 lg:grid-cols-2" @submit.prevent="submitWithdrawal">
        <div>
          <label class="label" for="withdraw-amount">提现金额（元）</label>
          <input
            id="withdraw-amount"
            v-model="withdrawForm.amount"
            :disabled="submittingWithdrawal"
            type="number"
            min="1"
            step="1"
            class="input tabular-nums"
            :class="{ 'input-error': formErrors.amount }"
            placeholder="最低 1 元，需为整数"
            @input="formErrors.amount = ''"
          />
          <div class="mt-2 flex flex-wrap items-center gap-1.5">
            <button
              v-for="preset in WITHDRAW_PRESETS"
              :key="preset"
              type="button"
              class="wallet-quick-chip"
              :disabled="submittingWithdrawal"
              @click="applyWithdrawPreset(preset)"
            >
              ¥{{ preset }}
            </button>
            <button
              type="button"
              class="wallet-quick-chip"
              :disabled="submittingWithdrawal || Math.floor(Number(walletStore.wallet?.available_balance || 0)) < 1"
              @click="applyWithdrawAll"
            >
              全部可提
            </button>
          </div>
          <p v-if="formErrors.amount" class="mt-2 text-xs text-danger">{{ formErrors.amount }}</p>
        </div>

        <!-- 手续费明细：仅后台配置了费率时显示，提交前让用户看清楚实际到账 -->
        <div
          v-if="withdrawalFeeRate > 0 && withdrawalAmountValue > 0"
          class="rounded-tile border border-line-1 bg-surface-2 p-4 text-sm lg:col-span-2"
        >
          <div class="flex items-center justify-between gap-3">
            <span class="text-ink-2">提现金额</span>
            <span class="tabular-nums text-ink-1">{{ formatPrice(withdrawalAmountValue) }}</span>
          </div>
          <div class="mt-2 flex items-center justify-between gap-3">
            <span class="text-ink-2">手续费（{{ withdrawalFeeRate }}%）</span>
            <span class="tabular-nums text-warning">-{{ formatPrice(withdrawalFeeAmount) }}</span>
          </div>
          <div class="mt-2 flex items-center justify-between gap-3 border-t border-line-1 pt-2">
            <span class="font-semibold text-ink-1">实际到账</span>
            <span class="font-semibold tabular-nums text-price">{{ formatPrice(withdrawalNetAmount) }}</span>
          </div>
        </div>

        <div>
          <label class="label" for="withdraw-channel">收款渠道</label>
          <select id="withdraw-channel" v-model="withdrawForm.channel" class="input" :disabled="submittingWithdrawal">
            <option v-for="channel in channelOptions" :key="channel.value" :value="channel.value" :disabled="!channel.enabled">
              {{ channel.label }}
            </option>
          </select>
          <div v-if="currentChannelDisabled" class="message-error mt-2">该收款渠道暂未开放，请选择其他渠道</div>
        </div>

        <div>
          <label class="label" for="withdraw-account-name">收款人姓名</label>
          <input
            id="withdraw-account-name"
            v-model="withdrawForm.account_name"
            :disabled="submittingWithdrawal"
            type="text"
            class="input"
            :class="{ 'input-error': formErrors.account_name }"
            placeholder="请填写实名收款人"
          />
          <p v-if="formErrors.account_name" class="mt-2 text-xs text-danger">{{ formErrors.account_name }}</p>
        </div>

        <div>
          <label class="label" for="withdraw-account-no">收款账号</label>
          <input
            id="withdraw-account-no"
            v-model="withdrawForm.account_no"
            :disabled="submittingWithdrawal"
            type="text"
            class="input"
            :class="{ 'input-error': formErrors.account_no }"
            :placeholder="withdrawForm.channel === 'BANK' ? '银行卡号' : '支付宝 / 微信账号'"
          />
          <p v-if="formErrors.account_no" class="mt-2 text-xs text-danger">{{ formErrors.account_no }}</p>
        </div>

        <div v-if="channelQrcode" :key="withdrawForm.channel" class="lg:col-span-2">
          <label class="label" for="withdraw-qrcode">{{ getChannelLabel(withdrawForm.channel) }}收款二维码（可选）</label>
          <div v-if="channelQrcode.image" class="flex flex-wrap items-center gap-4">
            <SignedImage
              :raw-url="channelQrcode.image.url"
              alt="收款二维码"
              class="h-24 w-24 rounded-tile border border-line-1 bg-surface-2 object-cover"
            />
            <button type="button" class="btn-secondary min-h-[44px] !px-4 !py-2" :disabled="submittingWithdrawal" @click="channelQrcode.image = null">
              删除二维码
            </button>
          </div>
          <label
            v-else
            for="withdraw-qrcode"
            class="upload-drop-trigger"
            :class="{ 'upload-drop-trigger--disabled': channelQrcode.uploading || submittingWithdrawal }"
          >
            <Upload :size="16" aria-hidden="true" />
            <span>{{ channelQrcode.uploading ? '二维码上传中…' : `上传${getChannelLabel(withdrawForm.channel)}收款二维码` }}</span>
            <input
              id="withdraw-qrcode"
              type="file"
              accept="image/png,image/jpeg,image/webp"
              class="sr-only"
              :disabled="channelQrcode.uploading || submittingWithdrawal"
              @change="handleQrcodeChange"
            />
          </label>
          <p class="mt-1.5 text-xs text-ink-3">各渠道分别保存收款码。支持 PNG、JPEG、WebP，最大 10MB。</p>
          <p v-if="channelQrcode.uploading" class="mt-2 text-sm text-primary" role="status">二维码上传中…</p>
          <p v-if="channelQrcode.error" class="mt-2 text-xs text-danger" role="alert">{{ channelQrcode.error }}</p>
        </div>

        <div class="lg:col-span-2">
          <p v-if="!balanceReady" class="mb-2 text-sm text-ink-2" role="status">
            {{ walletStore.walletLoading ? '正在确认可提现余额…' : '读取可用余额后即可申请提现。' }}
            <button v-if="walletStore.walletError && !walletStore.walletLoading" type="button" class="underline" @click="walletStore.fetchWallet()">重新读取</button>
          </p>
          <button class="btn-primary w-full py-3 sm:w-auto sm:!px-10" :disabled="withdrawalDisabled">
            {{ submittingWithdrawal ? '提交中...' : '提交申请' }}
          </button>
          <p class="helper-text">
            <template v-if="walletStore.quota && !withdrawQuotaNotice.blocked">当前有 1 次提现机会，{{ describeRefreshRule(walletStore.quota) }}；</template>提交后申请金额将进入冻结状态，管理员审核通过后按实际到账金额打款。
          </p>
        </div>
      </form>
    </section>

    <section v-if="!authStore.isBoss" class="surface-card p-4 sm:p-6 lg:p-8">
      <h2 class="text-2xl font-semibold text-ink-1">我的提现记录</h2>

      <div v-if="walletStore.myWithdrawalsLoading" class="mt-6 space-y-3" aria-busy="true">
        <div v-for="n in 3" :key="`wd-skeleton-${n}`" class="info-tile flex items-center justify-between gap-4">
          <div class="skeleton-line h-4 w-40"></div>
          <div class="skeleton-line h-6 w-20"></div>
        </div>
      </div>

      <div v-else-if="!myWithdrawals.length" class="empty-state mt-6">
        <div class="empty-state__icon" aria-hidden="true"><Banknote :size="22" class="text-ink-3" /></div>
        <h3 class="empty-state__title">暂无提现记录</h3>
        <p class="empty-state__copy">提交提现申请后，审核进度会显示在这里。</p>
      </div>

      <div v-else class="mt-6 space-y-3">
        <article
          v-for="item in myWithdrawals"
          :key="item.id"
          class="info-tile !p-5 transition-colors duration-base hover:border-line-2 hover:bg-surface-3"
        >
          <div class="flex flex-wrap items-start justify-between gap-4">
            <div class="space-y-2">
              <p class="text-xl font-semibold tabular-nums text-price">{{ formatPrice(item.amount) }}</p>
              <p v-if="Number(item.fee_amount) > 0" class="text-xs tabular-nums text-ink-2">
                手续费 {{ formatPrice(item.fee_amount) }}（{{ Number(item.fee_rate) }}%）· 实际到账 {{ formatPrice(item.net_amount) }}
              </p>
              <p class="text-sm text-ink-2">
                {{ getChannelLabel(item.channel) }} · {{ item.account_name || '-' }} · <span class="font-mono text-xs">{{ item.account_no || '-' }}</span>
              </p>
              <p class="text-xs tabular-nums text-ink-3">申请于 {{ formatDateTime(item.created_at) }}</p>
            </div>

            <div class="flex flex-col items-end gap-2">
              <span :class="['tag', getWithdrawalStatusTagClass(item.status)]">
                {{ item.in_transit_at && ['PENDING', 'APPROVED'].includes(item.status) ? '渠道代付在途' : getWithdrawalStatusLabel(item.status) }}
              </span>
              <p v-if="item.paid_at" class="text-xs tabular-nums text-ink-3">打款于 {{ formatDateTime(item.paid_at) }}</p>
            </div>
          </div>

          <div
            v-if="item.status === 'REJECTED' && item.reject_reason"
            class="message-error mt-4"
          >
            驳回原因：{{ item.reject_reason }}
          </div>

          <div
            v-if="item.payment_reference && ['APPROVED', 'PAID'].includes(item.status)"
            class="message-info mt-4 font-mono text-xs"
          >
            打款流水号：{{ item.payment_reference }}
          </div>
        </article>
      </div>

      <div v-if="myWithdrawalsPagination.pages > 1" class="mt-6 flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <p class="text-sm text-ink-2">
          {{ myWithdrawalsPagination.page }} / {{ myWithdrawalsPagination.pages }} · {{ formatCount(myWithdrawalsPagination.total) }} 条
        </p>
        <div class="flex items-center gap-2">
          <button class="btn-secondary !px-4 !py-2" :disabled="myWithdrawalsPagination.page <= 1" @click="handleWithdrawalsPage(myWithdrawalsPagination.page - 1)">上一页</button>
          <button class="btn-secondary !px-4 !py-2" :disabled="myWithdrawalsPagination.page >= myWithdrawalsPagination.pages" @click="handleWithdrawalsPage(myWithdrawalsPagination.page + 1)">下一页</button>
        </div>
      </div>
    </section>

    <section class="surface-card wallet-grid__full p-4 sm:p-6 lg:p-8">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <h2 class="text-2xl font-semibold text-ink-1">资金流水</h2>
        <button class="btn-ghost inline-flex items-center gap-1.5 !px-4 !py-2 text-sm" :disabled="walletStore.transactionsLoading" @click="refreshAll">
          <RefreshCw :size="14" aria-hidden="true" />
          <span>刷新</span>
        </button>
      </div>

      <MonthlyStatementExport v-if="!authStore.isAdmin" />

      <div class="mt-4 flex flex-wrap items-center gap-2" role="tablist" aria-label="流水分类">
        <button
          v-for="opt in txCategoryOptions"
          :key="opt.value"
          type="button"
          role="tab"
          class="wallet-filter-pill"
          :class="{ 'wallet-filter-pill--active': txCategory === opt.value }"
          :aria-selected="txCategory === opt.value"
          @click="setTxCategory(opt.value)"
        >
          {{ opt.label }}
        </button>
      </div>

      <div v-if="walletStore.transactionsLoading" class="mt-6 space-y-3" aria-busy="true">
        <div v-for="n in 4" :key="`tx-skeleton-${n}`" class="info-tile flex items-center justify-between gap-4">
          <div class="skeleton-line h-4 w-32"></div>
          <div class="skeleton-line h-4 w-24"></div>
        </div>
      </div>

      <div v-else-if="!transactions.length" class="empty-state mt-6">
        <div class="empty-state__icon" aria-hidden="true"><ReceiptText :size="22" class="text-ink-3" /></div>
        <h3 class="empty-state__title">暂无流水记录</h3>
        <p class="empty-state__copy">{{ authStore.isBoss ? '充值入账、点单消费、打赏和售后退款都会记录在这里。' : '接单收入、提现和调账都会记录在这里。' }}</p>
      </div>

      <div v-else class="mt-6 space-y-2.5">
        <article
          v-for="item in transactions"
          :key="item.id"
          class="info-tile flex flex-col gap-2.5 !p-4 transition-colors duration-base hover:border-line-2 hover:bg-surface-3 sm:flex-row sm:items-center sm:justify-between sm:gap-x-6"
        >
          <div class="flex min-w-0 items-center gap-3">
            <span
              class="wallet-tx-icon"
              :class="transactionDirection(item) === 'in' ? 'wallet-tx-icon--in' : 'wallet-tx-icon--out'"
              aria-hidden="true"
            >
              <ArrowDownLeft v-if="transactionDirection(item) === 'in'" :size="16" />
              <ArrowUpRight v-else :size="16" />
            </span>
            <div class="min-w-0">
              <div class="flex flex-wrap items-center gap-2">
                <span class="tag flex-none">{{ getTransactionTypeLabel(item.type) }}</span>
                <router-link
                  v-if="item.order_id"
                  :to="{ name: 'order-detail', params: { id: item.order_id } }"
                  class="rounded-md border border-line-1 bg-surface-2 px-1.5 py-0.5 font-mono text-[11px] text-ink-2 transition-colors hover:border-primary hover:text-primary"
                >#{{ item.order_id }}</router-link>
                <p class="truncate text-sm text-ink-2">{{ item.remark || '—' }}</p>
              </div>
              <p class="mt-1 text-xs tabular-nums text-ink-3 sm:hidden">{{ formatDateTime(item.created_at) }}</p>
            </div>
          </div>

          <!-- 手机：变动后余额靠右；桌面：时间与金额横排 -->
          <div class="flex items-end justify-end gap-3 sm:items-center sm:gap-x-6">
            <p class="hidden text-xs tabular-nums text-ink-3 sm:block">{{ formatDateTime(item.created_at) }}</p>
            <div class="text-right">
              <p class="text-lg font-semibold tabular-nums" :class="transactionAmountClass(item)">
                {{ transactionAmountText(item) }}
              </p>
              <p class="mt-0.5 text-xs tabular-nums text-ink-3">变动后 {{ formatPrice(item.balance_after) }}</p>
            </div>
          </div>
        </article>
      </div>

      <div v-if="transactionsPagination.pages > 1" class="mt-6 flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <p class="text-sm text-ink-2">
          {{ transactionsPagination.page }} / {{ transactionsPagination.pages }} · {{ formatCount(transactionsPagination.total) }} 条
        </p>
        <div class="flex items-center gap-2">
          <button class="btn-secondary !px-4 !py-2" :disabled="transactionsPagination.page <= 1" @click="handleTransactionsPage(transactionsPagination.page - 1)">上一页</button>
          <button class="btn-secondary !px-4 !py-2" :disabled="transactionsPagination.page >= transactionsPagination.pages" @click="handleTransactionsPage(transactionsPagination.page + 1)">下一页</button>
        </div>
      </div>
    </section>

    <section v-if="rechargeConfig.enabled || myRecharges.length" class="surface-card wallet-grid__full p-4 sm:p-6 lg:p-8">
      <h2 class="text-2xl font-semibold text-ink-1">我的充值记录</h2>

      <div v-if="walletStore.myRechargesLoading" class="mt-6 space-y-3" aria-busy="true">
        <div v-for="n in 3" :key="`rc-skeleton-${n}`" class="info-tile flex items-center justify-between gap-4">
          <div class="skeleton-line h-4 w-40"></div>
          <div class="skeleton-line h-6 w-20"></div>
        </div>
      </div>

      <div v-else-if="!myRecharges.length" class="empty-state mt-6">
        <div class="empty-state__icon" aria-hidden="true"><CreditCard :size="22" class="text-ink-3" /></div>
        <h3 class="empty-state__title">暂无充值记录</h3>
        <p class="empty-state__copy">充值订单创建后，支付状态会显示在这里。</p>
      </div>

      <div v-else class="mt-6 grid gap-3 md:grid-cols-2">
        <article
          v-for="item in myRecharges"
          :key="item.id"
          class="info-tile !p-5 transition-colors duration-base hover:border-line-2 hover:bg-surface-3"
        >
          <div class="flex flex-wrap items-start justify-between gap-4">
            <div class="space-y-2">
              <p class="text-xl font-semibold tabular-nums text-price">{{ formatPrice(item.amount) }}</p>
              <p class="text-sm text-ink-2">
                {{ getRechargeMethodLabel(item.payment_method) }} · 单号 <span class="font-mono text-xs">{{ item.trade_no || '-' }}</span>
              </p>
              <p class="text-xs tabular-nums text-ink-3">创建于 {{ formatDateTime(item.created_at) }}</p>
            </div>

            <div class="flex flex-col items-end gap-2">
              <span :class="['tag', getRechargeStatusMeta(item.status).tagClass]">
                {{ getRechargeStatusMeta(item.status).label }}
              </span>
              <p v-if="item.paid_at" class="text-xs tabular-nums text-ink-3">到账于 {{ formatDateTime(item.paid_at) }}</p>
            </div>
          </div>
        </article>
      </div>

      <div v-if="myRechargesPagination.pages > 1" class="mt-6 flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <p class="text-sm text-ink-2">
          {{ myRechargesPagination.page }} / {{ myRechargesPagination.pages }} · {{ formatCount(myRechargesPagination.total) }} 条
        </p>
        <div class="flex items-center gap-2">
          <button class="btn-secondary !px-4 !py-2" :disabled="myRechargesPagination.page <= 1" @click="handleRechargesPage(myRechargesPagination.page - 1)">上一页</button>
          <button class="btn-secondary !px-4 !py-2" :disabled="myRechargesPagination.page >= myRechargesPagination.pages" @click="handleRechargesPage(myRechargesPagination.page + 1)">下一页</button>
        </div>
      </div>
    </section>
    </div>

    <!-- 充值弹窗：点「充值」按钮后在这里填写金额与支付方式 -->
    <teleport to="body">
      <div v-if="showRechargeModal" class="modal-scrim modal-scrim--sheet" @click.self="closeRecharge">
        <div class="modal-card modal-sheet !max-w-[440px]" role="dialog" aria-modal="true" aria-label="充值">
          <div class="flex items-center justify-between gap-3">
            <h3 class="text-lg font-semibold text-ink-1">充值</h3>
            <button type="button" class="btn-ghost !min-h-[44px] !px-3" :disabled="submittingRecharge" @click="closeRecharge">关闭</button>
          </div>

          <p class="mt-1 text-sm text-ink-3">
            {{ walletStore.walletError && walletStore.wallet ? '上次读取余额' : '当前余额' }} {{ balanceText('available_balance') }}，充值后自动计入可用余额。
          </p>

          <div v-if="rechargeMessage.text" class="mt-4" :class="messageClass(rechargeMessage.type)">
            {{ rechargeMessage.text }}
          </div>

          <form class="mt-5 grid gap-5" @submit.prevent="submitRecharge">
            <div>
              <label class="label" for="recharge-amount">充值金额（元）</label>
              <input
                id="recharge-amount"
                v-model="rechargeForm.amount"
                type="number"
                :min="rechargeConfig.min_amount"
                step="0.01"
                class="input min-h-[44px]"
                :class="{ 'input-error': rechargeError }"
                :placeholder="`最低 ${rechargeConfig.min_amount} 元`"
              />
              <div class="mt-2 flex flex-wrap items-center gap-1.5">
                <button
                  v-for="preset in RECHARGE_PRESETS"
                  :key="`modal-rc-${preset}`"
                  type="button"
                  class="wallet-quick-chip"
                  @click="rechargeForm.amount = String(preset); rechargeError = ''"
                >
                  ¥{{ preset }}
                </button>
              </div>
            </div>

            <div>
              <label class="label" for="recharge-method">支付方式</label>
              <select id="recharge-method" v-model="rechargeForm.paymentMethod" class="input min-h-[44px]">
                <option v-for="method in rechargeConfig.pay_methods" :key="method.type" :value="method.type">
                  {{ method.name }}
                </option>
              </select>
            </div>

            <div>
              <p v-if="rechargeError" class="mb-3 text-xs text-danger">{{ rechargeError }}</p>
              <button
                class="btn-primary w-full py-3"
                :disabled="submittingRecharge || walletStore.submitting || !rechargeConfig.pay_methods.length"
              >
                {{ submittingRecharge ? '提交中...' : '立即充值' }}
              </button>
              <p class="helper-text">提交后跳转到支付页面完成付款，到账后金额自动计入余额。</p>
            </div>
          </form>
        </div>
      </div>
    </teleport>
  </div>
</template>
