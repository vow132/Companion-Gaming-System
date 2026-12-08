import { computed, ref } from 'vue'
import api from '@/utils/api'
import { parsePayoutDelay, serviceFeeBreakdown } from '@/utils/display'

/** Admin publication, required fields, fee/delay presets and attachments. */
export function useAdminPublishing(context) {
  const { gamesStore, serviceFeeStore, ordersStore } = context

  const globalServiceFeeRate = ref(0)

  const individualServiceFeeEnabled = ref(false)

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
      state.error = context.formatApiError(result.error) || '发布失败'
      return
    }

    try {
      await uploadOrderAttachments(result.data.id, state.attachments, state)
    } catch (error) {
      state.submitting = false
      state.uploading = ''
      state.error = `订单已创建，但${error.message}`
      await context.fetchOrders()
      return
    }
    state.submitting = false
    context.message.value = { type: 'success', text: `订单 #${result.data?.id ?? ''} 已发布到大厅，等待打手接单` }
    closePublishModal()
    await Promise.all([context.fetchOrders(), context.fetchOrdersOverview()])
  }

  return {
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
    submitPublishModal
  }
}
