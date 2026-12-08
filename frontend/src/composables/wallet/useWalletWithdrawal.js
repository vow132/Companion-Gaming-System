import { computed, reactive, ref } from 'vue'
import { WITHDRAWAL_CHANNELS } from '@/stores/wallet'
import { quotaNotice, validateWithdrawAmount } from '@/utils/withdrawRules'
import { rawKeyFor } from '@/utils/signedImage'
import { formatPrice } from '@/utils/display'

/** Withdrawal form, fees, channel QR attachments and shortcut focus. */
export function useWalletWithdrawal(context) {
  const { withdrawalSettings, walletStore } = context

  // 钱包头部「提现」快捷入口：新用户常常不知道页面下方还有申请提现区，
  // 点按钮直接平滑滚过去，并短暂高亮目标卡片，避免只跳转、找不到落点。
  const withdrawSectionRef = ref(null)

  const withdrawHighlighted = ref(false)

  let withdrawHighlightTimer = null

  function scrollToWithdraw() {
    withdrawSectionRef.value?.scrollIntoView({ behavior: 'smooth', block: 'start' })
    withdrawHighlighted.value = true
    if (withdrawHighlightTimer) window.clearTimeout(withdrawHighlightTimer)
    withdrawHighlightTimer = window.setTimeout(() => {
      withdrawHighlighted.value = false
    }, 1800)
  }

  const withdrawForm = ref({ amount: '', channel: 'ALIPAY', account_name: '', account_no: '' })

  const formErrors = ref({})

  const withdrawMessage = ref({ type: '', text: '' })

  const submittingWithdrawal = ref(false)

  // 渠道开关：后台关闭的渠道在表单里禁用并标注（BANK 恒开），提交时服务端还会再拦一次
  const channelOptions = computed(() =>
    WITHDRAWAL_CHANNELS.map((channel) => {
      const enabled = withdrawalSettings.isChannelEnabled(channel.value)
      return {
        value: channel.value,
        label: enabled ? channel.label : `${channel.label}（暂未开放）`,
        enabled,
      }
    })
  )

  // 当前选中的渠道被后台关掉时（设置变更 / 缓存过期）在表单内提示更换
  const currentChannelDisabled = computed(() => {
    const option = channelOptions.value.find((item) => item.value === withdrawForm.value.channel)
    return option ? !option.enabled : false
  })

  // ── 收款二维码（ALIPAY / WECHAT 可选，PNG/JPEG/WebP ≤10MB）──
  function emptyQrcode() { return { image: null, uploading: false, error: '' } }

  const channelQrcodes = reactive({ ALIPAY: emptyQrcode(), WECHAT: emptyQrcode() })

  const channelQrcode = computed(() => channelQrcodes[withdrawForm.value.channel])

  const QRCODE_TYPES = ['image/png', 'image/jpeg', 'image/webp']

  const QRCODE_MAX_SIZE = 10 * 1024 * 1024

  async function handleQrcodeChange(event) {
    // 捕获本次上传所属的数据，即使用户在等待期间切换渠道也不会串码。
    const attachment = channelQrcode.value
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file || !attachment || attachment.uploading || submittingWithdrawal.value) return
    attachment.error = ''
    if (!QRCODE_TYPES.includes((file.type || '').toLowerCase())) {
      attachment.error = '二维码仅支持 PNG、JPEG、WebP 图片'
      return
    }
    if (file.size > QRCODE_MAX_SIZE) {
      attachment.error = '二维码图片不能超过 10MB'
      return
    }
    attachment.uploading = true
    try {
      const result = await walletStore.uploadWithdrawalQrcode(file)
      if (result.success) attachment.image = result.data
      else attachment.error = result.error || '二维码上传失败'
    } finally {
      attachment.uploading = false
    }
  }

  // 提现机会提示：now 每秒推进，跨过刷新点（如下午 12:00 / 间隔到期）时自动解除禁用
  const withdrawQuotaNotice = computed(() => quotaNotice(walletStore.quota, context.now.value))

  // 提现手续费：后台按百分比配置，申请时从提现金额中扣除，实际到账 = 申请金额 - 手续费。
  const withdrawalFeeRate = computed(() => {
    const rate = Number(walletStore.quota?.withdrawal_fee_rate ?? 0)
    return Number.isFinite(rate) && rate > 0 ? rate : 0
  })

  const withdrawalAmountValue = computed(() => {
    const value = Number(withdrawForm.value.amount)
    return Number.isFinite(value) && value > 0 ? value : 0
  })

  const withdrawalFeeAmount = computed(() => {
    if (!withdrawalFeeRate.value || !withdrawalAmountValue.value) return 0
    // 费率是百分数：100 × 5% = 5.00；四舍五入到分
    return Math.round(withdrawalAmountValue.value * withdrawalFeeRate.value) / 100
  })

  const withdrawalNetAmount = computed(() =>
    Math.max(withdrawalAmountValue.value - withdrawalFeeAmount.value, 0)
  )

  function validateWithdrawForm() {
    const errors = {}

    const amountError = validateWithdrawAmount(withdrawForm.value.amount, walletStore.wallet.available_balance)
    if (amountError) {
      errors.amount = amountError
    }

    if (!withdrawForm.value.account_name.trim()) {
      errors.account_name = '请填写收款人姓名'
    }

    if (!withdrawForm.value.account_no.trim()) {
      errors.account_no = '请填写收款账号'
    }

    formErrors.value = errors
    return Object.keys(errors).length === 0
  }

  const withdrawalDisabled = computed(() => !context.balanceReady.value || submittingWithdrawal.value ||
    walletStore.submitting || channelQrcode.value?.uploading || currentChannelDisabled.value || withdrawQuotaNotice.value.blocked)

  async function submitWithdrawal() {
    if (withdrawalDisabled.value) return
    withdrawMessage.value = { type: '', text: '' }
    if (!validateWithdrawForm()) {
      return
    }

    submittingWithdrawal.value = true
    const payload = {
      amount: Number(withdrawForm.value.amount),
      channel: withdrawForm.value.channel,
      account_name: withdrawForm.value.account_name.trim(),
      account_no: withdrawForm.value.account_no.trim(),
    }
    const image = channelQrcode.value?.image
    if (image?.url) {
      payload.qrcode_url = rawKeyFor(image.url) || image.url
    }
    const result = await walletStore.createWithdrawal(payload)

    if (result.success) {
      const feeText = withdrawalFeeAmount.value > 0
        ? `，扣除手续费 ${formatPrice(withdrawalFeeAmount.value)} 后预计到账 ${formatPrice(withdrawalNetAmount.value)}`
        : ''
      withdrawMessage.value = {
        type: 'success',
        text: `提现申请已提交${feeText}，请等待管理员审核打款`,
      }
      withdrawForm.value = {
        amount: '',
        channel: withdrawForm.value.channel,
        account_name: withdrawForm.value.account_name,
        account_no: withdrawForm.value.account_no,
      }
      formErrors.value = {}
      channelQrcodes.ALIPAY = emptyQrcode()
      channelQrcodes.WECHAT = emptyQrcode()
      await Promise.all([
        walletStore.fetchWallet(),
        walletStore.fetchMyWithdrawals({ page: 1 }),
        walletStore.fetchTransactions({ page: 1 }),
        walletStore.fetchQuota(),
      ])
    } else {
      withdrawMessage.value = { type: 'error', text: result.error || '提交失败' }
      // 后端也以售后文案拒绝时（进行中售后列表还没刷新到的竞态），就地抬起冻结提示
      if (/售后/.test(result.error || '')) {
        context.afterSaleBlockedByServer.value = true
      }
    }
    submittingWithdrawal.value = false
  }

  return {
    withdrawSectionRef,
    withdrawHighlighted,
    get withdrawHighlightTimer() { return withdrawHighlightTimer },
    set withdrawHighlightTimer(value) { withdrawHighlightTimer = value },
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
  }
}
