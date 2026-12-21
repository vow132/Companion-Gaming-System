<script setup>
import { computed, defineAsyncComponent, onBeforeUnmount, onMounted, provide, ref } from 'vue'
import { ChevronRight, RefreshCw, Search, X } from 'lucide-vue-next'
import AdminSidebar from '@/components/admin/AdminSidebar.vue'
import AdminCommandPalette from '@/components/admin/AdminCommandPalette.vue'
import { dialogState } from '@/utils/dialog'


import { AFTER_SALE_STATUS_OPTIONS, getAfterSaleStatusLabel, getAfterSaleStatusTagClass } from '@/stores/afterSales'

import SignedImage from '@/components/SignedImage.vue'

import Lightbox from '@/components/Lightbox.vue'



import { WITHDRAWAL_STATUS_OPTIONS, getChannelLabel, getWithdrawalStatusLabel, getWithdrawalStatusTagClass } from '@/stores/wallet'

import { formatDateTime, formatFeeRate, formatMoneyFixed, formatPrice } from '@/utils/display'
import { ORDER_STATUS_OPTIONS, getOrderDisplayStatus, getOrderStatusBadgeClass } from '@/utils/order'
import { getGameCategoryMeta, getGamePlatformLabel } from '@/utils/gameCatalog'



const AdminModeration = defineAsyncComponent(() => import('@/components/admin/AdminModeration.vue'))
const AdminChatRisk = defineAsyncComponent(() => import('@/components/admin/AdminChatRisk.vue'))
const AdminSupportQueue = defineAsyncComponent(() => import('@/components/admin/AdminSupportQueue.vue'))
const AdminSupportUsers = defineAsyncComponent(() => import('@/components/admin/AdminSupportUsers.vue'))
const AdminFundReviews = defineAsyncComponent(() => import('@/components/admin/AdminFundReviews.vue'))
const AdminExportCenter = defineAsyncComponent(() => import('@/components/admin/AdminExportCenter.vue'))
const AdminOperationalAlerts = defineAsyncComponent(() => import('@/components/admin/AdminOperationalAlerts.vue'))
const AdminOrderTips = defineAsyncComponent(() => import('@/components/admin/AdminOrderTips.vue'))
const AdminDatabaseBackup = defineAsyncComponent(() => import('@/components/admin/AdminDatabaseBackup.vue'))
const AdminOrdersPanel = defineAsyncComponent(() => import('@/components/admin/AdminOrdersPanel.vue'))
const AdminWithdrawalsPanel = defineAsyncComponent(() => import('@/components/admin/AdminWithdrawalsPanel.vue'))
const AdminAfterSalesPanel = defineAsyncComponent(() => import('@/components/admin/AdminAfterSalesPanel.vue'))
const AdminWalletAdjustPanel = defineAsyncComponent(() => import('@/components/admin/AdminWalletAdjustPanel.vue'))
const AdminGamesPanel = defineAsyncComponent(() => import('@/components/admin/AdminGamesPanel.vue'))
const AdminDashboard = defineAsyncComponent(() => import('@/components/admin/AdminDashboard.vue'))
const AdminBoosterApplications = defineAsyncComponent(() => import('@/components/admin/AdminBoosterApplications.vue'))
const AdminProducts = defineAsyncComponent(() => import('@/components/admin/AdminProducts.vue'))
const AdminOrderAnalytics = defineAsyncComponent(() => import('@/components/admin/AdminOrderAnalytics.vue'))
const AdminAudit = defineAsyncComponent(() => import('@/components/admin/AdminAudit.vue'))
const AdminUserList = defineAsyncComponent(() => import('@/components/admin/AdminUserList.vue'))
const AdminSiteSettings = defineAsyncComponent(() => import('@/components/admin/AdminSiteSettings.vue'))
const AdminStorageSettings = defineAsyncComponent(() => import('@/components/admin/AdminStorageSettings.vue'))
const AdminMailSettings = defineAsyncComponent(() => import('@/components/admin/AdminMailSettings.vue'))
const AdminFinanceReports = defineAsyncComponent(() => import('@/components/admin/AdminFinanceReports.vue'))
const AdminMarketing = defineAsyncComponent(() => import('@/components/admin/AdminMarketing.vue'))
const AdminNotificationSounds = defineAsyncComponent(() => import('@/components/admin/AdminNotificationSounds.vue'))
const AdminPaymentSettings = defineAsyncComponent(() => import('@/components/admin/AdminPaymentSettings.vue'))
const AdminRechargeRecords = defineAsyncComponent(() => import('@/components/admin/AdminRechargeRecords.vue'))
const AdminServiceFeeSettings = defineAsyncComponent(() => import('@/components/admin/AdminServiceFeeSettings.vue'))
const AdminWithdrawalRuleSettings = defineAsyncComponent(() => import('@/components/admin/AdminWithdrawalRuleSettings.vue'))
const AdminWithdrawalCategorySettings = defineAsyncComponent(() => import('@/components/admin/AdminWithdrawalCategorySettings.vue'))
const AdminPayoutBatches = defineAsyncComponent(() => import('@/components/admin/AdminPayoutBatches.vue'))
const AdminDepositSettings = defineAsyncComponent(() => import('@/components/admin/AdminDepositSettings.vue'))
const AdminDepositLedger = defineAsyncComponent(() => import('@/components/admin/AdminDepositLedger.vue'))
const AdminAnnouncements = defineAsyncComponent(() => import('@/components/admin/AdminAnnouncements.vue'))
const AdminPublishApplications = defineAsyncComponent(() => import('@/components/admin/AdminPublishApplications.vue'))

import { useAdminPage } from '@/composables/admin/useAdminPage'

