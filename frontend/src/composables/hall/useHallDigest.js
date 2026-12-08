

/** Digest baseline, stats cadence, forced reconciliation and Retry-After limits. */
export function useHallDigest(context) {
  const { ordersStore } = context

  // 「摘要优先」轮询（2026-10-14 事故的正面修复）：WS 正常时的 10s 对账与断线
  // 2s 兜底都先拉极轻量的 hall-digest（count / max_updated_at / earliest_deadline），
  // 摘要与基线一致就跳过全量列表，把列表请求量降一个数量级。断线期（事故压力
  // 全部来自 2s 一次的全量列表）收益最大；WS 正常时也省掉一次必然无变化的对账。
  const HALL_FORCED_FULL_INTERVAL = 30_000

  // 大厅 P1b：顶部统计（四个数字）单独按 30 秒刷新。2 秒兜底轮询默认
  // include_stats=false（后端跳过较重的统计聚合），只有到期的那一轮才带
  // include_stats=true；即使 WS 长时间断开，统计也不会一直停在首屏数字。
  const HALL_STATS_REFRESH_INTERVAL = 30_000

  // 429 专用退避：摘要/全量被限流时按 Retry-After 暂停大厅请求（不把限流
  // 当成「摘要不可用」升级成每轮全量），但页面不能因此永久停在旧数据上：
  // 距上次成功全量超过 60 秒时允许一次强制全量对账。
  const HALL_DIGEST_MAX_STALE_MS = 60_000

  // 后端 429 一定会带 Retry-After；缺失/非法时用保守默认值兜底，避免立即重试。
  const HALL_DIGEST_DEFAULT_RETRY_MS = 5_000

  // 摘要一致时最多只跳过这么久：摘要是聚合信号，可能有盲区（列表与摘要的批次差、
  // 后端摘要聚合缓存延迟），30 秒强制一次全量兜住盲区，保证最坏延迟有上界。
  // null = 基线未知（刚断线/刚挂载），此时必须全量，没有摘要可对比。
  let hallDigestBaseline = null

  // 上次全量刷新成功的时刻；0 = 本页生命周期内还没成功刷过（强制先全量一次）。
  let lastHallFullRefreshAt = 0

  // hall-digest 路由不存在（404，老后端）时，本页生命周期直接退回旧版全量兜底，
  // 不为一个不存在的接口每轮多打一个注定失败的探测请求。
  let hallDigestUnavailable = false

  // 摘要 429 的退避到期时刻（0 = 不在退避）。与 hallDigestUnavailable 严格分开：
  // 限流只是暂时不能探测，到期会自动恢复，绝不能升级成「摘要不可用 → 每轮全量」。
  let hallDigestRetryAt = 0

  // 上次带 stats 的摘要刷新（发起）时刻；2 秒兜底连续跑时也每 30 秒补一次
  // include_stats=true，避免顶部统计一直停在首屏数字。
  let lastHallStatsRefreshAt = 0

  // 摘要 → 基线键。缺字段用空串占位，保证同一份摘要永远得到同一个键。
  // 排序模式必须计入：管理员切换 NEWEST/OLDEST 后订单顺序整批变化，但摘要
  // 三个聚合数字可能完全一致；不带模式的键会让「摘要没变」误判跳过全量对账。
  function hallDigestKey(digest) {
    if (!digest) return null
    return `${digest.count ?? ''}|${digest.max_updated_at ?? ''}|${digest.earliest_deadline ?? ''}|${ordersStore.hallSortMode}`
  }

  // 429 的 Retry-After → 退避毫秒数；缺失/非法时用保守默认值，绝不立即重试。
  function hallDigestRetryDelayMs(retryAfter) {
    const seconds = Number(retryAfter)
    const safeSeconds = Number.isFinite(seconds) && seconds > 0
      ? seconds
      : HALL_DIGEST_DEFAULT_RETRY_MS / 1000
    return safeSeconds * 1000
  }

  // 统计刷新是否到期：2 秒兜底轮询平时不带统计，只有到期的那一轮才 include_stats=true。
  function hallStatsRefreshDue() {
    return Date.now() - lastHallStatsRefreshAt >= HALL_STATS_REFRESH_INTERVAL
  }

  // 所有摘要请求统一在这里记账：
  // - 成功（且未被后续探测作废）说明限流已恢复，立即解除退避；
  // - 429 记下 Retry-After 到期时刻，到期前不再探测（调用方负责早退）；
  // - 带统计的请求按发起时刻记时，失败也不会在 2 秒下一轮重复触发重聚合。
  async function requestHallDigest(options = {}) {
    const includeStats = options.includeStats === true
    if (includeStats) lastHallStatsRefreshAt = Date.now()
    const result = await ordersStore.fetchHallDigest({ includeStats })
    if (result.success && !result.stale) {
      hallDigestRetryAt = 0
      if (includeStats) lastHallStatsRefreshAt = Date.now()
    } else if (!result.stale && result.status === 429) {
      hallDigestRetryAt = Date.now() + hallDigestRetryDelayMs(result.retryAfter)
    }
    return result
  }

  // 摘要探测：失败/不可用一律返回 null，调用方必须退回全量——兜底路径宁可多拉
  // 一次全量，也不能因为摘要故障漏掉新单。429 例外：它只设置退避，由调用方
  // 判断「本轮不退回全量」，避免限流被误判成摘要不可用。
  // includeStats 缺省按统计是否到期决定：2 秒兜底平时 false，到期那轮 true。
  async function probeHallDigestKey(options = {}) {
    const includeStats = options.includeStats ?? hallStatsRefreshDue()
    const result = await requestHallDigest({ includeStats })
    if (!result.success) {
      if (result.status === 404) hallDigestUnavailable = true
      return null
    }
    if (result.stale) return null
    return hallDigestKey(result.data)
  }

  // 距上次全量成功是否还在强制全量窗口内：超出窗口无条件全量（防摘要盲区）。
  function hallFullRefreshWithinWindow() {
    return Date.now() - lastHallFullRefreshAt < HALL_FORCED_FULL_INTERVAL
  }

  // 全量刷新成功后：记录时刻（强制窗口基准），并重建摘要基线。
  // 基线首选列表响应随带的 hall_* 字段（零额外请求，见 orders store），列表没带
  // 才兜底探一次摘要，否则下一轮基线仍是 null、会被迫每轮全量（退回旧行为）。
  // 无论 WS 是否正常都建基线：WS 正常时的 10s 对账也要先探摘要，基线必须持续维护。
  async function recordHallFullRefreshSuccess() {
    lastHallFullRefreshAt = Date.now()
    // 全量成功说明服务端限流已经恢复：立即解除 429 退避，恢复正常的摘要优先路径。
    hallDigestRetryAt = 0
    const fromList = hallDigestKey(ordersStore.hallDigest)
    if (fromList !== null) {
      hallDigestBaseline = fromList
      // 列表响应不带顶部统计数字：统计到期时补一次 include_stats=true 的摘要，
      // 保证即使轮询连续走「全量对账」轮次，顶部统计也按 30 秒刷新。
      // 摘要接口 404（老后端）不再打注定失败的探测。
      if (!hallDigestUnavailable && hallStatsRefreshDue()) {
        await probeHallDigestKey()
      }
      return
    }
    hallDigestBaseline = await probeHallDigestKey()
  }

  return {
    HALL_FORCED_FULL_INTERVAL,
    HALL_STATS_REFRESH_INTERVAL,
    HALL_DIGEST_MAX_STALE_MS,
    HALL_DIGEST_DEFAULT_RETRY_MS,
    get hallDigestBaseline() { return hallDigestBaseline },
    set hallDigestBaseline(value) { hallDigestBaseline = value },
    get lastHallFullRefreshAt() { return lastHallFullRefreshAt },
    set lastHallFullRefreshAt(value) { lastHallFullRefreshAt = value },
    get hallDigestUnavailable() { return hallDigestUnavailable },
    set hallDigestUnavailable(value) { hallDigestUnavailable = value },
    get hallDigestRetryAt() { return hallDigestRetryAt },
    set hallDigestRetryAt(value) { hallDigestRetryAt = value },
    get lastHallStatsRefreshAt() { return lastHallStatsRefreshAt },
    set lastHallStatsRefreshAt(value) { lastHallStatsRefreshAt = value },
    hallDigestKey,
    hallDigestRetryDelayMs,
    hallStatsRefreshDue,
    requestHallDigest,
    probeHallDigestKey,
    hallFullRefreshWithinWindow,
    recordHallFullRefreshSuccess
  }
}
