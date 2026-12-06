<script setup>
import { computed, defineAsyncComponent, onBeforeUnmount, onMounted, provide, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { useAuthStore } from '@/stores/auth'
import {
  useAfterSalesStore,
  AFTER_SALE_STATUS_OPTIONS,
  getAfterSaleStatusLabel,
  getAfterSaleStatusTagClass,
} from '@/stores/afterSales'
const AdminModeration = defineAsyncComponent(() => import('@/components/admin/AdminModeration.vue'))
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
import { useAdminUsersStore } from '@/stores/adminUsers'
import SignedImage from '@/components/SignedImage.vue'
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
import { adminModuleGroups, resolveAdminTab } from '@/components/admin/adminModules'
const AdminPayoutBatches = defineAsyncComponent(() => import('@/components/admin/AdminPayoutBatches.vue'))
const AdminDepositSettings = defineAsyncComponent(() => import('@/components/admin/AdminDepositSettings.vue'))
const AdminDepositLedger = defineAsyncComponent(() => import('@/components/admin/AdminDepositLedger.vue'))
const AdminAnnouncements = defineAsyncComponent(() => import('@/components/admin/AdminAnnouncements.vue'))
const AdminPublishApplications = defineAsyncComponent(() => import('@/components/admin/AdminPublishApplications.vue'))
import Lightbox from '@/components/Lightbox.vue'
import { useOrdersStore } from '@/stores/orders'
import { useGamesStore } from '@/stores/games'
import { useServiceFeeStore } from '@/stores/serviceFee'
import {
  useWalletStore,
  WITHDRAWAL_STATUS_OPTIONS,
  getChannelLabel,
  getWithdrawalStatusLabel,
  getWithdrawalStatusTagClass,
} from '@/stores/wallet'
import api from '@/utils/api'
import { formatDateTime, formatFeeRate, formatMoneyFixed, formatOrderPrice, formatPayoutDelay, formatPrice, parsePayoutDelay, serviceFeeBreakdown } from '@/utils/display'
import {
  ORDER_STATUS_OPTIONS,
  getOrderDisplayStatus,
  getOrderStatusBadgeClass,
  getOrderStatusLabel,
  getUserRoleLabel,
} from '@/utils/order'
import {
  GAME_CATEGORY_META,
  GAME_PLATFORM_META,
  getGameCategoryMeta,
  getGamePlatformLabel,
} from '@/utils/gameCatalog'
import { useWithdrawalPayoutStore } from '@/stores/withdrawalPayout'
import { PAYOUT_CATEGORIES, defaultBatchRemark } from '@/utils/withdrawalCategories'

const route = useRoute()
const router = useRouter()
const authStore = useAuthStore()
const isAdmin = computed(() => authStore.isAdmin)
const canManageFunds = computed(() => ['SUPER_ADMIN', 'FINANCE'].includes(authStore.user?.admin_role || 'OPERATOR'))
const canDispatch = computed(() => ['SUPER_ADMIN', 'OPERATOR'].includes(authStore.user?.admin_role || 'OPERATOR'))
const gamesStore = useGamesStore()
const serviceFeeStore = useServiceFeeStore()
const globalServiceFeeRate = ref(0)
const individualServiceFeeEnabled = ref(false)
const ordersStore = useOrdersStore()
const walletStore = useWalletStore()
const adminUsers = useAdminUsersStore()
const afterSalesStore = useAfterSalesStore()
const withdrawalPayoutStore = useWithdrawalPayoutStore()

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
onMounted(() => { fetchTodos(); todoTimer = window.setInterval(fetchTodos, 30_000) })
onBeforeUnmount(() => window.clearInterval(todoTimer))

function selectModule(tab) {
  if (tab === activeTab.value) return
  router.push({ name: 'admin', query: { tab } })
}

const orders = ref([])
const loadingOrders = ref(false)
// 派单管理筛选：关键词（订单号/游戏/标题/需求，走后端 q）+ 状态下拉；
// 分页信息来自响应（此前只拉前 50 条且无翻页，第 51 条起的订单后台看不到）。
const orderSearch = ref('')
const orderStatusFilter = ref('')
const ordersPagination = ref({ page: 1, pages: 0, total: 0 })
// 顶部汇总条的数字不受当前筛选影响：page_size=1 只取 total（两条轻量请求）
const ordersOverview = ref({ total: 0, pendingReview: 0 })
const loadingGames = computed(() => gamesStore.adminLoading)
const loadingWithdrawals = computed(() => walletStore.adminWithdrawalsLoading)
const message = ref({ type: '', text: '' })
const submittingKey = ref('')

const withdrawalStatus = ref('PENDING')
// 提现分类（渠道）筛选：支付宝 / 微信 / 银行卡
const withdrawalChannel = ref('ALIPAY')
// 勾选加入打款批次的提现单 id（仅待审核 / 待打款可勾选；按勾选顺序排列）
const selectedWithdrawalIds = ref([])
// 已选 id → 金额（Number）。与 id 列表并存的单独 map，翻页/切筛选不清空时仍能算出合计
const selectedWithdrawalAmounts = ref({})
// 「全选当前筛选」的预览数据（count / total_amount / exceeded）；随列表加载一起刷新
const selectablePreview = ref(null)
const adjustForm = ref({ user_id: '', amount: '', reason: '' })
const adjustMessage = ref({ type: '', text: '' })
// 弹窗：assign（派单）/ reject（驳回提现）/ mark-paid（标记已打款）
const modal = ref(null)

function messageClass(type) {
  if (type === 'success') return 'message-success'
  if (type === 'error') return 'message-error'
  return 'message-info'
}

async function fetchOrders(page = 1) {
  loadingOrders.value = true
  // 换筛选/翻页后清空勾选，避免把上一页的选择混进下一批操作
  selectedOrderIds.value = []
  try {
    const params = { page, page_size: 50 }
    if (orderSearch.value.trim()) params.q = orderSearch.value.trim()
    if (orderStatusFilter.value) params.status = orderStatusFilter.value
    const res = await api.get('/admin/orders', { params })
    orders.value = res.data.items
    ordersPagination.value = {
      page: res.data.page || 1,
      pages: res.data.pages || 0,
      total: res.data.total || 0,
    }
  } catch (error) {
    message.value = { type: 'error', text: error.message || '加载失败' }
  } finally {
    loadingOrders.value = false
  }
}

function handleOrderSearch() {
  fetchOrders(1)
}

function resetOrderFilters() {
  orderSearch.value = ''
  orderStatusFilter.value = ''
  fetchOrders(1)
}

// 汇总条总数：不带筛选各拉一页（page_size=1），避免被当前搜索/状态过滤带偏
async function fetchOrdersOverview() {
  try {
    const [all, pending] = await Promise.all([
      api.get('/admin/orders', { params: { page: 1, page_size: 1 } }),
      api.get('/admin/orders', { params: { page: 1, page_size: 1, status: 'DELIVERED' } }),
    ])
    ordersOverview.value = {
      total: all.data.total || 0,
      pendingReview: pending.data.total || 0,
    }
  } catch {
    // 汇总条失败不打扰主流程，保留上一次数字
  }
}

async function controlOrder(orderId, action) {
  submittingKey.value = `order-control-${orderId}`
  try {
    const response = await api.put(`/orders/${orderId}/claim-control`, { action })
    const index = orders.value.findIndex((order) => order.id === orderId)
    if (index !== -1) orders.value.splice(index, 1, response.data)
    message.value = { type: 'success', text: '订单控制已更新' }
  } catch (error) { message.value = { type: 'error', text: error.message || '订单控制失败' } }
  finally { submittingKey.value = '' }
}

async function bulkOrderAction(action) {
  if (!selectedOrderIds.value.length) return
  for (const id of selectedOrderIds.value) await controlOrder(id, action)
  selectedOrderIds.value = []
  await fetchOrders(ordersPagination.value.page)
}

// 卡片点击进入派单处理详情页（编辑 / 接单名单 / 审核 / 退款 / 干预均已迁移）
function goDispatchDetail(order) {
  router.push({ name: 'admin-dispatch-detail', params: { id: order.id } })
}

// ── 提现处理 ──

async function fetchWithdrawals(page = 1) {
  await walletStore.fetchAdminWithdrawals({
    status: withdrawalStatus.value,
    channel: withdrawalChannel.value,
    page,
  })
  // 「全选当前筛选」的预览：与列表一次成对刷新（多一次便宜的汇总查询）。
  // 失败时置 null，按钮隐藏，不影响列表本身。
  const preview = await walletStore.fetchSelectableWithdrawals({
    status: withdrawalStatus.value,
    channel: withdrawalChannel.value,
  })
  selectablePreview.value = preview.success ? preview.data : null
}

// 提现分类胶囊：银行卡保留可审核，只是不能批量打款
const withdrawalChannelPills = [
  { value: 'ALIPAY', label: '支付宝分类' },
  { value: 'WECHAT', label: '微信分类' },
  { value: 'BANK', label: '银行卡分类' },
]

function changeWithdrawalChannel(channel) {
  if (withdrawalChannel.value === channel) return
  withdrawalChannel.value = channel
  // 一个批次只收同一分类，混着别的分类建批会被后端拒绝，所以提前清掉勾选
  clearWithdrawalSelection()
  message.value = { type: 'info', text: '已切换提现分类，之前的勾选已清空' }
  fetchWithdrawals(1)
}

// 只有还在审核链上的提现单能进批次（后端同样拒绝已打款 / 已驳回）
function canSelectWithdrawal(item) {
  return item.payout_batch_id == null && (item.status === 'PENDING' || item.status === 'APPROVED')
}

function isWithdrawalSelected(id) {
  return selectedWithdrawalIds.value.includes(id)
}

// 加入/移出勾选：id 列表与金额 map 同步增减，翻页后合计才不丢
function toggleWithdrawalSelection(item) {
  if (!canSelectWithdrawal(item)) return
  if (isWithdrawalSelected(item.id)) {
    removeWithdrawalFromSelection(item.id)
  } else {
    selectedWithdrawalIds.value = [...selectedWithdrawalIds.value, item.id]
    selectedWithdrawalAmounts.value = {
      ...selectedWithdrawalAmounts.value,
      // 批量打款按实际到账额汇总（已扣手续费），与后端批次 total_amount 一致
      [item.id]: Number(item.net_amount ?? item.amount),
    }
  }
}

// 单笔移出（被审核/驳回/打款处理后调用，避免留下已失效的勾选）
function removeWithdrawalFromSelection(id) {
  const amounts = { ...selectedWithdrawalAmounts.value }
  delete amounts[id]
  selectedWithdrawalAmounts.value = amounts
  selectedWithdrawalIds.value = selectedWithdrawalIds.value.filter((value) => value !== id)
}

function clearWithdrawalSelection() {
  selectedWithdrawalIds.value = []
  selectedWithdrawalAmounts.value = {}
}

// 已选金额：按 id 列表 + 金额 map 汇总（选择跨页保留，不能只统计当前页）
const selectedWithdrawalTotal = computed(() =>
  selectedWithdrawalIds.value.reduce((sum, id) => {
    const amount = Number(selectedWithdrawalAmounts.value[id])
    return sum + (Number.isFinite(amount) ? amount : 0)
  }, 0)
)

// 本页可勾选的提现（待审核 / 待打款）
const pageSelectableWithdrawals = computed(() =>
  walletStore.adminWithdrawals.filter((item) => canSelectWithdrawal(item))
)

// 「全选本页」的勾选态：本页可勾选的全部已选（且本页确实有可勾选项）
const allPageSelected = computed(
  () =>
    pageSelectableWithdrawals.value.length > 0 &&
    pageSelectableWithdrawals.value.every((item) => isWithdrawalSelected(item.id))
)

function togglePageSelection() {
  if (!pageSelectableWithdrawals.value.length) return
  const pageIds = pageSelectableWithdrawals.value.map((item) => item.id)
  if (allPageSelected.value) {
    const dropping = new Set(pageIds)
    const amounts = { ...selectedWithdrawalAmounts.value }
    pageIds.forEach((id) => delete amounts[id])
    selectedWithdrawalAmounts.value = amounts
    selectedWithdrawalIds.value = selectedWithdrawalIds.value.filter((id) => !dropping.has(id))
    return
  }
  // 已勾过的保持原位，只把本页没选上的追加进来；金额 map 同步写入
  const amounts = { ...selectedWithdrawalAmounts.value }
  const added = []
  pageSelectableWithdrawals.value.forEach((item) => {
    if (!isWithdrawalSelected(item.id)) {
      added.push(item.id)
      amounts[item.id] = Number(item.net_amount ?? item.amount)
    }
  })
  selectedWithdrawalAmounts.value = amounts
  selectedWithdrawalIds.value = [...selectedWithdrawalIds.value, ...added]
}

// 「全选当前筛选」：把预览里的 id + 金额全部并进勾选（幂等，已选的不会重复计数）
function selectAllMatchingFilter() {
  const preview = selectablePreview.value
  if (!preview || preview.exceeded || !preview.count) return
  const amounts = { ...selectedWithdrawalAmounts.value }
  const added = []
  preview.items.forEach((item) => {
    if (!isWithdrawalSelected(item.id)) {
      added.push(item.id)
      amounts[item.id] = Number(item.amount)
    }
  })
  selectedWithdrawalAmounts.value = amounts
  selectedWithdrawalIds.value = [...selectedWithdrawalIds.value, ...added]
  message.value = {
    type: 'success',
    text: `已选入 ${preview.count} 笔，可翻页继续勾选或直接创建批次`,
  }
}

// ── 打款批次：提现处理勾选 → 建批 → 「打款批次」页导回执 ──

const payoutCategoryOptions = PAYOUT_CATEGORIES.map((item) => ({ value: item.value, label: item.label }))
const showPayoutBatchModal = ref(false)
const payoutBatchForm = reactive({ category: 'ALIPAY', remark: '' })
const payoutBatchError = ref('')

function openPayoutBatchModal() {
  if (!selectedWithdrawalIds.value.length) return
  payoutBatchError.value = ''
  // 按当前分类预选（银行卡不参与批量打款，入口已禁用，这里兜底按支付宝）
  payoutBatchForm.category = withdrawalChannel.value === 'BANK' ? 'ALIPAY' : withdrawalChannel.value
  payoutBatchForm.remark = defaultBatchRemark()
  showPayoutBatchModal.value = true
}

function closePayoutBatchModal() {
  if (withdrawalPayoutStore.submitting) return
  showPayoutBatchModal.value = false
}

async function submitPayoutBatch() {
  payoutBatchError.value = ''
  if (!selectedWithdrawalIds.value.length) {
    payoutBatchError.value = '请先勾选要加入批次的提现'
    return
  }
  const count = selectedWithdrawalIds.value.length
  const totalText = formatPrice(selectedWithdrawalTotal.value)
  const result = await withdrawalPayoutStore.createBatch({
    ids: [...selectedWithdrawalIds.value],
    category: payoutBatchForm.category,
    remark: payoutBatchForm.remark,
  })
  if (!result.success) {
    payoutBatchError.value = formatApiError(result.error) || '创建打款批次失败'
    return
  }
  showPayoutBatchModal.value = false
  clearWithdrawalSelection()
  message.value = { type: 'success', text: `已创建打款批次：${count} 笔，合计 ${totalText}` }
  selectModule('payout-batches')
}

function withdrawalApplicant(item) {
  return (
    item.username ||
    item.user?.username ||
    (item.user_id != null ? `用户 #${item.user_id}` : '未知用户')
  )
}

// ── 提现详情弹窗：卡片点击查看申请全量信息 + 收款二维码 ──

const withdrawalDetail = ref(null)

function openWithdrawalDetail(item) {
  withdrawalDetail.value = item
}

function closeWithdrawalDetail() {
  withdrawalDetail.value = null
}

// 复用订单灯箱展示收款二维码（点击放大）
function openWithdrawalQrcode(item) {
  if (!item?.qrcode_url) return
  orderLightbox.value = { visible: true, images: [{ url: item.qrcode_url, name: '收款二维码' }], index: 0 }
}

async function approveWithdrawal(item) {
  submittingKey.value = `withdrawal-${item.id}`
  const result = await walletStore.reviewWithdrawal(item.id, 'approve')
  if (result.success) {
    // 处理过的单不再是可勾选状态，从勾选里摘掉，避免合计里留一笔死单
    removeWithdrawalFromSelection(item.id)
    message.value = { type: 'success', text: '提现申请已通过，等待打款' }
    if (withdrawalDetail.value?.id === item.id) closeWithdrawalDetail()
    await fetchWithdrawals(walletStore.adminWithdrawalsPagination.page)
  } else {
    message.value = { type: 'error', text: result.error || '操作失败' }
  }
  submittingKey.value = ''
}

// ── 弹窗（派单 / 驳回提现 / 标记已打款）──

function openAssignModal(order) {
  modal.value = {
    type: 'assign',
    orderId: order.id,
    gameName: order.game_name,
    booster_id: '',
    reason: '',
    error: '',
    submitting: false,
  }
}

function openRejectModal(item) {
  closeWithdrawalDetail()
  modal.value = {
    type: 'reject',
    withdrawalId: item.id,
    amount: item.amount,
    reason: '',
    error: '',
    submitting: false,
  }
}

function openMarkPaidModal(item) {
  closeWithdrawalDetail()
  modal.value = {
    type: 'mark-paid',
    withdrawalId: item.id,
    // 展示渠道实际打款额（已扣手续费），避免管理员按申请金额多打
    amount: item.net_amount ?? item.amount,
    payment_reference: '',
    error: '',
    submitting: false,
  }
}

function closeModal() {
  modal.value = null
}

function modalTitle() {
  if (modal.value?.type === 'assign') return '订单派单'
  if (modal.value?.type === 'reject') return '驳回提现'
  if (modal.value?.type === 'mark-paid') return '标记已打款'
  if (modal.value?.type === 'after-sale-approve') return '通过售后申请'
  if (modal.value?.type === 'after-sale-reject') return '驳回售后申请'
  if (modal.value?.type === 'after-sale-close') return '取消售后'
  return ''
}

async function submitModal() {
  if (!modal.value) return
  const state = modal.value
  state.error = ''

  if (state.type === 'assign') {
    const boosterId = Number(state.booster_id)
    if (!state.booster_id || !Number.isInteger(boosterId) || boosterId <= 0) {
      state.error = '请填写有效的打手用户 ID'
      return
    }
  }

  if (state.type === 'reject' && !state.reason.trim()) {
    state.error = '请填写驳回原因'
    return
  }

  if (state.type === 'after-sale-reject' && !state.reason.trim()) {
    state.error = '请填写驳回原因'
    return
  }

  // 取消售后：必填原因，与驳回同款拦截
  if (state.type === 'after-sale-close' && !state.reason.trim()) {
    state.error = '请填写取消原因'
    return
  }

  // 裁定额：留空=按申请金额全额扣划（后端默认口径）；填了则必须 >0 且不超过申请金额
  if (state.type === 'after-sale-approve' && state.amount !== '' && state.amount != null) {
    const amount = Number(state.amount)
    if (!Number.isFinite(amount) || amount <= 0 || amount > Number(state.appliedAmount)) {
      state.error = `裁定额必须大于 0 且不超过申请金额 ${formatPrice(state.appliedAmount)}`
      return
    }
  }

  if (state.type === 'mark-paid' && !state.payment_reference.trim()) {
    state.error = '请填写打款流水号'
    return
  }

  state.submitting = true

  if (state.type === 'assign') {
    const result = await walletStore.assignOrder(state.orderId, Number(state.booster_id), state.reason.trim())
    if (!result.success) {
      state.error = result.error || '派单失败'
      state.submitting = false
      return
    }
    message.value = { type: 'success', text: `订单 #${state.orderId} 已派单` }
    await fetchOrders()
  } else if (state.type === 'reject') {
    const result = await walletStore.reviewWithdrawal(state.withdrawalId, 'reject', state.reason.trim())
    if (!result.success) {
      state.error = result.error || '操作失败'
      state.submitting = false
      return
    }
    // 被驳回的单已不可勾选，摘出勾选（含金额），免得合计里留一笔失效单
    removeWithdrawalFromSelection(state.withdrawalId)
    message.value = { type: 'success', text: '提现申请已驳回' }
    await fetchWithdrawals(walletStore.adminWithdrawalsPagination.page)
  } else if (state.type === 'mark-paid') {
    const result = await walletStore.markPaid(state.withdrawalId, state.payment_reference.trim())
    if (!result.success) {
      state.error = result.error || '操作失败'
      state.submitting = false
      return
    }
    // 已打款的单到达终态，同样摘出勾选
    removeWithdrawalFromSelection(state.withdrawalId)
    message.value = { type: 'success', text: '已标记已打款' }
    await fetchWithdrawals(walletStore.adminWithdrawalsPagination.page)
  } else if (state.type === 'after-sale-approve' || state.type === 'after-sale-reject' || state.type === 'after-sale-close') {
    const action = state.type === 'after-sale-close' ? 'close' : (state.type === 'after-sale-approve' ? 'approve' : 'reject')
    const result = await afterSalesStore.reviewAfterSale(state.afterSaleId, {
      action,
      reason: state.reason.trim(),
      // 裁定额只随 approve 提交：留空则整个字段不发，走后端「默认按申请金额」；
      // 填了才传（上面已校验 >0 且不超过申请金额）
      ...(action === 'approve' && state.amount !== '' && state.amount != null
        ? { amount: Number(state.amount) }
        : {}),
    })
    if (!result.success) {
      state.error = result.error || '操作失败'
      state.submitting = false
      return
    }
    message.value = {
      type: 'success',
      text: action === 'approve'
        ? '售后申请已通过，款项已划转'
        : action === 'close' ? '售后申请已取消' : '售后申请已驳回',
    }
    await fetchAfterSales(afterSalesStore.adminAfterSalesPagination.page)
  }

  closeModal()
}

// ── 售后管理 ──
// 列表/审核统一走 afterSales store；PENDING 三动作：
// 售后成功=确认弹窗（可裁额，注明扣划划转）、驳回=必填原因、
// 取消售后=必填原因（仅关案不扣款）；原因空值前端拦截，与驳回提现同口径。
const afterSaleStatus = ref('PENDING')
const afterSaleOrderId = ref('')
const afterSaleSearch = ref('')
// 展开全文的售后单（原因较长时卡片只显示截断文案）
const afterSaleReasonDetail = ref(null)

async function fetchAfterSales(page = 1) {
  await afterSalesStore.fetchAdminAfterSales({
    status: afterSaleStatus.value,
    orderId: afterSaleOrderId.value.trim() || undefined,
    q: afterSaleSearch.value.trim() || undefined,
    page,
  })
}

function afterSaleBossName(item) {
  return item?.requester?.username || item?.boss?.username || item?.requester_name || '—'
}

function afterSaleBoosterName(item) {
  return item?.booster?.username || item?.booster_name || item?.order?.booster?.username || '—'
}

function afterSaleOrderLabel(item) {
  const order = item?.order || {}
  const id = order.id ?? item?.order_id
  return { id: id ?? '—', title: order.title || order.game_name || '售后订单' }
}

function afterSaleImageList(item) {
  const images = item?.images
  if (!Array.isArray(images)) return []
  return images
    .map((image) => (typeof image === 'string' ? { url: image } : image))
    .filter((image) => image?.url)
}

// 售后凭证：站内灯箱预览（复用订单图片/收款二维码同一个 orderLightbox 实例，
// 不再 window.open 把图片 URL 当新页面——微信内置浏览器没有标签页，会直接跳出站内）。
// 单实例语义：每次点击整对象覆盖 {visible, images, index}，不会残留上一层图片。
function openAfterSaleLightbox(item, index) {
  const images = afterSaleImageList(item)
  if (!images.length) return
  orderLightbox.value = { visible: true, images, index }
}

function openAfterSaleApproveModal(item) {
  modal.value = {
    type: 'after-sale-approve',
    afterSaleId: item.id,
    // amount = 弹窗内的裁定额（默认=申请金额，直接绑输入框，上方扣划文案随之联动）；
    // appliedAmount = 申请金额，只读，用于输入框 max / placeholder / 提交校验
    amount: Number(item.amount) === 0 ? '' : item.amount,
    appliedAmount: item.amount,
    reason: '',
    error: '',
    submitting: false,
  }
}

function openAfterSaleRejectModal(item) {
  modal.value = {
    type: 'after-sale-reject',
    afterSaleId: item.id,
    amount: item.amount,
    reason: '',
    error: '',
    submitting: false,
  }
}

// 取消售后：仅关闭案件、不涉及扣款，但必须留原因（与驳回同款必填拦截）
function openAfterSaleCloseModal(item) {
  modal.value = {
    type: 'after-sale-close',
    afterSaleId: item.id,
    amount: item.amount,
    reason: '',
    error: '',
    submitting: false,
  }
}

// ── 钱包调账 ──

async function submitAdjust() {
  if (submittingKey.value === 'wallet-adjust') return
  adjustMessage.value = { type: '', text: '' }

  const userId = Number(adjustForm.value.user_id)
  const amount = Number(adjustForm.value.amount)

  if (!adjustForm.value.user_id || !Number.isInteger(userId) || userId <= 0) {
    adjustMessage.value = { type: 'error', text: '请输入有效的用户 ID' }
    return
  }
  if (adjustForm.value.amount === '' || !Number.isFinite(amount) || amount === 0) {
    adjustMessage.value = { type: 'error', text: '金额不能为 0（正数充值、负数扣减）' }
    return
  }
  if (!adjustForm.value.reason.trim()) {
    adjustMessage.value = { type: 'error', text: '请填写调账原因' }
    return
  }

  submittingKey.value = 'wallet-adjust'
  const result = await adminUsers.confirmAdjustment(userId, amount, adjustForm.value.reason.trim(), 'balance')
  if (result.cancelled) { submittingKey.value = ''; return }
  if (result.success) {
    adjustMessage.value = {
      type: 'success',
      text: `用户 #${userId} 调账成功（${amount > 0 ? '+' : ''}${formatPrice(amount)}）`,
    }
    adjustForm.value = { user_id: '', amount: '', reason: '' }
  } else {
    adjustMessage.value = { type: 'error', text: result.error || '调账失败' }
  }
  submittingKey.value = ''
}

// ── 错误信息格式化（后端 detail 可能是字符串，也可能是 422 校验数组）──

function formatApiError(value) {
  if (Array.isArray(value)) {
    return value
      .map((item, index) => `${index + 1}. ${item?.msg || JSON.stringify(item)}`)
      .join('；')
  }
  return value
}

// ── 发布订单（管理员发单：POST /orders/create → 大厅 PENDING + 广播打手）──

const publishModal = ref(null)
const attachmentTypes = ['image/png', 'image/jpeg', 'image/webp']
const maxAttachmentCount = 5
const maxAttachmentSize = 10 * 1024 * 1024

function validateOrderAttachments(files) {
  const selected = Array.from(files || [])
  if (selected.length > maxAttachmentCount) return '订单最多上传5张图片'
  const invalid = selected.find((file) => !attachmentTypes.includes((file.type || '').toLowerCase()))
  if (invalid) return `仅支持 PNG、JPEG、WebP 图片：${invalid.name}`
  const oversized = selected.find((file) => file.size > maxAttachmentSize)
  if (oversized) return `单张图片不能超过10MB：${oversized.name}`
  return ''
}

async function uploadOrderAttachments(orderId, files, state) {
  const selected = Array.from(files || [])
  for (let index = 0; index < selected.length; index += 1) {
    const file = selected[index]
    state.uploading = `${index + 1}/${selected.length}`
    const body = new FormData()
    body.append('attachment', file)
    try {
      await api.post(`/orders/${orderId}/attachments`, body, {
        headers: { 'Content-Type': 'multipart/form-data' },
        onUploadProgress: (event) => {
          const percent = event.total ? Math.round((event.loaded / event.total) * 100) : 0
          state.uploadProgress = `${index + 1}/${selected.length}（${percent}%）`
        },
      })
    } catch (error) {
      throw new Error(`第 ${index + 1} 张图片上传失败：${error.message || '请稍后重试'}`)
    }
  }
  state.uploading = ''
  state.uploadProgress = ''
}

const ADMIN_PUBLISH_SERVICE_TYPE = '陪玩'

// 到账时效快捷选项：点选后填入天/小时输入框
const publishPayoutDelayShortcuts = [
  { label: '1天', days: 1, hours: '' },
  { label: '3天', days: 3, hours: '' },
  { label: '7天', days: 7, hours: '' },
  { label: '12小时', days: '', hours: 12 },
  { label: '1天12小时', days: 1, hours: 12 },
]

const publishServiceFeeShortcuts = [
  { label: '5%', rate: '5' },
  { label: '8%', rate: '8' },
  { label: '10%', rate: '10' },
]

const publishServiceFeePreview = computed(() => {
  const state = publishModal.value
  if (!state || !state.service_fee_enabled) return null
  const price = Number(state.price)
  if (!Number.isFinite(price) || price <= 0) return null
  const typed = Number(state.service_fee_rate)
  const rate = state.service_fee_rate === '' ? globalServiceFeeRate.value : typed
  const breakdown = serviceFeeBreakdown(price, Number.isFinite(rate) ? rate : 0)
  return { price, ratePercent: breakdown.ratePercent, fee: breakdown.fee, net: breakdown.net }
})

function applyPublishServiceFeeShortcut(shortcut) {
  if (publishModal.value) publishModal.value.service_fee_rate = shortcut.rate
}

function applyPublishPayoutDelayShortcut(shortcut) {
  if (!publishModal.value) return
  publishModal.value.payout_delay_days = shortcut.days
  publishModal.value.payout_delay_hours = shortcut.hours
}

const publishGameOptions = computed(() => gamesStore.adminGames)
const hasActivePublishGame = computed(() => publishGameOptions.value.some((game) => game.is_active))
const selectedPublishGame = computed(() => {
  const gameId = Number(publishModal.value?.game_id)
  return publishGameOptions.value.find((game) => game.id === gameId) || null
})

async function openPublishModal() {
  const feeResult = await serviceFeeStore.fetchSettings(true)
  if (feeResult.success) {
    globalServiceFeeRate.value = Number(feeResult.data?.service_fee_rate ?? 0)
    individualServiceFeeEnabled.value = Boolean(feeResult.data?.individual_service_fee_enabled)
  }
  publishModal.value = {
    game_id: '',
    title: '',
    intro: '',
    price: '100',
    max_claims: 1,
    deadline: '',
    attachments: null,
    description: '',
    service_type: ADMIN_PUBLISH_SERVICE_TYPE,
    server: '',
    boss_contact: '',
    compensation_enabled: false,
    compensation_amount: '',
    service_fee_enabled: globalServiceFeeRate.value > 0,
    service_fee_rate: '',
    payout_delay_days: '',
    payout_delay_hours: '',
    error: '',
    submitting: false,
    uploading: '',
    uploadProgress: '',
  }

  if (!gamesStore.adminGames.length) {
    await gamesStore.fetchAdminGames({ pageSize: 200 })
  }

  // 默认选中第一个已上架游戏；全部未上架时也可选择未上架游戏发单
  if (publishModal.value && !publishModal.value.game_id) {
    const games = gamesStore.adminGames
    const firstActive = games.find((game) => game.is_active)
    publishModal.value.game_id = (firstActive || games[0])?.id ?? ''
  }
}

function closePublishModal() {
  publishModal.value = null
}

async function submitPublishModal() {
  const state = publishModal.value
  if (!state) return
  state.error = ''

  const attachmentError = validateOrderAttachments(state.attachments)
  if (attachmentError) {
    state.error = attachmentError
    return
  }

  const game = selectedPublishGame.value
  if (!game) {
    state.error = gamesStore.adminGames.length
      ? '请选择游戏'
      : '暂无游戏可选，请先在「游戏管理」中新建游戏'
    return
  }
  // 价格：只发单一 {price}（区间价格已下线）
  const price = Number(state.price)
  if (!Number.isFinite(price) || price <= 0) {
    state.error = '请填写大于 0 的价格'
    return
  }

  // 新增字段校验：老板ID 必填且 ≤64 字；赔偿金开启后必须 >0；到账时效 1-5 天
  const bossContact = state.boss_contact.trim()
  if (!bossContact) {
    state.error = '请填写老板ID'
    return
  }
  if (bossContact.length > 64) {
    state.error = '老板ID不能超过 64 个字符'
    return
  }

  let compensationAmount = null
  if (state.compensation_enabled) {
    compensationAmount = Number(state.compensation_amount)
    if (!Number.isFinite(compensationAmount) || compensationAmount <= 0) {
      state.error = '炸单赔偿金需为大于 0 的金额'
      return
    }
  }

  const payoutDelay = parsePayoutDelay(state.payout_delay_days, state.payout_delay_hours)
  if (payoutDelay.error) {
    state.error = payoutDelay.error
    return
  }

  let serviceFeeRate = null
  if (individualServiceFeeEnabled.value && state.service_fee_enabled && state.service_fee_rate !== '') {
    serviceFeeRate = Number(state.service_fee_rate)
    if (!Number.isFinite(serviceFeeRate) || serviceFeeRate < 0 || serviceFeeRate > 100) {
      state.error = '服务费费率需为 0-100 之间的数值'
      return
    }
  }

  state.submitting = true
  const payload = {
    game_id: game.id,
    game_name: game.name,
    // 标题必填（2026-10-19 老板拍板）：管理员没填就按「游戏名 派单」自动生成，
    // 保证派单列表和大厅卡片都有可读标题，不再落到「无标题订单」。
    title: state.title.trim() || `${game.name} 派单`,
    intro: state.intro.trim() || state.description.trim() || null,
    price,
    max_claims: Number(state.max_claims) || 1,
    deadline: state.deadline || null,
    // 需求描述可选：留空不传，后端归一为 NULL
    description_raw: state.description.trim() || null,
    service_type: ADMIN_PUBLISH_SERVICE_TYPE,
    server: state.server.trim() || null,
    boss_contact: bossContact || null,
    payout_delay_days: payoutDelay.days,
    payout_delay_hours: payoutDelay.hours,
  }
  if (state.compensation_enabled) {
    payload.compensation_amount = compensationAmount
  }
  if (individualServiceFeeEnabled.value) {
    payload.service_fee_enabled = state.service_fee_enabled
    if (serviceFeeRate != null) payload.service_fee_rate = serviceFeeRate
  }
  const result = await ordersStore.createOrder(payload)
  if (!result.success) {
    state.submitting = false
    state.error = formatApiError(result.error) || '发布失败'
    return
  }

  try {
    await uploadOrderAttachments(result.data.id, state.attachments, state)
  } catch (error) {
    state.submitting = false
    state.uploading = ''
    state.error = `订单已创建，但${error.message}`
    await fetchOrders()
    return
  }
  state.submitting = false
  message.value = { type: 'success', text: `订单 #${result.data?.id ?? ''} 已发布到大厅，等待打手接单` }
  closePublishModal()
  await Promise.all([fetchOrders(), fetchOrdersOverview()])
}

// ── 订单卡片展示（标题 / 简介 / 价格 / 名额 / 附件缩略图 + Lightbox）──

function orderCardTitle(order) {
  return order.title || `#${order.id} ${order.game_name}`
}

function buildOrderSummary(order) {
  if (order.intro) return order.intro
  const detail = order.ai_tags?.detail || {}
  const requirements = Array.isArray(detail.requirements) ? detail.requirements.filter(Boolean) : []
  const pieces = [order.service_type, order.server, detail.role, requirements[0]].filter(Boolean)
  if (pieces.length) return pieces.join(' · ')
  const raw = order.description_raw || order.description || ''
  return raw.length > 28 ? `${raw.slice(0, 28)}...` : raw
}

function orderPriceLabel(order) {
  return formatOrderPrice(order)
}

function orderClaimLabel(order) {
  return `当前情况 ${Number(order.claimed_count ?? 0)}/${Number(order.max_claims ?? 0)}`
}

// 发布人（用户发单时序列化带 user；管理员发单无托管）
function orderPublisher(order) {
  return order.user?.username || (order.user_id != null ? `用户 #${order.user_id}` : '')
}

// 区分来源：管理员自己派的 vs 普通用户派的
function isUserPublished(order) {
  return order.user?.role && order.user.role !== 'ADMIN'
}

function orderEscrowLabel(order) {
  const amount = Number(order.escrow_amount ?? 0)
  return amount > 0 ? `托管 ${formatPrice(amount)}` : ''
}

// 附件归一化：元素为 {url,name} 对象（后端 OrderAttachment）或历史遗留字符串
function normalizeOrderAttachments(value) {
  if (!Array.isArray(value)) return []
  return value
    .map((item) => (typeof item === 'string' ? { url: item, name: '' } : { url: item?.url || '', name: item?.name || '' }))
    .filter((item) => item.url)
}

const orderLightbox = ref({ visible: false, images: [], index: 0 })

function openOrderLightbox(order, index) {
  orderLightbox.value = { visible: true, images: normalizeOrderAttachments(order.attachments), index }
}

// DELIVERED 在派单语境下是"待老板审核"；取消协商挂起时显「申请取消中」
function dispatchStatusLabel(order) {
  if (getOrderDisplayStatus(order) === 'CANCELLING') return '申请取消中'
  return order.status === 'DELIVERED' ? '待审核' : getOrderStatusLabel(order.status)
}

// ── 游戏管理（GET/POST/PUT/DELETE /admin/games，全量含未上架）──

const gameStatusFilter = ref('')
const gameModal = ref(null)
const gameDeleteModal = ref(null)
const selectedGameIds = ref([])
const logoInputs = ref({})
const selectedOrderIds = ref([])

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
    message.value = { type: 'success', text: action === 'delete' ? '游戏已批量删除' : action === 'activate' ? '游戏已批量上架' : '游戏已批量下架' }
    selectedGameIds.value = []
  } else message.value = { type: 'error', text: formatApiError(result.error) || '批量操作失败' }
}