const {
  route,
  router,
  authStore,
  gamesStore,
  serviceFeeStore,
  ordersStore,
  walletStore,
  adminUsers,
  afterSalesStore,
  withdrawalPayoutStore,
  isAdmin,
  canManageFunds,
  canDispatch,
  visibleGroups,
  activeTab,
  activeModule,
  todos,
  todoTimer,
  fetchTodos,
  moduleBadge,
  selectModule,
  refreshDashboard,
  dashboardRefresh,
  message,
  submittingKey,
  modal,
  messageClass,
  closeModal,
  modalTitle,
  submitModal,
  orders,
  loadingOrders,
  orderSearch,
  orderStatusFilter,
  ordersPagination,
  ordersOverview,
  fetchOrders,
  handleOrderSearch,
  resetOrderFilters,
  fetchOrdersOverview,
  controlOrder,
  bulkOrderAction,
  goDispatchDetail,
  openAssignModal,
  orderCardTitle,
  buildOrderSummary,
  orderPriceLabel,
  orderClaimLabel,
  orderPublisher,
  isUserPublished,
  orderEscrowLabel,
  normalizeOrderAttachments,
  orderLightbox,
  openOrderLightbox,
  dispatchStatusLabel,
  selectedOrderIds,
  loadingWithdrawals,
  withdrawalStatus,
  withdrawalChannel,
  selectedWithdrawalIds,
  selectedWithdrawalAmounts,
  selectablePreview,
  fetchWithdrawals,
  withdrawalChannelPills,
  changeWithdrawalChannel,
  canSelectWithdrawal,
  isWithdrawalSelected,
  toggleWithdrawalSelection,
  removeWithdrawalFromSelection,
  clearWithdrawalSelection,
  selectedWithdrawalTotal,
  pageSelectableWithdrawals,
  allPageSelected,
  togglePageSelection,
  selectAllMatchingFilter,
  withdrawalApplicant,
  withdrawalDetail,
  openWithdrawalDetail,
  closeWithdrawalDetail,
  openWithdrawalQrcode,
  approveWithdrawal,
  openRejectModal,
  openMarkPaidModal,
  payoutCategoryOptions,
  showPayoutBatchModal,
  payoutBatchForm,
  payoutBatchError,
  openPayoutBatchModal,
  closePayoutBatchModal,
  submitPayoutBatch,
  afterSaleStatus,
  afterSaleOrderId,
  afterSaleSearch,
  afterSaleReasonDetail,
  fetchAfterSales,
  afterSaleBossName,
  afterSaleBoosterName,
  afterSaleOrderLabel,
  afterSaleImageList,
  openAfterSaleLightbox,
  openAfterSaleApproveModal,
  openAfterSaleRejectModal,
  openAfterSaleCloseModal,
  adjustForm,
  adjustMessage,
  submitAdjust,
  formatApiError,
  globalServiceFeeRate,
  individualServiceFeeEnabled,
  publishModal,
  attachmentTypes,
  maxAttachmentCount,
  maxAttachmentSize,
  validateOrderAttachments,
  uploadOrderAttachments,
  ADMIN_PUBLISH_SERVICE_TYPE,
  publishPayoutDelayShortcuts,
  publishServiceFeeShortcuts,
  publishServiceFeePreview,
  applyPublishServiceFeeShortcut,
  applyPublishPayoutDelayShortcut,
  publishGameOptions,
  hasActivePublishGame,
  selectedPublishGame,
  openPublishModal,
  closePublishModal,
  submitPublishModal,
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
} = useAdminPage()

provide('admin-panel-context', { canManageFunds, canDispatch, AFTER_SALE_STATUS_OPTIONS, ORDER_STATUS_OPTIONS, WITHDRAWAL_STATUS_OPTIONS, adjustForm, adjustMessage, afterSaleBoosterName, afterSaleBossName, afterSaleImageList, afterSaleOrderId, afterSaleOrderLabel, afterSaleReasonDetail, afterSaleSearch, afterSaleStatus, afterSalesStore, allPageSelected, buildOrderSummary, bulkGameAction, bulkOrderAction, canSelectWithdrawal, changeWithdrawalChannel, clearWithdrawalSelection, dispatchStatusLabel, fetchAfterSales, fetchGamesWithFilter, fetchOrders, fetchWithdrawals, formatDateTime, formatPrice, gameStatusFilter, gameStatusOptions, gamesStore, getAfterSaleStatusLabel, getAfterSaleStatusTagClass, getChannelLabel, getGameCategoryMeta, getGamePlatformLabel, getOrderDisplayStatus, getOrderStatusBadgeClass, getWithdrawalStatusLabel, getWithdrawalStatusTagClass, goDispatchDetail, handleGamePageChange, handleLogoChange, handleOrderSearch, isAdmin, isUserPublished, isWithdrawalSelected, loadingGames, loadingOrders, loadingWithdrawals, messageClass, normalizeOrderAttachments, openAfterSaleApproveModal, openAfterSaleCloseModal, openAfterSaleLightbox, openAfterSaleRejectModal, openGameCreateModal, openGameDeleteModal, openGameEditModal, openOrderLightbox, openPayoutBatchModal, openPublishModal, openWithdrawalDetail, orderCardTitle, orderClaimLabel, orderEscrowLabel, orderPriceLabel, orderPublisher, orderSearch, orderStatusFilter, orders, ordersOverview, ordersPagination, pageSelectableWithdrawals, resetOrderFilters, selectAllMatchingFilter, selectablePreview, selectedGameIds, selectedOrderIds, selectedWithdrawalIds, selectedWithdrawalTotal, submitAdjust, submittingKey, toggleGameStatus, togglePageSelection, toggleWithdrawalSelection, walletStore, withdrawalApplicant, withdrawalChannel, withdrawalChannelPills, withdrawalStatus })

const SIDEBAR_COLLAPSE_KEY = 'gb.admin.sidebarCollapsed'
function readCollapsedPref() {
  try {
    return typeof window !== 'undefined' && window.localStorage.getItem(SIDEBAR_COLLAPSE_KEY) === '1'
  } catch {
    return false
  }
}
const sidebarCollapsed = ref(readCollapsedPref())
const paletteOpen = ref(false)
function toggleSidebarCollapsed() {
  sidebarCollapsed.value = !sidebarCollapsed.value
  try {
    window.localStorage.setItem(SIDEBAR_COLLAPSE_KEY, sidebarCollapsed.value ? '1' : '0')
  } catch { /* ignore storage errors */ }
}
const ADMIN_ROLE_LABELS = {
  SUPER_ADMIN: '超级管理员',
  OPERATOR: '运营管理员',
  FINANCE: '财务管理员',
  SUPPORT: '客服专员',
}
const adminRoleLabel = computed(() => ADMIN_ROLE_LABELS[authStore.user?.admin_role] || '运营管理员')
provide('admin-current-role', computed(() => authStore.user?.admin_role || 'OPERATOR'))
const activeGroupLabel = computed(() => {
  const key = activeModule.value?.key
  return visibleGroups.value.find(g => g.items.some(i => i.key === key))?.label || '管理台'
})
const activeSubtabLabel = computed(() => {
  const child = activeModule.value?.children?.find(c => c.key === activeTab.value)
  return child?.label || ''
})
const totalTodoCount = computed(() => visibleGroups.value
  .flatMap(g => g.items)
  .reduce((sum, item) => sum + Number(moduleBadge(item) || 0), 0))

