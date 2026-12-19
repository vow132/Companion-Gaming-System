import { computed, ref, watch } from 'vue'
import { checkoutDraft, setCheckoutTrade } from '@/utils/checkoutDraft'
import api from '@/utils/api'

/** Recharge creation and checkout payment recovery. */
export function useWalletRecharge(context) {
  const { authStore, walletStore, router } = context

  const checkoutRecharge = ref(false)

  const resumeCheckout = computed(() => checkoutDraft(authStore.user?.id))

  // ── 易支付充值 ──
  const rechargeConfig = computed(() => walletStore.rechargeConfig)

  const rechargeForm = ref({ amount: '', paymentMethod: '' })

  const rechargeError = ref('')

  const rechargeMessage = ref({ type: '', text: '' })

  const submittingRecharge = ref(false)

  const showRechargeModal = ref(false)

  const RECHARGE_PRESETS = [50, 100, 200, 500, 1000]

  function openRecharge() {
    rechargeError.value = ''
    rechargeMessage.value = { type: '', text: '' }
    showRechargeModal.value = true
  }

  function openRechargeWithAmount(amount) {
    rechargeForm.value.amount = String(amount)
    openRecharge()
  }

  function closeRecharge() {
    if (submittingRecharge.value) return
    showRechargeModal.value = false
  }

  // 充值记录状态标签统一走 store 的 RECHARGE_STATUS_META（含 FAILED），
  // 避免用户端与后台「支付记录」两处文案各写一份、改一处漏一处。
  function getRechargeMethodLabel(type) {
    return rechargeConfig.value.pay_methods.find((item) => item.type === type)?.name || type || '-'
  }

  // 易支付要求 POST 表单提交，用 params 构造隐藏表单并提交，把浏览器带到支付页
  function submitPayForm(payUrl, params) {
    if (!payUrl || !params) return
    const form = document.createElement('form')
    form.method = 'POST'
    form.action = payUrl
    form.style.display = 'none'
    Object.entries(params).forEach(([key, value]) => {
      const input = document.createElement('input')
      input.type = 'hidden'
      input.name = key
      input.value = String(value)
      form.appendChild(input)
    })
    document.body.appendChild(form)
    form.submit()
    document.body.removeChild(form)
  }

  function validateRechargeForm() {
    const amount = Number(rechargeForm.value.amount)
    const min = Number(rechargeConfig.value.min_amount)
    const minText = rechargeConfig.value.min_amount || '1.00'

    if (rechargeForm.value.amount === '' || !Number.isFinite(amount) || amount < min) {
      rechargeError.value = `充值金额不能低于 ${minText} 元`
      return false
    }
    if (!rechargeForm.value.paymentMethod) {
      rechargeError.value = '请选择支付方式'
      return false
    }
    rechargeError.value = ''
    return true
  }

  async function submitRecharge() {
    rechargeMessage.value = { type: '', text: '' }
    if (!validateRechargeForm()) {
      return
    }

    submittingRecharge.value = true
    const result = await walletStore.createRecharge(
      Number(rechargeForm.value.amount),
      rechargeForm.value.paymentMethod
    )
    submittingRecharge.value = false

    if (!result.success) {
      rechargeMessage.value = { type: 'error', text: result.error || '创建充值订单失败' }
      return
    }

    rechargeMessage.value = { type: 'success', text: '正在跳转到支付页面…' }
    showRechargeModal.value = false
    if (checkoutRecharge.value && result.data?.trade_no) setCheckoutTrade(authStore.user.id, result.data.trade_no)
    submitPayForm(result.data?.pay_url, result.data?.params)
    await Promise.all([walletStore.fetchMyRecharges({ page: 1 }), walletStore.fetchWallet()])
  }

  function handleRechargesPage(page) {
    if (page < 1 || page > context.myRechargesPagination.value.pages || page === context.myRechargesPagination.value.page) {
      return
    }
    walletStore.fetchMyRecharges({ page })
  }

  async function fetchRechargeData() {
    // 管理员同样可以充值（便于联调），因此不做角色区分
    await Promise.all([
      walletStore.fetchRechargeConfig(),
    ])
  }

  let paymentPollTimer

  let checkingPayment = false

  let walletMounted = false

  let paymentChecks = 0

  async function checkCheckoutPayment() {
    const draft = checkoutDraft(authStore.user?.id)
    if (!walletMounted || !draft?.tradeNo || document.hidden || checkingPayment) return
    checkingPayment = true
    clearTimeout(paymentPollTimer)
    try {
      const { data } = await api.get(`/wallet/recharge/mine/${encodeURIComponent(draft.tradeNo)}`)
      if (!walletMounted || checkoutDraft(authStore.user?.id)?.tradeNo !== draft.tradeNo) return
      if (data.status === 'SUCCESS') {
        setCheckoutTrade(authStore.user.id, null)
        await walletStore.fetchWallet()
        if (walletMounted) router.replace({ name: 'boss-checkout', params: { id: draft.productId }, query: { resume: '1' } })
        return
      }
      if (['FAILED', 'CLOSED'].includes(data.status)) {
        setCheckoutTrade(authStore.user.id, null)
        return
      }
    } catch { /* Temporary failures are retried while the order is pending. */ }
    finally { checkingPayment = false }
    if (++paymentChecks < 15 && walletMounted) paymentPollTimer = setTimeout(checkCheckoutPayment, 4000)
  }

  function resumePaymentCheck() {
    if (!document.hidden) {
      paymentChecks = 0
      checkCheckoutPayment()
    }
  }

  function installWalletRechargeEffects() {
    // 充值方式配置到位后默认选中第一项（避免按钮组空选）
    watch(
      rechargeConfig,
      (config) => {
        const methods = config?.pay_methods || []
        if (methods.length && !methods.some((item) => item.type === rechargeForm.value.paymentMethod)) {
          rechargeForm.value.paymentMethod = methods[0].type
        }
      },
      { immediate: true }
    )
  }

  return {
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
    get paymentPollTimer() { return paymentPollTimer },
    set paymentPollTimer(value) { paymentPollTimer = value },
    get checkingPayment() { return checkingPayment },
    set checkingPayment(value) { checkingPayment = value },
    get walletMounted() { return walletMounted },
    set walletMounted(value) { walletMounted = value },
    get paymentChecks() { return paymentChecks },
    set paymentChecks(value) { paymentChecks = value },
    checkCheckoutPayment,
    resumePaymentCheck,
    installWalletRechargeEffects
  }
}