function handleLogoChange(gameId, event) {
  const file = event.target.files?.[0]
  if (!file) return
  submittingKey.value = `logo-${gameId}`
  gamesStore.uploadLogo(gameId, file).then((result) => {
    message.value = result.success ? { type: 'success', text: 'Logo 已更新' } : { type: 'error', text: result.error || 'Logo 上传失败' }
    submittingKey.value = ''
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
      state.error = formatApiError(result.error) || '创建失败'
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
    message.value = { type: 'success', text: `已创建「${result.data.name}」（默认下架，需手动上架）` }
    closeGameModal()
    return
  }

  const result = await gamesStore.updateGame(state.id, {
    name: state.name.trim(),
    sort_order: Number(state.sort_order) || 0,
  })
  state.submitting = false
  if (!result.success) {
    state.error = formatApiError(result.error) || '保存失败'
    return
  }
  message.value = { type: 'success', text: `已更新「${result.data.name}」` }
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
    state.error = formatApiError(result.error) || '删除失败'
    return
  }
  message.value = { type: 'success', text: `已删除「${state.name}」` }
  closeGameDeleteModal()
}

async function toggleGameStatus(game) {
  submittingKey.value = `game-${game.id}`
  const result = await gamesStore.updateGame(game.id, { is_active: !game.is_active })
  if (result.success) {
    message.value = { type: 'success', text: game.is_active ? '已下架' : '已上架' }
  } else {
    message.value = { type: 'error', text: formatApiError(result.error) || '操作失败' }
  }
  submittingKey.value = ''
}