function refreshCurrentView() {
  fetchTodos()
  return refreshDashboard()
}

function handleAdminKeydown(event) {
  if (
    event.key !== 'Escape'
    || event.defaultPrevented
    || paletteOpen.value
    || dialogState.open
    || orderLightbox.value?.visible
  ) {
    return
  }
  if (modal.value) {
    event.preventDefault()
    closeModal()
    return
  }
  if (showPayoutBatchModal.value) {
    event.preventDefault()
    closePayoutBatchModal()
    return
  }
  if (publishModal.value) {
    event.preventDefault()
    closePublishModal()
    return
  }
  if (gameDeleteModal.value) {
    event.preventDefault()
    closeGameDeleteModal()
    return
  }
  if (gameModal.value) {
    event.preventDefault()
    closeGameModal()
    return
  }
  if (afterSaleReasonDetail.value) {
    event.preventDefault()
    afterSaleReasonDetail.value = null
    return
  }
  if (withdrawalDetail.value) {
    event.preventDefault()
    closeWithdrawalDetail()
  }
}

onMounted(() => {
  if (typeof window !== 'undefined') {
    window.addEventListener('keydown', handleAdminKeydown)
  }
})

onBeforeUnmount(() => {
  if (typeof window !== 'undefined') {
    window.removeEventListener('keydown', handleAdminKeydown)
  }
})
</script>

