import { ref } from 'vue'
import api from '@/utils/api'
import { formatOrderPrice, formatPrice } from '@/utils/display'
import { getOrderDisplayStatus, getOrderStatusLabel } from '@/utils/order'

/** Admin order requests, search, dispatch controls and card presentation. */
export function useAdminOrders(context) {
  const { router, walletStore } = context

  const orders = ref([])

  const loadingOrders = ref(false)

  // 派单管理筛选：关键词（订单号/游戏/标题/需求，走后端 q）+ 状态下拉；
  // 分页信息来自响应（此前只拉前 50 条且无翻页，第 51 条起的订单后台看不到）。
  const orderSearch = ref('')

  const orderStatusFilter = ref('')

  const ordersPagination = ref({ page: 1, pages: 0, total: 0 })

  // 顶部汇总条的数字不受当前筛选影响：page_size=1 只取 total（两条轻量请求）
  const ordersOverview = ref({ total: 0, pendingReview: 0 })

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
      context.message.value = { type: 'error', text: error.message || '加载失败' }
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
    context.submittingKey.value = `order-control-${orderId}`
    try {
      const response = await api.put(`/orders/${orderId}/claim-control`, { action })
      const index = orders.value.findIndex((order) => order.id === orderId)
      if (index !== -1) orders.value.splice(index, 1, response.data)
      context.message.value = { type: 'success', text: '订单控制已更新' }
    } catch (error) { context.message.value = { type: 'error', text: error.message || '订单控制失败' } }
    finally { context.submittingKey.value = '' }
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

  // ── 弹窗（派单 / 驳回提现 / 标记已打款）──

  function openAssignModal(order) {
    context.modal.value = {
      type: 'assign',
      orderId: order.id,
      gameName: order.game_name,
      booster_id: '',
      reason: '',
      error: '',
      submitting: false,
    }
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

  const selectedOrderIds = ref([])

  async function submitAssignment(state) {
    const boosterId = Number(state.booster_id)
    if (!state.booster_id || !Number.isInteger(boosterId) || boosterId <= 0) {
      state.error = '请填写有效的打手用户 ID'
      return false
    }
    state.submitting = true
    const result = await walletStore.assignOrder(state.orderId, boosterId, state.reason.trim())
    if (!result.success) {
      state.error = result.error || '派单失败'
      return false
    }
    context.message.value = { type: 'success', text: `订单 #${state.orderId} 已派单` }
    await fetchOrders()
    return true
  }

  return {
    submitAssignment,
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
    selectedOrderIds
  }
}
