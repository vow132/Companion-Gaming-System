import { computed, ref } from 'vue'
import api from '@/utils/api'
import { promptWithCheckDialog } from '@/utils/dialog'
import { getAcceptWaitMeta, serverNow } from '@/utils/display'
import { measureOrderFlowStage } from '@/utils/orderFlowTiming'

/** Preflight, acceptance gate, captcha retries and daily-limit/recharge recovery. */
export function useOrderAcceptance(context) {
  const { router, ordersStore, props } = context

  // 接单预检在飞锁：静默请求期间按钮不禁用、无反馈，用户连点会打出并发预检，
  // 先返回的响应被判 stale，反被误报成"被抢走"。
  const claimPreflightLoading = ref(false)

  // 预检确认订单已不可见（403/404）后，关闭失败弹窗时重新加载页面进入"已接走"态，
  // 避免页面继续渲染大厅缓存里过期的可接订单，诱导用户反复点击。
  let claimFailShouldReload = false

  // 两步抢单：详情页先弹「接手订单」，确认后才调 acceptOrder
  const showClaimModal = ref(false)

  // 接单失败中央强提醒（复用 modal-scrim/modal-card，保留顶部 errorMessage 的同时弹窗）
  const showClaimFailModal = ref(false)

  // 接单失败若是「可用余额不够冻结炸单赔付金」，弹窗里补缺口文案并给直达充值的按钮，
  // 让用户知道下一步该干什么（很多人看不懂裸的错误文案就来问）。
  const claimFailNeedsRecharge = computed(() => (context.errorMessage.value || '').includes('余额不足以冻结'))

  // 每日接单量达限：单独弹窗展示四项权益信息（你的权益/等级/当前接单数/上限），
  // 服务端 detail 为 {code:'daily_accept_limit', benefit, level, current, limit}。
  const showDailyLimitModal = ref(false)

  const dailyLimitInfo = ref(null)

  // 接单图形验证码（后台「接单需要验证码」开启时由详情响应
  // accept_captcha_required 告知）。验证码一次性消费：每次失败/重开弹窗都
  // 重新拉取，避免用已作废的 captcha_id 反复提交。
  const claimCaptchaId = ref('')

  const claimCaptchaCode = ref('')

  const claimCaptchaImage = ref('')

  const claimCaptchaLoading = ref(false)

  const claimCaptchaError = ref('')

  let claimCaptchaSeq = 0

  const claimCaptchaRequired = computed(() => Boolean(context.order.value?.accept_captcha_required))

  const claimCaptchaReady = computed(
    () => !claimCaptchaRequired.value || (!!claimCaptchaId.value && claimCaptchaCode.value.trim() !== ''),
  )

  async function refreshAcceptCaptcha({ autoRetry = true } = {}) {
    if (!claimCaptchaRequired.value) {
      clearClaimCaptcha()
      return
    }
    const seq = ++claimCaptchaSeq
    claimCaptchaLoading.value = true
    claimCaptchaError.value = ''
    let retryScheduled = false
    try {
      const orderId = context.order.value?.id
      if (!orderId) {
        claimCaptchaError.value = '订单信息加载中，请稍后重试'
        return
      }
      // 验证码绑定当前订单：服务端只接受本单的码，脚本预取的码不能跨单复用
      const response = await api.get('/orders/accept-captcha', {
        params: { order_id: orderId },
      })
      if (seq !== claimCaptchaSeq) return
      claimCaptchaId.value = response.data?.captcha_id || ''
      claimCaptchaImage.value = response.data?.image || ''
      if (!claimCaptchaId.value || !claimCaptchaImage.value) {
        claimCaptchaError.value = '验证码获取失败，请点击图片重试'
      }
    } catch (err) {
      if (seq !== claimCaptchaSeq) return
      claimCaptchaId.value = ''
      claimCaptchaImage.value = ''
      // 429 = 自己短时间开弹窗/刷新太多次被限流（每账号独立额度，与他人无关），
      // 稍等即可恢复，自动退避重试一次，用户不必自己点刷新。
      if (err?.status === 429) {
        const retryAfter = Math.max(
          1,
          Number(err?.original?.response?.data?.detail?.retry_after) || 2,
        )
        if (autoRetry) {
          retryScheduled = true
          claimCaptchaError.value = '操作过于频繁，正在重新加载…'
          setTimeout(() => {
            if (seq === claimCaptchaSeq && claimCaptchaRequired.value) {
              refreshAcceptCaptcha({ autoRetry: false })
            }
          }, retryAfter * 1000)
          return
        }
        claimCaptchaError.value = '操作过于频繁，请点图片重试'
        return
      }
      claimCaptchaError.value = err?.message || '验证码获取失败，请点击图片重试'
    } finally {
      // 已安排自动重试时保持 loading（文案显示"正在重新加载…"），
      // 由重试请求自己收尾；其余情况收掉 loading。
      if (seq === claimCaptchaSeq && !retryScheduled) {
        claimCaptchaLoading.value = false
      }
    }
  }

  function clearClaimCaptcha() {
    claimCaptchaSeq += 1
    claimCaptchaId.value = ''
    claimCaptchaCode.value = ''
    claimCaptchaImage.value = ''
    claimCaptchaError.value = ''
    claimCaptchaLoading.value = false
  }

  // 模板里 @click 会把 MouseEvent 作为第一个实参传进来，而
  // refreshAcceptCaptcha 的参数是选项对象；这里做一层薄封装避免误当作
  // { autoRetry } 解构（否则用户点图刷新时 autoRetry 退化为 undefined）。
  function handleRefreshCaptchaClick() {
    refreshAcceptCaptcha()
  }

  function goRechargeFromFail() {
    showClaimFailModal.value = false
    router.push({ name: 'wallet', query: { recharge: '1' } })
  }

  const rejectingDesignation = ref(false)

  async function rejectDesignation() {
    const result = await promptWithCheckDialog({
      title: '拒绝指定订单',
      message: '请填写拒绝指定订单的原因，提交后订单将退回给老板。',
      placeholder: '例如：时间冲突 / 暂不接该段位',
      checkboxLabel: '同时屏蔽此老板的新指定单',
      checkboxDefault: false,
      confirmText: '确认拒单',
      tone: 'danger',
      required: true,
      maxLength: 200,
    })
    if (!result) return
    rejectingDesignation.value = true
    try {
      await api.post(`/orders/${context.order.value.id}/reject-designation`, {
        reason: result.value,
        block_publisher: result.checked,
      })
      await context.loadDetail(context.order.value.id)
    } catch (e) {
      context.errorMessage.value = e.message || '拒单失败'
    } finally {
      rejectingDesignation.value = false
    }
  }

  // ── 指定接单 ──
  // 目标本人看到「指定给你」；发布人/管理员看到「指定给 @昵称」；其余可见者只看到「指定单」。
  // 昵称缺失时回退用户编号，全程不展示账号信息。
  const hasDesignatedBooster = computed(() => context.order.value?.designated_booster_id != null)

  const isDesignatedBooster = computed(() => (
    hasDesignatedBooster.value
    && context.currentUser.value?.id != null
    && Number(context.order.value.designated_booster_id) === Number(context.currentUser.value.id)
  ))

  const designatedBoosterName = computed(() => {
    if (!hasDesignatedBooster.value) return ''
    return context.order.value?.designated_booster?.username
      || `用户 #${context.order.value.designated_booster_id}`
  })

  const designationLabel = computed(() => {
    if (!hasDesignatedBooster.value) return '公开接单'
    if (isDesignatedBooster.value) return '指定给你'
    if ((context.isOwner.value || context.isAdmin.value) && designatedBoosterName.value) {
      return `指定给 @${designatedBoosterName.value}`
    }
    return '指定单'
  })

  // 发单人是否拉黑了当前查看者：服务端在本来可接的订单上下发标记，并固定
  // accept_blocked_reason 文案（不暴露发单人填写的备注）。
  const acceptBlocked = computed(() => Boolean(context.order.value?.accept_blocked))

  const acceptBlockedReason = computed(
    () => context.order.value?.accept_blocked_reason || '你已被该发布人拉黑，无法接此单',
  )

  // 等待时间尚未由服务端按当前查看者计算（如 WS 新单卡片/详情预填快照）：
  // 此时字段缺失不能当成「无需等待」，按钮也不能提前放开。
  const acceptWindowPending = computed(() => Boolean(context.order.value?.accept_window_pending))

  // 与订单大厅保持一致：LOCKED 多人订单只要仍有空余名额即可继续接单。
  const canAcceptOrder = computed(() => {
    const o = context.order.value
    if (!o || context.isOwner.value || context.hasClaimed.value || acceptBlocked.value) return false
    if (!['PENDING', 'LOCKED'].includes(o.status) || o.claim_status !== 'OPEN') return false
    if (o.is_archived || Number(o.claimed_count) >= Number(o.max_claims)) return false
    if (o.status === 'LOCKED' && Number(o.max_claims) <= 1) return false
    if (!o.deadline) return true
    const deadline = new Date(o.deadline)
    return !Number.isNaN(deadline.getTime()) && deadline.getTime() > serverNow()
  })

  // ── 抢单倒计时：每秒刷新 now，基于 accept_available_at 求剩余等待秒数 ──
  const now = ref(serverNow())

  let claimCountdownTimer = null

  // 服务端 400「还需等待 N 秒」时前端补一个本地等待截止：进入与 accept_available_at
  // 相同的倒计时禁用态，避免用户在闸门期内反复点按钮、反复吃 400（线上失败率 71%）。
  // 闸门以服务端为准，这里只是本地节流，归零即自动恢复可点。
  const acceptGateOverrideUntil = ref(0)

  const acceptGateOverrideSeconds = computed(() => {
    const diff = acceptGateOverrideUntil.value - now.value
    return diff > 0 ? Math.ceil(diff / 1000) : 0
  })

  const acceptWaitMeta = computed(() => getAcceptWaitMeta(context.order.value, now.value))

  // 取服务端等待（accept_available_at）与本地 400 补时的较大值：任一还在等待都禁用。
  const acceptWaitSeconds = computed(
    () => Math.max(acceptWaitMeta.value.remaining, acceptGateOverrideSeconds.value),
  )

  // 本单要求等待的总秒数（后端按当前用户所在阶梯下发，null=保证金模式关闭）
  const acceptRequiredWait = computed(() => acceptWaitMeta.value.total)

  const acceptWaitState = computed(() => {
    if (acceptWaitSeconds.value > 0) return 'waiting'
    if (acceptWindowPending.value) return 'pending'
    return acceptWaitMeta.value.state
  })

  const claimButtonLabel = computed(() => {
    if (context.hasClaimed.value) return '已接手订单'
    if (claimPreflightLoading.value) return '正在确认…'
    if (acceptWaitSeconds.value > 0) return `接手订单（${acceptWaitSeconds.value} 秒后可接）`
    if (acceptWindowPending.value) return '等待时间加载中…'
    return '接手订单'
  })

  const claimConfirmLabel = computed(() => {
    if (context.actionLoading.value) return '接手中…'
    if (acceptWaitSeconds.value > 0) return `接手订单（${acceptWaitSeconds.value} 秒后可接）`
    return '接手订单'
  })

  async function openClaimModal() {
    if (context.hasClaimed.value || context.actionLoading.value || claimPreflightLoading.value || acceptWaitSeconds.value > 0) {
      return
    }
    // 被发单人拉黑、或等待时间尚未由服务端计算时，不进入接单流程；
    // 服务端接单接口的 403/400 仍是最终兜底。
    if (acceptBlocked.value || acceptWindowPending.value) {
      return
    }
    context.errorMessage.value = ''
    context.successMessage.value = ''
    // 上一次弹窗残留的验证码一律作废（一次性、可能已被消费）
    clearClaimCaptcha()

    // 接单前拉一次最新快照：详情页停留期间别人可能刚抢走（后端有行锁会确定性
    // 拒绝，但先校验能立刻告知"手慢了"，不必等一个注定失败的往返）。
    // silent 不切全局 loading，避免又把整页打回骨架屏；在飞锁 + 按钮禁用
    // 保证用户拿到的反馈是确定性的，而不是并发预检互相作废后的假失败。
    claimPreflightLoading.value = true
    let fresh = { success: false }
    try {
      fresh = await ordersStore.fetchOrder(context.order.value.id, { silent: true })
    } catch (err) {
      fresh = { success: false, error: err?.message }
    } finally {
      claimPreflightLoading.value = false
    }
    // stale 只代表本次响应被更新的请求取代（并发刷新/连点），store 里已是最新
    // 快照，继续按最新数据判断即可——绝不能把它当成"被抢走"。
    if (!fresh.success && !fresh.stale) {
      showClaimModal.value = false
      if (fresh.status === 403 || fresh.status === 404) {
        // 单人单被抢走后非参与者就看不到订单了，这时刷新会 403/404；
        // 别把"无权访问此订单"裸丢给用户，说清是被抢走或已下架。
        context.errorMessage.value = '该单刚刚被其他打手接走或已下架，请返回大厅看其他订单'
        claimFailShouldReload = true
      } else {
        // 超时/断连/服务端异常不等于被抢走：照实说，别让用户以为单没了。
        context.errorMessage.value = fresh.error || '网络异常，请稍后重试'
      }
      showClaimFailModal.value = true
      return
    }
    // 预检拿到最新快照后重新判断：拉黑可能发生在页面打开之后；等待时间也可能
    // 刚从 pending 补算出来且仍在等待。两种情况都不打开验证码弹窗，改为操作卡提示。
    if (acceptBlocked.value) {
      showClaimModal.value = false
      context.errorMessage.value = acceptBlockedReason.value
      showClaimFailModal.value = true
      return
    }
    if (acceptWindowPending.value || acceptWaitSeconds.value > 0) {
      showClaimModal.value = false
      context.errorMessage.value = acceptWaitSeconds.value > 0
        ? `接单还需等待 ${acceptWaitSeconds.value} 秒，倒计时结束后再试`
        : '正在获取接单等待时间，请稍候…'
      return
    }
    if (!canAcceptOrder.value) {
      showClaimModal.value = false
      context.errorMessage.value = '手慢了，该单刚被其他打手接走或已停止接单，请看其他订单'
      showClaimFailModal.value = true
      return
    }
    showClaimModal.value = true
    // 预检拿到的最新快照决定本单是否需要接单验证码；拉取失败时弹窗内
    // 展示「点击重试」，确认按钮保持禁用，不会带着空验证码提交。
    if (claimCaptchaRequired.value) {
      refreshAcceptCaptcha()
    }
  }

  // 关闭"接手失败"强提醒：若失败原因是订单已不可见，顺手重载页面进入"已接走"态，
  // 让陈旧的接手按钮彻底消失。
  function closeClaimFailModal() {
    showClaimFailModal.value = false
    if (claimFailShouldReload) {
      claimFailShouldReload = false
      context.loadDetail(props.id).catch(() => {})
    }
  }

  function closeClaimModal() {
    if (context.actionLoading.value) {
      return
    }
    showClaimModal.value = false
  }

  // 服务端等待闸门 400 的文案形如「还需等待 5 秒」：解析出剩余秒数，用于本地补一个
  // 等待截止（与 accept_available_at 等价的禁用态）。解析不到返回 0。
  function parseAcceptWaitSeconds(message) {
    const match = /还需等待\s*(\d+)\s*秒/.exec(String(message || ''))
    if (!match) return 0
    const seconds = Number(match[1])
    return Number.isFinite(seconds) && seconds > 0 ? seconds : 0
  }

  // 满员/已被抢/已归档：订单已失效，刷新一次详情即可，重试无意义。
  function isUnavailableAcceptError(message) {
    return /满员|已被抢|已归档|已下架/.test(String(message || ''))
  }

  // 每日接单量达限的结构化错误（后端 detail dict）。非该类错误返回 null。
  function parseDailyLimitInfo(detail) {
    if (!detail || typeof detail !== 'object') return null
    if (detail.code !== 'daily_accept_limit') return null
    return {
      benefit: String(detail.benefit || '当前档位'),
      level: Number(detail.level) || 0,
      current: Number(detail.current) || 0,
      limit: Number(detail.limit) || 0,
    }
  }

  function closeDailyLimitModal() {
    showDailyLimitModal.value = false
  }

  async function handleConfirmClaim() {
    if (context.actionLoading.value) return
    // 按钮在缺验证码时是禁用态，这里再兜一层，避免键盘回车/程序化触发提交
    if (!claimCaptchaReady.value) {
      context.errorMessage.value = '请先输入验证码'
      return
    }
    context.actionLoading.value = true
    context.errorMessage.value = ''
    context.successMessage.value = ''
    let acceptSucceeded = false
    try {
      const orderId = context.order.value.id
      // 接单验证码开启时按后端契约带上 body；关闭时保持旧的无 body 请求
      const acceptPayload = claimCaptchaRequired.value
        ? { captcha_id: claimCaptchaId.value, captcha_code: claimCaptchaCode.value.trim() }
        : undefined
      const result = await measureOrderFlowStage(
        'order_accept',
        'accept_api',
        () => ordersStore.acceptOrder(orderId, acceptPayload),
      )
      if (result.success) {
        acceptSucceeded = true
        showClaimModal.value = false
        clearClaimCaptcha()
        context.successMessage.value = '已接手订单，开始进行吧'
        // 必须再取详情补齐当前用户的 my_claim 等个性化字段，但不能切整页骨架屏。
        const detailRefresh = await measureOrderFlowStage(
          'order_accept',
          'accept_detail_refresh',
          () => ordersStore.fetchOrder(orderId, { silent: true }),
        )
        if (!detailRefresh.success) {
          context.successMessage.value = '已接手订单，但订单信息刷新失败；请稍后重试或手动刷新'
        } else {
          await context.loadClaims()
        }
      } else {
        // 失败（含 409 重复确认）：保留页面顶部错误提示，同时中央强提醒。
        showClaimModal.value = false
        claimCaptchaCode.value = ''
        claimCaptchaId.value = ''
        context.errorMessage.value = result.error || '接单失败，请稍后重试'
        const dailyLimit = parseDailyLimitInfo(result.detail)
        if (dailyLimit) {
          // 每日接单量达限：用权益信息弹窗替代通用失败弹窗；订单状态未变，
          // 刷新拿到的还是同一结果，故不重试不刷新。
          dailyLimitInfo.value = dailyLimit
          showDailyLimitModal.value = true
          return
        }
        showClaimFailModal.value = true
        const waitSeconds = parseAcceptWaitSeconds(result.error)
        if (waitSeconds > 0) {
          // 服务端 400「还需等待 N 秒」：进入本地倒计时禁用态并提示，不自动重试
          //（闸门以服务端为准，重试只会继续吃 400）。
          acceptGateOverrideUntil.value = serverNow() + waitSeconds * 1000
        } else if (isUnavailableAcceptError(result.error)) {
          // 满员/已被抢/已归档：订单状态已变，只刷新一次详情，不重试。
          await ordersStore.fetchOrder(orderId, { silent: true })
        } else {
          // 其他失败：刷新详情与名单，避免页面仍显示陈旧的 0/1 与可点的「接手订单」，
          // 用户再点必然再拿同一个错误。
          await Promise.all([
            ordersStore.fetchOrder(orderId, { silent: true }),
            context.loadClaims(),
          ])
        }
      }
    } catch {
      if (acceptSucceeded) {
        context.successMessage.value = '已接手订单，但订单信息刷新失败；请稍后重试或手动刷新'
        return
      }
      showClaimModal.value = false
      if (claimCaptchaRequired.value) {
        claimCaptchaCode.value = ''
        refreshAcceptCaptcha()
      }
      context.errorMessage.value = '接单失败，请稍后重试'
      showClaimFailModal.value = true
    } finally {
      context.actionLoading.value = false
    }
  }

  return {
    claimPreflightLoading,
    get claimFailShouldReload() { return claimFailShouldReload },
    set claimFailShouldReload(value) { claimFailShouldReload = value },
    showClaimModal,
    showClaimFailModal,
    claimFailNeedsRecharge,
    showDailyLimitModal,
    dailyLimitInfo,
    claimCaptchaId,
    claimCaptchaCode,
    claimCaptchaImage,
    claimCaptchaLoading,
    claimCaptchaError,
    get claimCaptchaSeq() { return claimCaptchaSeq },
    set claimCaptchaSeq(value) { claimCaptchaSeq = value },
    claimCaptchaRequired,
    claimCaptchaReady,
    refreshAcceptCaptcha,
    clearClaimCaptcha,
    handleRefreshCaptchaClick,
    goRechargeFromFail,
    rejectingDesignation,
    rejectDesignation,
    hasDesignatedBooster,
    isDesignatedBooster,
    designatedBoosterName,
    designationLabel,
    acceptBlocked,
    acceptBlockedReason,
    acceptWindowPending,
    canAcceptOrder,
    now,
    get claimCountdownTimer() { return claimCountdownTimer },
    set claimCountdownTimer(value) { claimCountdownTimer = value },
    acceptGateOverrideUntil,
    acceptGateOverrideSeconds,
    acceptWaitMeta,
    acceptWaitSeconds,
    acceptRequiredWait,
    acceptWaitState,
    claimButtonLabel,
    claimConfirmLabel,
    openClaimModal,
    closeClaimFailModal,
    closeClaimModal,
    parseAcceptWaitSeconds,
    isUnavailableAcceptError,
    parseDailyLimitInfo,
    closeDailyLimitModal,
    handleConfirmClaim
  }
}