<template>
  <div class="admin-shell" :class="{ 'admin-shell--collapsed': sidebarCollapsed }">
    <div class="hidden md:block">
      <AdminSidebar
        :groups="visibleGroups"
        :active-module-key="activeModule?.key || ''"
        :collapsed="sidebarCollapsed"
        :module-badge="moduleBadge"
        :role-label="adminRoleLabel"
        @select="selectModule"
        @toggle-collapse="toggleSidebarCollapsed"
        @open-palette="paletteOpen = true"
      />
    </div>

    <main class="min-w-0 space-y-5">
      <header class="admin-topbar">
        <!-- Mobile selector keeps exact accessible combobox label for E2E -->
        <label class="flex min-w-0 flex-1 items-center gap-2.5 md:hidden">
          <span class="shrink-0 text-xs font-medium text-ink-2">切换模块</span>
          <select class="input min-h-[42px] flex-1" :value="activeModule?.key" @change="selectModule($event.target.value)">
            <optgroup v-for="group in visibleGroups" :key="group.label" :label="group.label">
              <option v-for="item in group.items" :key="item.key" :value="item.key">{{ item.label }}</option>
            </optgroup>
          </select>
        </label>

        <!-- Desktop breadcrumb & summary -->
        <div class="hidden min-w-0 flex-1 items-center gap-2 md:flex">
          <span class="text-sm text-ink-3">{{ activeGroupLabel }}</span>
          <ChevronRight :size="14" class="shrink-0 text-ink-3" aria-hidden="true" />
          <h1 class="sr-only">运营管理台</h1>
          <span class="truncate text-base font-semibold text-ink-1">{{ activeModule?.label || '运营管理台' }}</span>
          <template v-if="activeSubtabLabel && activeSubtabLabel !== activeModule?.label">
            <ChevronRight :size="14" class="shrink-0 text-ink-3" aria-hidden="true" />
            <span class="truncate text-sm font-medium text-ink-2">{{ activeSubtabLabel }}</span>
          </template>
          <span v-if="totalTodoCount" class="admin-badge-count ml-1">待办 {{ totalTodoCount }}</span>
        </div>

        <div class="flex shrink-0 items-center gap-2">
          <button
            type="button"
            class="admin-cmd-trigger md:hidden"
            aria-label="搜索后台模块"
            @click="paletteOpen = true"
          >
            <Search :size="15" aria-hidden="true" />
          </button>
          <button
            type="button"
            class="btn-secondary inline-flex min-h-[36px] items-center gap-1.5 !px-3.5 !py-1.5 text-sm"
            @click="refreshCurrentView()"
          >
            <RefreshCw :size="14" aria-hidden="true" />
            <span class="hidden sm:inline">刷新</span>
          </button>
        </div>
      </header>

      <div v-if="message.text" :class="messageClass(message.type)">{{ message.text }}</div>

      <nav v-if="activeModule?.children?.length" class="admin-subtabs" aria-label="模块子页面">
        <button
          v-for="child in activeModule.children"
          :key="child.key"
          type="button"
          class="admin-subtab"
          :class="{ 'admin-subtab--active': child.key === activeTab }"
          :aria-current="child.key === activeTab ? 'page' : undefined"
          @click="selectModule(child.key)"
        >
          <span>{{ child.label }}</span>
          <span v-if="todos[child.key]" class="admin-badge-count">{{ todos[child.key] }}</span>
        </button>
      </nav>
    <div :key="dashboardRefresh" class="contents">
    <AdminDashboard v-if="activeTab === 'dashboard'" />
    <AdminSupportQueue v-else-if="activeTab === 'support'" />
    <AdminFundReviews v-else-if="activeTab === 'fund-reviews'" />
    <AdminExportCenter v-else-if="activeTab === 'exports'" />
    <AdminModeration v-else-if="activeTab === 'moderation'" />
    <AdminChatRisk v-else-if="activeTab === 'chat-risk'" />
    <AdminOperationalAlerts v-else-if="activeTab === 'operational-alerts'" />
    <AdminOrderTips v-else-if="activeTab === 'order-tips'" />
    <AdminDatabaseBackup v-else-if="activeTab === 'backup'" />
    <AdminProducts v-else-if="activeTab === 'products'" />
    <AdminBoosterApplications v-else-if="activeTab === 'boosterApplications'" />
    <AdminOrderAnalytics v-else-if="activeTab === 'order-analytics'" />
    <AdminAudit v-else-if="activeTab === 'audit'" />
    <AdminSupportUsers v-else-if="activeTab === 'users' && authStore.user?.admin_role === 'SUPPORT'" />
    <AdminUserList v-else-if="activeTab === 'users'" />
    <AdminSiteSettings v-else-if="activeTab === 'site'" />
    <AdminStorageSettings v-else-if="activeTab === 'storage'" />
    <AdminMailSettings v-else-if="activeTab === 'mail'" />
    <AdminFinanceReports v-else-if="activeTab === 'finance'" />
    <AdminMarketing v-else-if="activeTab === 'marketing'" />
    <AdminNotificationSounds v-else-if="activeTab === 'sounds'" />
    <AdminPaymentSettings v-else-if="activeTab === 'payment'" />
    <AdminRechargeRecords v-else-if="activeTab === 'recharges'" />
    <AdminServiceFeeSettings v-else-if="activeTab === 'service-fee'" />
    <AdminWithdrawalRuleSettings v-else-if="activeTab === 'withdrawal-rule'" />
    <AdminWithdrawalCategorySettings v-else-if="activeTab === 'withdrawal-category'" />
    <AdminPayoutBatches v-else-if="activeTab === 'payout-batches'" />
    <AdminDepositSettings v-else-if="activeTab === 'deposit'" />
    <AdminDepositLedger v-else-if="activeTab === 'depositLedger'" />
    <AdminAnnouncements v-else-if="activeTab === 'announcements'" />
    <AdminPublishApplications v-else-if="activeTab === 'publishRequests'" />

    <AdminOrdersPanel v-else-if="activeTab === 'orders'" />

    <AdminWithdrawalsPanel v-else-if="activeTab === 'withdrawals'" />

    <AdminAfterSalesPanel v-else-if="activeTab === 'afterSales'" />

    <AdminWalletAdjustPanel v-else-if="activeTab === 'wallet-adjust'" />

    <AdminGamesPanel v-else-if="activeTab === 'games'" />

    <div v-if="modal" class="modal-scrim modal-scrim--sheet">
      <div class="absolute inset-0" aria-hidden="true" @click="closeModal"></div>

      <div class="modal-card modal-sheet" role="dialog" aria-modal="true">
        <div class="relative z-10">
          <h3 class="text-2xl font-semibold text-ink-1">{{ modalTitle() }}</h3>
          <p class="mt-2 text-sm text-ink-2">
            {{
              modal.type === 'assign'
                ? `订单 #${modal.orderId} ${modal.gameName || ''}`
                : modal.type === 'after-sale-approve' || modal.type === 'after-sale-reject' || modal.type === 'after-sale-close'
                  ? `售后 #${modal.afterSaleId} · ${formatPrice(modal.amount)}`
                  : `提现 #${modal.withdrawalId} · ${formatPrice(modal.amount)}`
            }}
          </p>

          <div v-if="modal.error" class="message-error mt-4">{{ modal.error }}</div>

          <form class="mt-5 space-y-4" @submit.prevent="submitModal">
            <div v-if="modal.type === 'assign'">
              <label class="label" for="assign-booster-id">打手用户 ID</label>
              <input id="assign-booster-id" v-model="modal.booster_id" type="number" min="1" class="input" placeholder="例如 5" />
            </div>

            <div v-if="modal.type === 'assign'">
              <label class="label" for="assign-reason">派单原因（可选）</label>
              <input id="assign-reason" v-model="modal.reason" type="text" class="input" placeholder="选填" />
            </div>

            <div v-if="modal.type === 'reject'">
              <label class="label" for="reject-reason">驳回原因</label>
              <textarea id="reject-reason" v-model="modal.reason" rows="3" class="input resize-none" placeholder="请填写驳回原因"></textarea>
            </div>

            <div v-if="modal.type === 'after-sale-approve' && Number(modal.appliedAmount) === 0" class="message-info">
              此案为非金钱售后，通过后记录处理结果，钱包金额不变。
            </div>
            <div v-else-if="modal.type === 'after-sale-approve'" class="message-warning">
              通过后老板将收到 {{ formatPrice(modal.amount) }}；平台已收取的订单服务费由平台承担，打手只按实际到账金额扣划。使用优惠券的订单会按退款比例追回平台补贴，具体扣款以服务端账务结果为准。
            </div>

            <!-- 裁定额：默认=申请金额（不改即全额扣划），不得超过申请金额 -->
            <div v-if="modal.type === 'after-sale-approve' && Number(modal.appliedAmount) > 0">
              <label class="label" for="after-sale-approve-amount">裁定额（默认按申请金额）</label>
              <input
                id="after-sale-approve-amount"
                v-model="modal.amount"
                type="number"
                min="0.01"
                :max="modal.appliedAmount"
                step="0.01"
                class="input"
                :placeholder="`默认按申请金额 ${formatPrice(modal.appliedAmount)} 扣划`"
              />
              <p class="helper-text">留空提交按申请金额全额扣划；裁定额需大于 0 且不超过申请金额。</p>
            </div>

            <div v-if="modal.type === 'after-sale-close'" class="message-warning">
              取消仅关闭案件，不涉及扣款；取消后该单可重新发起售后。
            </div>

            <div v-if="modal.type === 'after-sale-approve' || modal.type === 'after-sale-reject' || modal.type === 'after-sale-close'">
              <label class="label" for="after-sale-review-reason">
                {{
                  modal.type === 'after-sale-approve'
                    ? '处理备注（选填）'
                    : modal.type === 'after-sale-close' ? '取消原因（必填）' : '驳回原因（必填）'
                }}
              </label>
              <textarea
                id="after-sale-review-reason"
                v-model="modal.reason"
                rows="3"
                class="input resize-none"
                placeholder="请填写处理说明"
              ></textarea>
            </div>

            <div v-if="modal.type === 'mark-paid'">
              <label class="label" for="mark-paid-reference">打款流水号</label>
              <input id="mark-paid-reference" v-model="modal.payment_reference" type="text" class="input" placeholder="支付宝 / 微信 / 银行转账单号" />
            </div>

            <div class="flex justify-end gap-3 pt-2">
              <button type="button" class="btn-ghost !px-4 !py-2" @click="closeModal">取消</button>
              <button type="submit" class="btn-primary !px-5 !py-2" :disabled="modal.submitting">
                {{ modal.submitting ? '提交中...' : '确认' }}
              </button>
            </div>
          </form>
        </div>
      </div>
    </div>

    <!-- 提现详情侧滑抽屉：保留列表上下文，方便核验二维码与逐笔打款 -->
    <div v-if="withdrawalDetail" class="admin-drawer-scrim">
      <div class="absolute inset-0" aria-hidden="true" @click="closeWithdrawalDetail"></div>

      <div class="admin-drawer-panel" role="dialog" aria-modal="true" aria-label="提现详情">
        <div class="flex items-start justify-between gap-3 border-b border-line-1 px-6 py-4">
          <div class="min-w-0">
            <h3 class="text-lg font-semibold text-ink-1">提现详情 #{{ withdrawalDetail.id }}</h3>
            <p class="mt-1 text-sm text-ink-2">
              {{ withdrawalApplicant(withdrawalDetail) }} ·
              <span class="font-semibold tabular-nums text-price">{{ formatPrice(withdrawalDetail.amount) }}</span>
              <span v-if="Number(withdrawalDetail.fee_amount) > 0" class="ml-1 text-xs tabular-nums text-ink-3">
                （手续费 {{ formatPrice(withdrawalDetail.fee_amount) }} · 实际打款 {{ formatPrice(withdrawalDetail.net_amount) }}）
              </span>
            </p>
          </div>
          <button
            type="button"
            class="flex h-9 w-9 shrink-0 items-center justify-center rounded-[10px] text-ink-2 transition-colors hover:bg-surface-2 hover:text-ink-1"
            aria-label="关闭"
            @click="closeWithdrawalDetail"
          >
            <X :size="18" aria-hidden="true" />
          </button>
        </div>

        <div class="flex-1 overflow-y-auto px-6 py-5">
          <div class="grid gap-3 sm:grid-cols-2">
            <div class="info-tile">
              <p class="info-tile__label">状态</p>
              <p class="info-tile__value"><span :class="['tag', getWithdrawalStatusTagClass(withdrawalDetail.status)]">{{ getWithdrawalStatusLabel(withdrawalDetail.status) }}</span></p>
            </div>
            <div class="info-tile">
              <p class="info-tile__label">收款渠道</p>
              <p class="info-tile__value">{{ getChannelLabel(withdrawalDetail.channel) }}</p>
            </div>
            <div class="info-tile">
              <p class="info-tile__label">收款人姓名</p>
              <p class="info-tile__value break-words">{{ withdrawalDetail.account_name || '-' }}</p>
            </div>
            <div class="info-tile">
              <p class="info-tile__label">收款账号</p>
              <p class="info-tile__value break-all font-mono text-xs">{{ withdrawalDetail.account_no || '-' }}</p>
            </div>
            <div class="info-tile">
              <p class="info-tile__label">申请时间</p>
              <p class="info-tile__value tabular-nums">{{ formatDateTime(withdrawalDetail.created_at) }}</p>
            </div>
            <div v-if="withdrawalDetail.paid_at" class="info-tile">
              <p class="info-tile__label">打款时间</p>
              <p class="info-tile__value tabular-nums">{{ formatDateTime(withdrawalDetail.paid_at) }}</p>
            </div>
          </div>

          <div v-if="withdrawalDetail.status === 'REJECTED' && withdrawalDetail.reject_reason" class="message-error mt-4">
            驳回原因：{{ withdrawalDetail.reject_reason }}
          </div>
          <div v-if="withdrawalDetail.payment_reference" class="message-info mt-4 font-mono text-xs">
            打款流水号：{{ withdrawalDetail.payment_reference }}
          </div>

          <!-- 收款二维码：点击用灯箱放大 -->
          <div class="mt-5">
            <p class="info-tile__label">收款二维码</p>
            <button
              v-if="withdrawalDetail.qrcode_url"
              type="button"
              class="mt-2 block overflow-hidden rounded-tile border border-line-1 bg-surface-2 transition-opacity duration-base hover:opacity-90"
              aria-label="放大查看收款二维码"
              @click="openWithdrawalQrcode(withdrawalDetail)"
            >
              <SignedImage :raw-url="withdrawalDetail.qrcode_url" alt="收款二维码" class="h-44 w-44 object-cover" loading="lazy" />
            </button>
            <p v-else class="mt-2 text-sm text-ink-3">未上传二维码</p>
          </div>

          <p v-if="withdrawalDetail.in_transit_at && ['PENDING', 'APPROVED'].includes(withdrawalDetail.status)" class="mt-4 rounded-tile bg-warning-soft px-3.5 py-2.5 text-sm text-warning">
            渠道代付在途。请在批次 #{{ withdrawalDetail.payout_batch_id }} 导入回执后核销。
          </p>
        </div>

        <div class="flex flex-wrap justify-end gap-2.5 border-t border-line-1 bg-surface-2 px-6 py-4">
          <button type="button" class="btn-ghost min-h-[40px] !px-4" @click="closeWithdrawalDetail">关闭</button>
          <button
            v-if="withdrawalDetail.status === 'PENDING' && !withdrawalDetail.in_transit_at"
            type="button"
            class="btn-secondary min-h-[40px] !px-4"
            @click="openRejectModal(withdrawalDetail)"
          >
            驳回
          </button>
          <button
            v-if="withdrawalDetail.status === 'PENDING' && !withdrawalDetail.in_transit_at"
            type="button"
            class="btn-primary min-h-[40px] !px-5"
            :disabled="submittingKey === `withdrawal-${withdrawalDetail.id}`"
            @click="approveWithdrawal(withdrawalDetail)"
          >
            {{ submittingKey === `withdrawal-${withdrawalDetail.id}` ? '提交中...' : '通过' }}
          </button>
          <button
            v-if="withdrawalDetail.status === 'APPROVED' && !withdrawalDetail.in_transit_at"
            type="button"
            class="btn-primary min-h-[40px] !px-5"
            @click="openMarkPaidModal(withdrawalDetail)"
          >
            标记已打款
          </button>
        </div>
      </div>
    </div>

    <!-- 售后原因全文弹窗：卡片只显示截断文案，这里看完整原因 -->
    <div v-if="afterSaleReasonDetail" class="modal-scrim modal-scrim--sheet">
      <div class="absolute inset-0" aria-hidden="true" @click="afterSaleReasonDetail = null"></div>

      <div class="modal-card modal-sheet" role="dialog" aria-modal="true" aria-label="售后原因全文">
        <div class="relative z-10">
          <div class="flex items-start justify-between gap-3">
            <div class="min-w-0">
              <h3 class="text-2xl font-semibold text-ink-1">售后原因</h3>
              <p class="mt-2 text-sm text-ink-2">
                售后 #{{ afterSaleReasonDetail.id }} · 订单 #{{ afterSaleOrderLabel(afterSaleReasonDetail).id }} ·
                <span class="font-semibold tabular-nums text-price">{{ formatPrice(afterSaleReasonDetail.amount) }}</span>
              </p>
            </div>
            <button type="button" class="btn-ghost shrink-0 !px-4 !py-2" @click="afterSaleReasonDetail = null">关闭</button>
          </div>
          <p class="mt-5 whitespace-pre-line text-sm leading-6 text-ink-2">{{ afterSaleReasonDetail.reason || '—' }}</p>
          <div v-if="afterSaleImageList(afterSaleReasonDetail).length" class="mt-5">
            <p class="info-tile__label">售后凭证</p>
            <div class="mt-2 flex flex-wrap gap-2">
              <button
                v-for="(image, index) in afterSaleImageList(afterSaleReasonDetail)"
                :key="image.url || index"
                type="button"
                class="admin-order-thumb"
                :aria-label="`查看售后凭证 ${index + 1}`"
                @click="openAfterSaleLightbox(afterSaleReasonDetail, index)"
              >
                <img :src="image.url" :alt="image.name || `售后凭证 ${index + 1}`" loading="lazy" />
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>

    <!-- 创建打款批次弹窗（独立弹窗：payload 是 ids+category+remark，不复用通用 modal） -->
    <div v-if="showPayoutBatchModal" class="modal-scrim modal-scrim--sheet">
      <div class="absolute inset-0" aria-hidden="true" @click="closePayoutBatchModal"></div>

      <div class="modal-card modal-sheet" role="dialog" aria-modal="true" aria-label="创建打款批次">
        <div class="relative z-10">
          <h3 class="text-2xl font-semibold text-ink-1">创建打款批次</h3>
          <p class="mt-2 text-sm text-ink-2">
            已选 {{ selectedWithdrawalIds.length }} 笔 · 合计
            <span class="font-semibold tabular-nums text-price">{{ formatPrice(selectedWithdrawalTotal) }}</span>
          </p>

          <div v-if="payoutBatchError" class="message-error mt-4">{{ payoutBatchError }}</div>

          <form class="mt-5 space-y-4" @submit.prevent="submitPayoutBatch">
            <div>
              <p class="label">打款分类</p>
              <div class="flex flex-wrap items-center gap-2">
                <button
                  v-for="option in payoutCategoryOptions"
                  :key="option.value"
                  type="button"
                  class="filter-pill"
                  :class="{ 'filter-pill-active': payoutBatchForm.category === option.value }"
                  @click="payoutBatchForm.category = option.value"
                >
                  {{ option.label }}
                </button>
              </div>
            </div>

            <div>
              <label class="label" for="payout-batch-remark">批次备注</label>
              <input
                id="payout-batch-remark"
                v-model="payoutBatchForm.remark"
                type="text"
                class="input"
                maxlength="120"
                placeholder="例如「9月28号提现打款」"
              />
            </div>

            <p class="text-xs text-ink-3">创建后到「打款批次」页导出付款文件、导入回执。</p>

            <div class="flex justify-end gap-3 pt-2">
              <button type="button" class="btn-ghost !px-4 !py-2" @click="closePayoutBatchModal">取消</button>
              <button type="submit" class="btn-primary !px-5 !py-2" :disabled="withdrawalPayoutStore.submitting">
                {{ withdrawalPayoutStore.submitting ? '创建中...' : '创建' }}
              </button>
            </div>
          </form>
        </div>
      </div>
    </div>

    <!-- 发布订单弹窗（管理员发单 → POST /orders/create，进大厅 PENDING） -->
    <div v-if="publishModal" class="modal-scrim modal-scrim--sheet">
      <div class="absolute inset-0" aria-hidden="true" @click="closePublishModal"></div>

      <div class="modal-card modal-sheet" role="dialog" aria-modal="true">
        <div class="relative z-10">
          <h3 class="text-2xl font-semibold text-ink-1">发布订单</h3>
          <p class="mt-2 text-sm text-ink-2">以管理员身份发单，订单进入大厅待接单，并自动通知打手。</p>

          <div v-if="publishModal.error" class="message-error mt-4">{{ publishModal.error }}</div>
          <div v-if="publishGameOptions.length && !hasActivePublishGame" class="message-info mt-4">
            当前所有游戏都未上架，建议先到「游戏管理」上架游戏；也可以直接选择未上架游戏发单。
          </div>
          <div v-else-if="!publishGameOptions.length" class="message-info mt-4">
            暂无游戏数据，请先在「游戏管理」中新建并上架游戏。
          </div>

          <form class="mt-5 space-y-4" @submit.prevent="submitPublishModal">
            <div>
              <label class="label" for="publish-game">游戏</label>
              <select id="publish-game" v-model="publishModal.game_id" class="input">
                <option :value="''" disabled>请选择游戏</option>
                <option v-for="game in publishGameOptions" :key="game.id" :value="game.id">
                  {{ game.name }}（{{ game.is_active ? '已上架' : '未上架' }}）
                </option>
              </select>
            </div>

            <div>
              <label class="label" for="publish-title">标题</label>
              <input id="publish-title" v-model="publishModal.title" class="input" maxlength="200" placeholder="例如：王者荣耀上分订单" />
            </div>
            <div>
              <label class="label" for="publish-intro">简介</label>
              <textarea id="publish-intro" v-model="publishModal.intro" rows="2" class="input resize-none" maxlength="5000"></textarea>
            </div>
            <div>
              <label class="label" for="publish-service-type">服务类型</label>
              <input id="publish-service-type" v-model="publishModal.service_type" class="input" type="text" disabled />
            </div>
            <!-- 价格：只保留一个发单价格输入（区间价格已下线） -->
            <div>
              <label class="label" for="publish-price">发单价格</label>
              <input
                id="publish-price"
                v-model="publishModal.price"
                type="number"
                min="0.01"
                step="0.01"
                class="input"
                placeholder="例如 60"
              />
            </div>

            <div class="publish-grid grid gap-4 sm:grid-cols-2">
              <div>
                <label class="label" for="publish-max-claims">最大接单人数</label>
                <input id="publish-max-claims" v-model="publishModal.max_claims" type="number" min="1" max="100" class="input" />
              </div>
              <div>
                <label class="label" for="publish-deadline">截止时间</label>
                <input id="publish-deadline" v-model="publishModal.deadline" type="datetime-local" class="input" />
              </div>
              <div>
                <label class="label" for="publish-server">区服（可选）</label>
                <input
                  id="publish-server"
                  v-model="publishModal.server"
                  type="text"
                  class="input"
                  maxlength="50"
                  placeholder="例如：微信区"
                />
              </div>
              <div>
                <label class="label" for="publish-payout-delay-days">到账时效（不填按默认 3 天）</label>
                <div class="flex items-center gap-2">
                  <input id="publish-payout-delay-days" v-model="publishModal.payout_delay_days" type="number" min="0" max="30" step="1" class="input" placeholder="天（0-30）" />
                  <span class="text-sm text-ink-3">天</span>
                  <input id="publish-payout-delay-hours" v-model="publishModal.payout_delay_hours" type="number" min="0" max="23" step="1" class="input" placeholder="小时（0-23）" />
                  <span class="text-sm text-ink-3">小时</span>
                </div>
                <div class="mt-2 flex flex-wrap gap-2">
                  <button
                    v-for="shortcut in publishPayoutDelayShortcuts"
                    :key="shortcut.label"
                    type="button"
                    class="filter-pill"
                    @click="applyPublishPayoutDelayShortcut(shortcut)"
                  >
                    {{ shortcut.label }}
                  </button>
                </div>
              </div>
              <div class="sm:col-span-2">
                <label class="label" for="publish-boss-contact">老板ID <span class="text-danger">*</span></label>
                <input
                  id="publish-boss-contact"
                  v-model="publishModal.boss_contact"
                  type="text"
                  class="input"
                  maxlength="64"
                  placeholder="接单后打手可见，用于添加你为好友"
                />
              </div>
            </div>

            <div v-if="isAdmin && !individualServiceFeeEnabled" class="rounded-tile border border-line-1 bg-surface-2 p-4 text-sm text-ink-2">
              后台已关闭单独服务费设置，本单按全局服务费收取{{ globalServiceFeeRate > 0 ? `（当前 ${globalServiceFeeRate}%）` : '（当前全局为 0%，不收取）' }}。
            </div>

            <div v-if="individualServiceFeeEnabled" class="rounded-tile border border-line-1 p-4">
              <div class="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <p class="text-sm font-semibold text-ink-1">本单服务费</p>
                  <p class="mt-1 text-xs leading-5 text-ink-3">开启后按全局费率收取；也可为本单自定义费率或关闭。</p>
                </div>
                <button
                  type="button"
                  :class="publishModal.service_fee_enabled ? 'filter-pill-active' : 'filter-pill'"
                  :aria-pressed="publishModal.service_fee_enabled"
                  @click="publishModal.service_fee_enabled = !publishModal.service_fee_enabled"
                >
                  {{ publishModal.service_fee_enabled ? '已开启' : '未开启' }}
                </button>
              </div>
              <p class="mt-2 text-xs leading-5 text-ink-2">
                <template v-if="globalServiceFeeRate > 0">当前全局服务费 {{ globalServiceFeeRate }}%；自定义费率留空时按此收取。</template>
                <template v-else>后台全局服务费为 0%；如需收取，请填写自定义费率。</template>
              </p>
              <div v-if="publishModal.service_fee_enabled" class="mt-3">
                <label class="label" for="publish-service-fee-rate">自定义费率（%，留空 = 按全局）</label>
                <div class="flex flex-wrap items-center gap-2">
                  <input id="publish-service-fee-rate" v-model="publishModal.service_fee_rate" type="number" min="0" max="100" step="0.1" class="input max-w-[140px]" placeholder="例如：8" />
                  <button
                    v-for="shortcut in publishServiceFeeShortcuts"
                    :key="shortcut.label"
                    type="button"
                    class="filter-pill"
                    @click="applyPublishServiceFeeShortcut(shortcut)"
                  >{{ shortcut.label }}</button>
                </div>
                <p v-if="publishServiceFeePreview" class="mt-2 text-xs leading-5 text-ink-2">
                  订单金额 {{ formatMoneyFixed(publishServiceFeePreview.price) }} · 服务费 {{ formatFeeRate(publishServiceFeePreview.ratePercent) }} -{{ formatMoneyFixed(publishServiceFeePreview.fee) }} · 打手实际到账 <span class="font-semibold text-price">{{ formatMoneyFixed(publishServiceFeePreview.net) }}</span>
                </p>
              </div>
            </div>

            <!-- 炸单赔偿金：开关默认关，开启后填写金额（>0）；未开启提交不带 compensation_amount -->
            <div class="rounded-tile border border-line-1 p-4">
              <div class="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <p class="text-sm font-semibold text-ink-1">炸单赔偿金</p>
                  <p class="mt-1 text-xs leading-5 text-ink-3">打手接单时冻结，订单完结自动返还；炸单可由管理员扣除。</p>
                </div>
                <button
                  type="button"
                  :class="publishModal.compensation_enabled ? 'filter-pill-active' : 'filter-pill'"
                  :aria-pressed="publishModal.compensation_enabled"
                  @click="publishModal.compensation_enabled = !publishModal.compensation_enabled"
                >
                  {{ publishModal.compensation_enabled ? '已开启' : '未开启' }}
                </button>
              </div>
              <div v-if="publishModal.compensation_enabled" class="mt-3">
                <label class="label" for="publish-compensation">赔偿金额</label>
                <input id="publish-compensation" v-model="publishModal.compensation_amount" type="number" min="0.01" step="0.01" class="input" placeholder="例如 50" />
              </div>
            </div>

            <div>
              <span class="label">图片附件（可选）</span>
              <div class="flex flex-wrap items-center gap-3">
                <label for="publish-attachments" class="btn-secondary cursor-pointer min-h-[44px] !px-4">
                  <span>选择附件图片</span>
                  <input id="publish-attachments" type="file" accept="image/png,image/jpeg,image/webp" multiple class="sr-only" @change="publishModal.attachments = $event.target.files" />
                </label>
                <span class="text-xs text-ink-2">
                  {{ publishModal.attachments?.length ? `已选 ${publishModal.attachments.length} 张图片` : '未选择图片' }}
                </span>
              </div>
              <p class="mt-1.5 text-xs text-ink-3">最多5张，支持 PNG、JPEG、WebP，单张不超过10MB。</p>
              <p v-if="publishModal.uploadProgress" class="mt-2 text-sm text-primary">图片上传中：{{ publishModal.uploadProgress }}</p>
            </div>
            <div>
              <label class="label" for="publish-description">需求描述</label>
              <textarea
                id="publish-description"
                v-model="publishModal.description"
                rows="3"
                class="input resize-none"
                maxlength="2000"
                placeholder="补充给打手的要求，例如上线时间、沟通方式等（选填）"
              ></textarea>
            </div>

            <div class="flex justify-end gap-3 pt-2">
              <button type="button" class="btn-ghost !px-4 !py-2" @click="closePublishModal">取消</button>
              <button type="submit" class="btn-primary !px-5 !py-2" :disabled="publishModal.submitting">
                {{ publishModal.submitting ? '发布中...' : '发布到大厅' }}
              </button>
            </div>
          </form>
        </div>
      </div>
    </div>

    <!-- 订单图片大图预览（z-index 120，高于弹窗） -->
    <Lightbox
      :images="orderLightbox.images"
      :visible="orderLightbox.visible"
      :start-index="orderLightbox.index"
      @close="orderLightbox.visible = false"
    />

    <!-- 新建 / 编辑游戏弹窗 -->
    <div v-if="gameModal" class="modal-scrim modal-scrim--sheet">
      <div class="absolute inset-0" aria-hidden="true" @click="closeGameModal"></div>

      <div class="modal-card modal-sheet" role="dialog" aria-modal="true">
        <div class="relative z-10">
          <h3 class="text-2xl font-semibold text-ink-1">{{ gameModal.mode === 'create' ? '新建游戏' : '编辑游戏' }}</h3>
          <p v-if="gameModal.mode === 'create'" class="mt-2 text-sm text-ink-2">
            新建默认下架，需手动上架后才会在对外游戏专区展示。
          </p>
          <p v-else class="mt-2 text-sm text-ink-2">
            #{{ gameModal.id }} · {{ getGameCategoryMeta(gameModal.category).label }} / {{ getGamePlatformLabel(gameModal.platform) }}<template v-if="gameModal.english_name"> · {{ gameModal.english_name }}</template>
          </p>

          <div v-if="gameModal.error" class="message-error mt-4">{{ gameModal.error }}</div>

          <form class="mt-5 space-y-4" @submit.prevent="submitGameModal">
            <div>
              <label class="label" for="game-name">名称</label>
              <input
                id="game-name"
                v-model="gameModal.name"
                type="text"
                class="input"
                maxlength="100"
                placeholder="游戏中文名，例如：三角洲行动"
              />
            </div>

            <template v-if="gameModal.mode === 'create'">
              <div>
                <label class="label" for="game-english-name">英文名（可选）</label>
                <input
                  id="game-english-name"
                  v-model="gameModal.english_name"
                  type="text"
                  class="input"
                  maxlength="150"
                  placeholder="例如：Delta Force"
                />
              </div>

              <div class="publish-grid grid gap-4 sm:grid-cols-2">
                <div>
                  <label class="label" for="game-category">分类</label>
                  <select id="game-category" v-model="gameModal.category" class="input">
                    <option v-for="option in gameCategoryOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
                  </select>
                </div>
                <div>
                  <label class="label" for="game-platform">平台</label>
                  <select id="game-platform" v-model="gameModal.platform" class="input">
                    <option v-for="option in gamePlatformOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
                  </select>
                </div>
              </div>

              <div>
                <span class="label">Logo（可选）</span>
                <div class="flex flex-wrap items-center gap-3">
                  <label for="game-logo" class="btn-secondary cursor-pointer min-h-[44px] !px-4">
                    <span>{{ gameModal.logo ? '更换 Logo' : '选择 Logo 图片' }}</span>
                    <input id="game-logo" type="file" accept="image/*" class="sr-only" @change="gameModal.logo = $event.target.files?.[0] || null" />
                  </label>
                  <span class="text-xs text-ink-2">{{ gameModal.logo ? gameModal.logo.name : '未选择图片' }}</span>
                </div>
              </div>

              <div>
                <label class="label" for="game-description">一句话简介（可选）</label>
                <input
                  id="game-description"
                  v-model="gameModal.description"
                  type="text"
                  class="input"
                  maxlength="100"
                  placeholder="展示在游戏卡片上的简介"
                />
              </div>
            </template>

            <div>
              <label class="label" for="game-sort-order">排序号（越小越靠前）</label>
              <input
                id="game-sort-order"
                v-model.number="gameModal.sort_order"
                type="number"
                min="0"
                step="1"
                class="input"
              />
            </div>

            <div class="flex justify-end gap-3 pt-2">
              <button type="button" class="btn-ghost !px-4 !py-2" @click="closeGameModal">取消</button>
              <button type="submit" class="btn-primary !px-5 !py-2" :disabled="gameModal.submitting">
                {{ gameModal.submitting ? '保存中...' : (gameModal.mode === 'create' ? '创建' : '保存') }}
              </button>
            </div>
          </form>
        </div>
      </div>
    </div>

    <!-- 删除游戏确认弹窗 -->
    <div v-if="gameDeleteModal" class="modal-scrim modal-scrim--sheet">
      <div class="absolute inset-0" aria-hidden="true" @click="closeGameDeleteModal"></div>

      <div class="modal-card modal-sheet" role="dialog" aria-modal="true">
        <div class="relative z-10">
          <h3 class="text-2xl font-semibold text-ink-1">删除游戏</h3>
          <p class="mt-2 text-sm text-ink-2">
            确认删除「{{ gameDeleteModal.name }}」？关联订单的游戏引用会被置空，该操作不可恢复。
          </p>

          <div v-if="gameDeleteModal.error" class="message-error mt-4">{{ gameDeleteModal.error }}</div>

          <div class="mt-5 flex justify-end gap-3">
            <button type="button" class="btn-ghost !px-4 !py-2" @click="closeGameDeleteModal">取消</button>
            <button
              type="button"
              class="btn-danger !px-5 !py-2"
              :disabled="gameDeleteModal.submitting"
              @click="confirmDeleteGame"
            >
              {{ gameDeleteModal.submitting ? '删除中...' : '确认删除' }}
            </button>
          </div>
        </div>
      </div>
    </div>
    </div>
    </main>

    <AdminCommandPalette
      :open="paletteOpen"
      :groups="visibleGroups"
      :todos="todos"
      @close="paletteOpen = false"
      @toggle="paletteOpen = !paletteOpen"
      @select="selectModule"
    />
  </div>