function refreshDashboard(tab = activeTab.value) {
  if (tab === 'orders') return Promise.all([fetchOrders(), fetchOrdersOverview()])
  if (tab === 'games') return fetchGamesWithFilter()
  if (tab === 'afterSales') return fetchAfterSales(1)
  if (tab === 'withdrawals') return fetchWithdrawals(1)
  dashboardRefresh.value += 1
}

const dashboardRefresh = ref(0)
watch(activeTab, (tab) => refreshDashboard(tab), { immediate: true })

// Shared state keeps selection, dialogs and transactions consistent across lazy panels.
provide('admin-panel-context', { canManageFunds, canDispatch, AFTER_SALE_STATUS_OPTIONS, ORDER_STATUS_OPTIONS, WITHDRAWAL_STATUS_OPTIONS, adjustForm, adjustMessage, afterSaleBoosterName, afterSaleBossName, afterSaleImageList, afterSaleOrderId, afterSaleOrderLabel, afterSaleReasonDetail, afterSaleSearch, afterSaleStatus, afterSalesStore, allPageSelected, buildOrderSummary, bulkGameAction, bulkOrderAction, canSelectWithdrawal, changeWithdrawalChannel, clearWithdrawalSelection, dispatchStatusLabel, fetchAfterSales, fetchGamesWithFilter, fetchOrders, fetchWithdrawals, formatDateTime, formatPrice, gameStatusFilter, gameStatusOptions, gamesStore, getAfterSaleStatusLabel, getAfterSaleStatusTagClass, getChannelLabel, getGameCategoryMeta, getGamePlatformLabel, getOrderDisplayStatus, getOrderStatusBadgeClass, getWithdrawalStatusLabel, getWithdrawalStatusTagClass, goDispatchDetail, handleGamePageChange, handleLogoChange, handleOrderSearch, isAdmin, isUserPublished, isWithdrawalSelected, loadingGames, loadingOrders, loadingWithdrawals, messageClass, normalizeOrderAttachments, openAfterSaleApproveModal, openAfterSaleCloseModal, openAfterSaleLightbox, openAfterSaleRejectModal, openGameCreateModal, openGameDeleteModal, openGameEditModal, openOrderLightbox, openPayoutBatchModal, openPublishModal, openWithdrawalDetail, orderCardTitle, orderClaimLabel, orderEscrowLabel, orderPriceLabel, orderPublisher, orderSearch, orderStatusFilter, orders, ordersOverview, ordersPagination, pageSelectableWithdrawals, resetOrderFilters, selectAllMatchingFilter, selectablePreview, selectedGameIds, selectedOrderIds, selectedWithdrawalIds, selectedWithdrawalTotal, submitAdjust, submittingKey, toggleGameStatus, togglePageSelection, toggleWithdrawalSelection, walletStore, withdrawalApplicant, withdrawalChannel, withdrawalChannelPills, withdrawalStatus })
</script>

