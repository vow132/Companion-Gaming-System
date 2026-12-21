import { computed, ref } from 'vue'
import { createFundRequestKey } from '@/utils/fundRequestKey'

/** Withdrawal filtering, durable selection and individual payment review. */
export function useAdminWithdrawals(context) {
  const { walletStore } = context

  const loadingWithdrawals = computed(() => walletStore.adminWithdrawalsLoading)

  const withdrawalStatus = ref('PENDING')

  // 提现分类（渠道）筛选：支付宝 / 微信 / 银行卡
  const withdrawalChannel = ref('ALIPAY')

  // 勾选加入打款批次的提现单 id（仅待审核 / 待打款可勾选；按勾选顺序排列）
  const selectedWithdrawalIds = ref([])

  // 已选 id → 金额（Number）。与 id 列表并存的单独 map，翻页/切筛选不清空时仍能算出合计
  const selectedWithdrawalAmounts = ref({})

  // 「全选当前筛选」的预览数据（count / total_amount / exceeded）；随列表加载一起刷新
  const selectablePreview = ref(null)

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
    context.message.value = { type: 'info', text: '已切换提现分类，之前的勾选已清空' }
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
    context.message.value = {
      type: 'success',
      text: `已选入 ${preview.count} 笔，可翻页继续勾选或直接创建批次`,
    }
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
    context.orderLightbox.value = { visible: true, images: [{ url: item.qrcode_url, name: '收款二维码' }], index: 0 }
  }

  async function approveWithdrawal(item) {
    context.submittingKey.value = `withdrawal-${item.id}`
    const result = await walletStore.reviewWithdrawal(item.id, 'approve')
    if (result.success) {
      // 处理过的单不再是可勾选状态，从勾选里摘掉，避免合计里留一笔死单
      removeWithdrawalFromSelection(item.id)
      context.message.value = { type: 'success', text: '提现申请已通过，等待打款' }
      if (withdrawalDetail.value?.id === item.id) closeWithdrawalDetail()
      await fetchWithdrawals(walletStore.adminWithdrawalsPagination.page)
    } else {
      context.message.value = { type: 'error', text: result.error || '操作失败' }
    }
    context.submittingKey.value = ''
  }

  function openRejectModal(item) {
    closeWithdrawalDetail()
    context.modal.value = {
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
    context.modal.value = {
      type: 'mark-paid',
      withdrawalId: item.id,
      // 展示渠道实际打款额（已扣手续费），避免管理员按申请金额多打
      amount: item.net_amount ?? item.amount,
      payment_reference: '',
      error: '',
      submitting: false,
    }
  }

  async function submitWithdrawalDecision(state) {
    if (state.type === 'reject' && !state.reason.trim()) {
      state.error = '请填写驳回原因'
      return false
    }
    if (state.type === 'mark-paid' && !state.payment_reference.trim()) {
      state.error = '请填写打款流水号'
      return false
    }
    state.submitting = true
    const result = state.type === 'reject'
      ? await walletStore.reviewWithdrawal(state.withdrawalId, 'reject', state.reason.trim())
      : await walletStore.markPaid(state.withdrawalId, state.payment_reference.trim(), state.requestKey ||= createFundRequestKey())
    if (!result.success) {
      state.error = result.error || '操作失败'
      return false
    }
    // Terminal/removed entries cannot remain in a payout batch or its total.
    if (!result.data?.approval_id) removeWithdrawalFromSelection(state.withdrawalId)
    context.message.value = { type: 'success', text: result.data?.approval_id ? result.data.message : (state.type === 'reject' ? '提现申请已驳回' : '已标记已打款') }
    await fetchWithdrawals(walletStore.adminWithdrawalsPagination.page)
    return true
  }

  return {
    submitWithdrawalDecision,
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
    openMarkPaidModal
  }
}