</template>

<style scoped>
/* 注：.admin-order-thumbs / .admin-order-thumb 已提升到 assets/main.css 的
   @layer components —— AfterSaleStatusModal 也在用该类名，而它 teleport 到 body，
   scoped 规则作用不到，故必须全局定义（单一来源，勿在此处重复）。 */

/* ── 编辑弹窗：已有附件缩略图 + 右上角删除按钮 ── */
.admin-edit-thumb {
  display: block;
  width: 60px;
  height: 60px;
  border-radius: 14px;
  border: 1px solid var(--line-1);
  background: var(--surface-2);
  object-fit: cover;
}

.admin-edit-thumb-remove {
  position: absolute;
  top: -7px;
  right: -7px;
  display: flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  border-radius: 9999px;
  border: none;
  background: var(--danger);
  color: #fff;
  font-size: 15px;
  line-height: 1;
  cursor: pointer;
  transition: opacity 0.15s ease, transform 0.15s ease;
}

.admin-edit-thumb-remove:hover {
  opacity: 0.88;
}

.admin-edit-thumb-remove:active {
  transform: scale(0.92);
}

.admin-edit-thumb-remove:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

/* ── 接单名单条目：主题表面色卡片，双主题可读 ── */
.claims-item {
  border-radius: 14px;
  border: 1px solid var(--line-1);
  background: var(--surface-2);
  padding: 12px;
}
</style>
