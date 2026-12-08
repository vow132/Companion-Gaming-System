import { onMounted, onUnmounted, watch } from 'vue'
import { serverNow } from '@/utils/display'
import { measureOrderFlowStage } from '@/utils/orderFlowTiming'

/** List fetching, websocket updates, polling backoff and lifecycle cleanup. */
export function useHallSynchronization(context) {
  const { ordersStore, chatStore, siteStore, notificationsStore } = context

  async function fetchOrders() {
    ordersStore.setOrdersContext('hall', {
      page: 1,
      pageSize: 100,
      slim: true,
    })
    ordersStore.setFilters({
      // 大厅与“我的派单”共用 Pinia 筛选状态，切换页面时必须清掉另一页的游戏/老板筛选；
      // status 固定传 ''，否则会继承 OrderList 页残留的状态筛选。
      gameName: '',
      bossContact: '',
      status: '',
    })
    // 底部分页控件已下线：可抢订单集合很小，一次性拉全（pageSize=100，后端上限），
    // 省掉翻页状态与额外请求。
    await ordersStore.refreshOrdersContext('hall', { slim: true, page: 1, pageSize: 100 })
  }

  // 大厅以 WebSocket 新订单/订单状态事件为主，收到事件后立即同步；
  // 轮询只作为断线、事件丢失或移动端 WS 被系统挂起时的兜底。
  // 移动端注意：息屏/切后台时浏览器会冻结定时器并挂断 WebSocket，微信内置
  // 浏览器也可能拦截 WSS——只靠长间隔对账会让手机用户比桌面用户晚几十秒
  // 才看到新订单（老板实测「电脑端没延迟、手机端有延迟」，以及 WS 断时
  // 「有提示音但不出单」）。因此对账间隔压到秒级，WS 不可用更短。
  // 成本侧：slim 响应 + noload 查询后单次列表请求 ~30ms，秒级轮询可承受。
  // 2026-09-27：WS 兜底从 5s 收到 2s。手机端长连接反复被冻结/杀掉后大部分时间
  // 走的就是这条兜底，5s 就是老板实测的「起码五秒」来源；2s 把最坏延迟压到 2s。
  const HALL_RECONCILE_INTERVAL = 10_000

  const HALL_FALLBACK_INTERVAL = 2_000

  // 兜底轮询退避：WS 断线时 2 秒一次的全量列表在服务器拥塞期会自激
  // （2026-10-14 生产事故：单 worker CPU 打满 → WS 掉线 → 全员 2s 轮询 →
  // 更拥塞，三分钟内全站 970 个 504）。单次兜底刷新过慢或失败就临时降频，
  // 服务器健康（成功且够快）立刻回到 2s，不牺牲正常时的秒级延迟。
  const HALL_FALLBACK_SLOW_MS = 2_500

  const HALL_FALLBACK_MAX_INTERVAL = 10_000

  let hallFallbackInterval = HALL_FALLBACK_INTERVAL

  let hallRefreshTimer = null

  let hallUnmounted = false

  // 启动静默窗口：startHallLifecycle 已经拉了一次全量列表 + 摘要；WS 连接、
  // 通知 watcher 往往在同一瞬间再触发 silentRefresh，两条请求会落在后端
  // 1.5s 限流窗口里自己撞 429。窗口内的刷新合并成一次延迟补拉，既避开限流，
  // 又不漏掉启动后 2 秒内到达的新单事件。
  const HALL_STARTUP_GRACE_MS = 2_000

  // 抢单倒计时：独立 1 秒计时器，仅驱动 now 变化
  let countdownTimer = null

  // 切回页面时 focus 与 visibilitychange 几乎同时触发；两次都立刻发请求会让
  // 在飞保护把第二次排进队列再补拉一轮，白跑一次全量列表。用短 debounce 合并为
  // 一次网络刷新；时钟校准与轮询重启仍即时执行（纯本地操作，无请求成本）。
  const HALL_RESUME_REFRESH_DEBOUNCE = 150

  let hallResumeRefreshTimer = null

  // 合并刷新期间到达的通知，当前请求结束后补拉一次，避免「有声音但没新单」
  //（通知恰好撞上轮询在飞时，旧版直接丢弃刷新信号）。
  let hallRefreshQueued = false

  // 启动静默窗口结束时刻；窗口内到达的刷新信号合并成一个延迟补拉，避免
  // 与 startHallLifecycle 的首屏列表请求在限流窗口内相撞。
  let hallStartupUntil = 0

  let hallStartupRefreshTimer = null

  // 在飞保护：弱网下一轮没跑完就不开新一轮，避免请求堆积占满浏览器连接
  let hallRefreshing = false

  function hallPollInterval() {
    return chatStore.socketStatus === 'connected'
      ? HALL_RECONCILE_INTERVAL
      : hallFallbackInterval
  }

  // 兜底节奏自适应：健康回到 2s，拥塞/失败翻倍退避（上限 10s）。
  // 只在 WS 断开时生效；WS 健康时重置参数，下一次断线仍从 2s 起步。
  function adjustHallFallbackInterval(succeeded, elapsedMs) {
    if (hallUnmounted) return
    if (chatStore.socketStatus === 'connected') {
      if (hallFallbackInterval !== HALL_FALLBACK_INTERVAL) {
        hallFallbackInterval = HALL_FALLBACK_INTERVAL
        restartHallTimer()
      }
      return
    }
    const healthy = succeeded && elapsedMs < HALL_FALLBACK_SLOW_MS
    const next = healthy
      ? HALL_FALLBACK_INTERVAL
      : Math.min(hallFallbackInterval * 2, HALL_FALLBACK_MAX_INTERVAL)
    if (next !== hallFallbackInterval) {
      hallFallbackInterval = next
      restartHallTimer()
    }
  }

  function restartHallTimer() {
    if (hallUnmounted || !context.isAuthenticated.value) return
    if (hallRefreshTimer) {
      window.clearInterval(hallRefreshTimer)
      hallRefreshTimer = null
    }
    hallRefreshTimer = window.setInterval(silentRefresh, hallPollInterval())
  }

  // 「今日已接单」兜底刷新：与订单同源节流（≥15s），失败静默。
  // 被摘要跳过的轮次也保留它（节流窗口 15s 远长于轮询间隔，不会因此多发请求）。
  function refreshHallRecentClaimsIfDue() {
    if (context.hallRecentClaimsVisible.value && context.recentClaimsThrottleReady()) {
      context.fetchRecentClaims(context.recentClaimsExpanded.value ? context.RECENT_CLAIMS_MAX : context.RECENT_CLAIMS_COLLAPSED_LIMIT).catch(() => {})
    }
  }

  // 页面重新可见（手机解锁/切回应用）：先校准倒计时基准并重启轮询，
  // 再把 focus/visibilitychange 触发的网络刷新用短 debounce 合并成一次，
  // 不让用户对着刚解冻的陈旧页面干等，也不为同一次恢复跑两遍全量列表。
  function handleHallVisibility() {
    if (hallUnmounted || document.visibilityState !== 'visible') return
    context.now.value = serverNow()
    restartHallTimer()
    if (hallResumeRefreshTimer) window.clearTimeout(hallResumeRefreshTimer)
    hallResumeRefreshTimer = window.setTimeout(() => {
      hallResumeRefreshTimer = null
      silentRefresh().catch(() => {})
    }, HALL_RESUME_REFRESH_DEBOUNCE)
  }

  async function silentRefresh() {
    if (hallUnmounted || !context.isAuthenticated.value || document.visibilityState !== 'visible') return
    // 启动窗口内不立即发请求：首屏已经在拉列表/摘要，WS 连接等 watcher 的
    // 立即刷新先合并成一次 2s 后的补拉，避免同一条限流窗口内自撞 429。
    if (Date.now() < hallStartupUntil) {
      if (hallStartupRefreshTimer === null) {
        hallStartupRefreshTimer = window.setTimeout(() => {
          hallStartupRefreshTimer = null
          silentRefresh().catch(() => {})
        }, hallStartupUntil - Date.now() + 50)
      }
      return
    }
    if (hallRefreshing) {
      hallRefreshQueued = true
      return
    }
    // 429 专用退避：到期前既不探摘要，也不发全量列表（避免在限流窗口里反复
    // 撞墙）。但页面不能永久停在旧数据上：距上次成功全量超过 60 秒时，即使
    // 仍在退避期也放行一次强制全量对账；全量若再被 429，同样按 Retry-After
    // 续期退避，不会立即重试。
    const nowMs = Date.now()
    const digestBackoffActive = nowMs < context.hallDigestRetryAt
    const forcedFullReconcile = digestBackoffActive
      && nowMs - context.lastHallFullRefreshAt >= context.HALL_DIGEST_MAX_STALE_MS
    if (digestBackoffActive && !forcedFullReconcile) return
    hallRefreshing = true
    let succeeded = false
    // 只给全量刷新计时：null = 本轮被摘要跳过、没有全量，finally 里就不喂退避判定。
    // 摘要探测的耗时/成败一律不计入退避——退避语义仍只看全量列表。
    let fullRefreshElapsedMs = null
    // 全量列表被 429 时走单独的 Retry-After 退避，不能算进「慢请求」判定。
    let fullRateLimited = false
    // 只有真正成功的全量才算「成功全量」，用于 60 秒最大陈旧窗口判定。
    let fullRefreshConfirmed = false
    try {
      // 摘要优先：WS 正常时的 10s 对账与断线 2s 兜底都先探摘要——摘要可用、
      // 基线已知、还在强制窗口内，才值得先探测；任一不满足（首次、基线未知、
      // 超过 30s、老后端）都直接走原来的全量。
      // 429 退避超时后的强制对账跳过摘要探测，直接全量。
      if (
        !forcedFullReconcile
        && !context.hallDigestUnavailable
        && context.hallDigestBaseline !== null
        && context.hallFullRefreshWithinWindow()
      ) {
        // 2 秒兜底默认 include_stats=false；统计到期的那一轮才带 true（由 probe 判定）。
        const digestKey = await context.probeHallDigestKey()
        if (digestKey === context.hallDigestBaseline) {
          // 摘要没变：跳过全量，本轮的兜底心跳只花在一次摘要请求上；
          // 「今日已接单」保留原节流刷新，在飞/排队逻辑也保持不变。
          refreshHallRecentClaimsIfDue()
          return
        }
        // 摘要 429：只进限流退避，本轮绝不能退回全量（限流 ≠ 摘要不可用）。
        if (Date.now() < context.hallDigestRetryAt) return
      }

      const fullRefreshStartedAt = performance.now()
      try {
        const fullResult = await measureOrderFlowStage(
          'hall_refresh',
          'hall_list_refresh',
          () => ordersStore.refreshOrdersContext('hall', { silent: true, slim: true, page: 1, pageSize: 100 }),
        )
        fullRateLimited = fullResult?.status === 429
        fullRefreshConfirmed = fullResult?.success !== false
        // 保持原有退避语义：非 429 的完成轮次照旧交给耗时判定（429 单独退避）。
        if (!fullRateLimited) succeeded = true
        if (fullRateLimited) {
          // 全量 429：按 Retry-After 续期，退避期内不再探测/全量；恢复后再重置。
          context.hallDigestRetryAt = Math.max(
            context.hallDigestRetryAt,
            Date.now() + context.hallDigestRetryDelayMs(fullResult.retryAfter),
          )
        }
      } finally {
        // 先定格全量耗时：基线同步可能带一次摘要兜底请求，不能算进全量节奏
        fullRefreshElapsedMs = performance.now() - fullRefreshStartedAt
      }
      if (!fullRateLimited) {
        refreshHallRecentClaimsIfDue()
        // 只有真正成功的全量才推进 60 秒最大陈旧窗口基准。
        if (fullRefreshConfirmed) await context.recordHallFullRefreshSuccess()
      }
    } catch {
      // 静默失败等下一轮
    } finally {
      hallRefreshing = false
      if (!hallUnmounted && fullRefreshElapsedMs !== null) {
        // 429 是限流不是慢请求：单独按 Retry-After 退避，不喂全量节奏判定。
        if (!fullRateLimited) {
          adjustHallFallbackInterval(succeeded, fullRefreshElapsedMs)
        }
      }
      if (hallRefreshQueued && !hallUnmounted) {
        hallRefreshQueued = false
        window.setTimeout(() => silentRefresh().catch(() => {}), 0)
      }
    }
  }

  // 管理员切换大厅排序（WS hall_sort_changed）：整批顺序已失效，但摘要聚合
  // 数字可能完全没变，必须先作废旧基线再做一次全量对账；同时强制重拉站点设置，
  // 让后台设置卡片和其它依赖设置的界面立即反映新值。
  function refreshHallAfterSortChange() {
    context.hallDigestBaseline = null
    silentRefresh().catch(() => {})
    siteStore.fetchSettings(true)
  }

  // 登录后的大厅启动：拉订单、拉站点开关与今日已接单、拉聊天摘要、开自动刷新。
  // 身份可能在挂载后才由后台 /auth/me 补全（守卫已不阻塞），挂载和补全两条路径都走这里。
  async function startHallLifecycle() {
    if (hallUnmounted) return
    // 摘要基线/强制窗口/探测可用性/429 退避按本次挂载重建：旧挂载的状态与
    // 当前列表无关，不能把上一次的限流退避带进新首屏。
    context.hallDigestBaseline = null
    context.lastHallFullRefreshAt = 0
    context.hallDigestUnavailable = false
    context.hallDigestRetryAt = 0
    context.lastHallStatsRefreshAt = 0
    // 首屏这两条请求（列表 + 摘要）先发；2 秒内 watcher 的刷新请求合并到窗口后。
    hallStartupUntil = Date.now() + HALL_STARTUP_GRACE_MS
    hallRefreshQueued = false
    if (hallStartupRefreshTimer !== null) {
      window.clearTimeout(hallStartupRefreshTimer)
      hallStartupRefreshTimer = null
    }
    fetchOrders()
    // 顶部统计条全量数字：随摘要接口一起回来。首屏必须 include_stats=true；
    // 后续 2 秒兜底只在对账字段够用时 include_stats=false，按 30 秒补统计。
    context.requestHallDigest({ includeStats: true }).catch(() => {})
    // 站点设置决定「今日已接单」区块是否渲染；App 启动时已预取，这里基本直接命中缓存
    await siteStore.fetchSettings()
    if (context.hallRecentClaimsVisible.value) {
      context.lastRecentClaimsRefreshAt = Date.now()
      context.fetchRecentClaims().catch(() => {})
    }
    // 两个聊天请求互不依赖，并行发出，别串行拖慢大厅。
    // 会话列表只为订单卡片/大厅徽章服务，20 条即可（100 条服务端 ~310ms、
    // 20 条 ~76ms，跨境链路上白拿一截首屏时间）。
    await Promise.allSettled([
      chatStore.fetchConversations({ pageSize: 20 }),
      chatStore.fetchUnreadSummary(),
    ])
    // 页面可能在上面的弱网请求完成前已被卸载；卸载后绝不能复活大厅轮询，
    // 否则它会在“我的派单”继续拉全量订单并覆盖搜索结果。
    restartHallTimer()
  }

  function installHallSynchronizationEffects() {
    watch(context.isAuthenticated, (loggedIn) => {
      if (loggedIn) {
        startHallLifecycle()
      }
    })
    
    // 新订单通知到达时立即更新可见大厅；若已有刷新在飞，排队补一次。
    watch(() => notificationsStore.newOrderNotificationVersion, () => {
      silentRefresh().catch(() => {})
    })
    
    // 接单、取消、派单、抢单控制等状态变化会广播给所有在线大厅，
    // 避免其他打手继续看到已经失效的订单卡片。
    // 已在大厅当前 orders 缓存里的订单：applyOrderStateChange 已同步
    // status/claim_status/claimed_count 三个决定大厅可见性的字段，卡片与统计
    // 立即重算，不再发全量列表请求（高并发抢单时能省掉大量重复拉取）。
    // 未知订单（别人刚发布、尚未加载进本页缓存）无法本地判断可见性，
    // 保留 silentRefresh 兜底，避免漏掉新出现的可抢订单。
    watch(() => chatStore.lastOrderStateChange, (change) => {
      if (!change) return
      // 大厅排序模式被管理员改动（WS hall_sort_changed）：本地缓存里的整批顺序
      // 已经失效，摘要聚合数字却可能毫无变化，必须作废旧基线并强制一次全量列表；
      // 同时强制刷新站点设置，保证后台设置卡片（以及其它可见开关）拿到最新值。
      if (change.hall_sort_changed) {
        refreshHallAfterSortChange()
        return
      }
      const knownInHall = context.orders.value.some((order) => Number(order.id) === Number(change.order_id))
      ordersStore.applyOrderStateChange(change)
      if (knownInHall) return
      silentRefresh().catch(() => {})
    })
    
    // 重连成功后补一次同步，覆盖断线期间错过的状态事件。
    // 同时按 WS 状态切换轮询节奏：断了走秒级短兜底（拥塞时自动退避），恢复后回到对账间隔。
    watch(() => chatStore.socketStatus, (status, previousStatus) => {
      if (status === 'connected' && previousStatus !== 'connected') {
        hallFallbackInterval = HALL_FALLBACK_INTERVAL
        silentRefresh().catch(() => {})
      }
      restartHallTimer()
    })
    
    onMounted(() => {
      context.loadMyCommission()
      hallUnmounted = false
      if (!countdownTimer) {
        countdownTimer = window.setInterval(() => {
          context.now.value = serverNow()
        }, 1000)
      }
      document.addEventListener('visibilitychange', handleHallVisibility)
      window.addEventListener('focus', handleHallVisibility)
      if (context.isAuthenticated.value) {
        startHallLifecycle()
      }
    })
    
    onUnmounted(() => {
      hallUnmounted = true
      // 基线一并作废：卸载后不许任何残留状态影响下一次挂载的兜底判断
      context.hallDigestBaseline = null
      context.lastHallFullRefreshAt = 0
      context.hallDigestUnavailable = false
      context.hallDigestRetryAt = 0
      context.lastHallStatsRefreshAt = 0
      if (countdownTimer) {
        window.clearInterval(countdownTimer)
        countdownTimer = null
      }
      if (hallResumeRefreshTimer) {
        window.clearTimeout(hallResumeRefreshTimer)
        hallResumeRefreshTimer = null
      }
      if (hallStartupRefreshTimer) {
        window.clearTimeout(hallStartupRefreshTimer)
        hallStartupRefreshTimer = null
      }
      hallStartupUntil = 0
      document.removeEventListener('visibilitychange', handleHallVisibility)
      window.removeEventListener('focus', handleHallVisibility)
      if (hallRefreshTimer) {
        window.clearInterval(hallRefreshTimer)
        hallRefreshTimer = null
      }
    })
  }

  return {
    fetchOrders,
    HALL_RECONCILE_INTERVAL,
    HALL_FALLBACK_INTERVAL,
    HALL_FALLBACK_SLOW_MS,
    HALL_FALLBACK_MAX_INTERVAL,
    get hallFallbackInterval() { return hallFallbackInterval },
    set hallFallbackInterval(value) { hallFallbackInterval = value },
    get hallRefreshTimer() { return hallRefreshTimer },
    set hallRefreshTimer(value) { hallRefreshTimer = value },
    get hallUnmounted() { return hallUnmounted },
    set hallUnmounted(value) { hallUnmounted = value },
    HALL_STARTUP_GRACE_MS,
    get countdownTimer() { return countdownTimer },
    set countdownTimer(value) { countdownTimer = value },
    HALL_RESUME_REFRESH_DEBOUNCE,
    get hallResumeRefreshTimer() { return hallResumeRefreshTimer },
    set hallResumeRefreshTimer(value) { hallResumeRefreshTimer = value },
    get hallRefreshQueued() { return hallRefreshQueued },
    set hallRefreshQueued(value) { hallRefreshQueued = value },
    get hallStartupUntil() { return hallStartupUntil },
    set hallStartupUntil(value) { hallStartupUntil = value },
    get hallStartupRefreshTimer() { return hallStartupRefreshTimer },
    set hallStartupRefreshTimer(value) { hallStartupRefreshTimer = value },
    get hallRefreshing() { return hallRefreshing },
    set hallRefreshing(value) { hallRefreshing = value },
    hallPollInterval,
    adjustHallFallbackInterval,
    restartHallTimer,
    refreshHallRecentClaimsIfDue,
    handleHallVisibility,
    silentRefresh,
    refreshHallAfterSortChange,
    startHallLifecycle,
    installHallSynchronizationEffects
  }
}
