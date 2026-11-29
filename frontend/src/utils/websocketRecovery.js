export const WS_HEARTBEAT_INTERVAL_MS = 20_000
export const WS_STALE_TIMEOUT_MS = 45_000
export const WS_WATCHDOG_INTERVAL_MS = 5_000
export const WS_CONNECTING_TIMEOUT_MS = 15_000
export const WS_IMMEDIATE_RECONNECT_DELAY_MS = 250
export const WS_MAX_RECONNECT_DELAY_MS = 30_000

// 服务端因会话失效主动关闭连接时使用的自定义关闭码（4000-4999 为应用层
// 保留区间）。收到它表示"这个账号的登录状态已被作废"（改密码/被重置密码
// 后其他设备会遇到），客户端不应重连，直接按登录失效处理。
export const WS_CLOSE_SESSION_INVALIDATED = 4001

// 账号同时在线设备数超过后台上限时，服务端把最早登录的设备踢下线并用
// 这个关闭码通知它（reason = "device limit"）。与 4001 不同：这是明确的
// "本设备被新登录挤掉"，无需再验证会话，直接登出并提示。
export const WS_CLOSE_DEVICE_LIMIT = 4002

// 同一账号打开的连接（标签页）超过服务端上限时，最早的连接被关闭并收到
// 4003。这个标签页不能立刻重连——否则会再挤掉另一个标签页，形成无休止的
// 互踢。它停止自动重连，等用户切回该标签页（visibility/focus/online）时
// 再由 recoverWebSocketIfStale 恢复：最近使用的标签页始终保持在线。
export const WS_CLOSE_TOO_MANY_CONNECTIONS = 4003

export function shouldAutoReconnectAfterClose(code) {
  return code !== WS_CLOSE_TOO_MANY_CONNECTIONS
}

export function getWebSocketHealthAction({
  readyState,
  openState,
  connectingState,
  closingState,
  authenticated,
  socketStartedAt,
  lastPongAt,
  now,
}) {
  if (readyState === closingState) return 'replace'

  if (readyState === connectingState) {
    return now - socketStartedAt > WS_CONNECTING_TIMEOUT_MS ? 'replace' : 'connecting'
  }

  if (readyState === openState) {
    if (!authenticated) {
      return now - socketStartedAt > WS_CONNECTING_TIMEOUT_MS ? 'replace' : 'authenticating'
    }
    if (!lastPongAt || now - lastPongAt > WS_STALE_TIMEOUT_MS) return 'replace'
    return 'healthy'
  }

  return 'connect'
}

// random 传入 Math.random 时启用「等比抖动」：延迟落在 [base/2, base) 区间。
// 后端重启/发版时所有在线客户端同一时刻断线，不加抖动会在 1s、2s、4s…
// 这些整点上同时重连、同时做 WS 认证查库，形成惊群把刚起来的进程再压垮。
export function getWebSocketReconnectDelay(attempt, { immediate = false, random = null } = {}) {
  if (immediate) return WS_IMMEDIATE_RECONNECT_DELAY_MS
  const base = Math.min(1000 * (2 ** Math.max(0, attempt)), WS_MAX_RECONNECT_DELAY_MS)
  if (typeof random !== 'function') return base
  return Math.round(base / 2 + random() * (base / 2))
}