<template>
  <div class="page-shell space-y-6">
    <section v-if="activeTab !== 'orders'" class="admin-overview surface-card hidden md:block">
      <h1 class="text-lg font-semibold text-ink-1">运营管理台</h1>

    </section>

    <div v-if="message.text" :class="messageClass(message.type)">{{ message.text }}</div>

    <section class="surface-card p-4 sm:p-5">
      <div class="flex items-center gap-3">
        <div class="min-w-0 flex-1">
          <label class="flex items-center gap-3 md:hidden">
            <span class="shrink-0 text-sm text-ink-2">切换模块</span>
            <select class="input min-h-[44px] flex-1" :value="activeModule?.key" @change="selectModule($event.target.value)">
              <optgroup v-for="group in visibleGroups" :key="group.label" :label="group.label">
                <option v-for="item in group.items" :key="item.key" :value="item.key">{{ item.label }}</option>
              </optgroup>
            </select>
          </label>
          <div class="hidden md:block">
            <nav class="tab-bar tab-bar--grouped" aria-label="管理台模块">
              <div v-for="group in visibleGroups" :key="group.label" class="tab-group" role="group" :aria-label="group.label">
                <span class="tab-group__label">{{ group.label }}</span>
                <button v-for="item in group.items" :key="item.key" type="button"
                        :class="activeModule?.key === item.key ? 'tab-pill-active' : 'tab-pill'"
                        :aria-current="activeModule?.key === item.key ? 'page' : undefined" @click="selectModule(item.key)">
                  {{ item.label }} <span v-if="moduleBadge(item)" class="tag !bg-warning-soft !text-warning">{{ moduleBadge(item) }}</span>
                </button>
              </div>
            </nav>
          </div>
        </div>
        <button class="btn-secondary shrink-0 !px-4 !py-2" @click="refreshDashboard()">刷新</button>
      </div>
    </section>

    <nav v-if="activeModule?.children?.length" class="flex flex-wrap gap-2" aria-label="模块子页面"><button v-for="child in activeModule.children" :key="child.key" type="button" :class="child.key === activeTab ? 'tab-pill-active' : 'tab-pill'" @click="selectModule(child.key)">{{ child.label }} <span v-if="todos[child.key]" class="ml-1">{{ todos[child.key] }}</span></button></nav>
    <div :key="dashboardRefresh" class="contents">
    <AdminDashboard v-if="activeTab === 'dashboard'" />
    <AdminModeration v-else-if="activeTab === 'moderation'" />
    <AdminDatabaseBackup v-else-if="activeTab === 'backup'" />
    <AdminProducts v-else-if="activeTab === 'products'" />
    <AdminBoosterApplications v-else-if="activeTab === 'boosterApplications'" />
    <AdminOrderAnalytics v-else-if="activeTab === 'order-analytics'" />
    <AdminAudit v-else-if="activeTab === 'audit'" />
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

    <!-- 提现详情弹窗：申请全量信息 + 收款二维码 + 处理按钮 -->
    <div v-if="withdrawalDetail" class="modal-scrim modal-scrim--sheet">
      <div class="absolute inset-0" aria-hidden="true" @click="closeWithdrawalDetail"></div>

      <div class="modal-card modal-sheet" role="dialog" aria-modal="true" aria-label="提现详情">
        <div class="relative z-10">
          <div class="flex items-start justify-between gap-3">
            <div class="min-w-0">
              <h3 class="text-2xl font-semibold text-ink-1">提现详情</h3>
              <p class="mt-2 text-sm text-ink-2">
                #{{ withdrawalDetail.id }} · {{ withdrawalApplicant(withdrawalDetail) }} ·
                <span class="font-semibold tabular-nums text-price">{{ formatPrice(withdrawalDetail.amount) }}</span>
                <span v-if="Number(withdrawalDetail.fee_amount) > 0" class="ml-1 text-xs tabular-nums text-ink-3">
                  （手续费 {{ formatPrice(withdrawalDetail.fee_amount) }} · 实际打款 {{ formatPrice(withdrawalDetail.net_amount) }}）
                </span>
              </p>
            </div>
            <button type="button" class="btn-ghost shrink-0 !px-4 !py-2" @click="closeWithdrawalDetail">关闭</button>
          </div>

          <div class="mt-5 grid gap-3 sm:grid-cols-2">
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
              <p class="info-tile__value break-words">{{ withdrawalDetail.account_no || '-' }}</p>
            </div>
            <div class="info-tile">
              <p class="info-tile__label">申请时间</p>
              <p class="info-tile__value">{{ formatDateTime(withdrawalDetail.created_at) }}</p>
            </div>
            <div v-if="withdrawalDetail.paid_at" class="info-tile">
              <p class="info-tile__label">打款时间</p>
              <p class="info-tile__value">{{ formatDateTime(withdrawalDetail.paid_at) }}</p>
            </div>
          </div>

          <div v-if="withdrawalDetail.status === 'REJECTED' && withdrawalDetail.reject_reason" class="message-error mt-4">
            驳回原因：{{ withdrawalDetail.reject_reason }}
          </div>
          <div v-if="withdrawalDetail.payment_reference" class="message-info mt-4">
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
              <SignedImage :raw-url="withdrawalDetail.qrcode_url" alt="收款二维码" class="h-40 w-40 object-cover" loading="lazy" />
            </button>
            <p v-else class="mt-2 text-sm text-ink-3">未上传二维码</p>
          </div>

          <p v-if="withdrawalDetail.in_transit_at && ['PENDING', 'APPROVED'].includes(withdrawalDetail.status)" class="mt-4 text-warning">渠道代付在途。请在批次 #{{ withdrawalDetail.payout_batch_id }} 导入回执后核销。</p>
          <div class="mt-6 flex flex-wrap justify-end gap-3">
            <button
              v-if="withdrawalDetail.status === 'PENDING' && !withdrawalDetail.in_transit_at"
              type="button"
              class="btn-primary !px-5 !py-2"
              :disabled="submittingKey === `withdrawal-${withdrawalDetail.id}`"
              @click="approveWithdrawal(withdrawalDetail)"
            >
              {{ submittingKey === `withdrawal-${withdrawalDetail.id}` ? '提交中...' : '通过' }}
            </button>
            <button
              v-if="withdrawalDetail.status === 'PENDING' && !withdrawalDetail.in_transit_at"
              type="button"
              class="btn-secondary !px-5 !py-2"
              @click="openRejectModal(withdrawalDetail)"
            >
              驳回
            </button>
            <button
              v-if="withdrawalDetail.status === 'APPROVED' && !withdrawalDetail.in_transit_at"
              type="button"
              class="btn-primary !px-5 !py-2"
              @click="openMarkPaidModal(withdrawalDetail)"
            >
              标记已打款
            </button>
          </div>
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
              <label class="label" for="publish-attachments">图片附件（可选）</label>
              <input id="publish-attachments" type="file" accept="image/png,image/jpeg,image/webp" multiple class="input min-h-[44px]" @change="publishModal.attachments = $event.target.files" />
              <p class="mt-1 text-xs text-ink-3">最多5张，支持 PNG、JPEG、WebP，单张不超过10MB。</p>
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
                <label class="label" for="game-logo">Logo（可选）</label>
                <input id="game-logo" type="file" accept="image/*" class="input min-h-[44px]" @change="gameModal.logo = $event.target.files?.[0] || null" />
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
