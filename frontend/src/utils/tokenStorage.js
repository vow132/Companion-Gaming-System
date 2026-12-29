/**
 * access token 只存本标签页内存，不落 Web Storage（减小 XSS 持久化暴露面；
 * refresh 迁 HttpOnly Cookie 前仍按「N 天内免登录」存放）。
 * refresh token 存放位置取决于「N 天内免登录」：
 *
 * - 勾选：localStorage，关掉浏览器再打开仍然登录（服务端会话 = 后台「登录保持天数」）；
 * - 未勾选：sessionStorage，关掉浏览器即退出（服务端会话最多 24 小时）。
 *
 * sessionStorage 按标签页隔离，直接用会导致「新开一个标签页就要重新登录」。
 * 这里用 BroadcastChannel 让新标签页向已打开的标签页借一份令牌：只要还有
 * 一个标签页开着就能共享登录态；浏览器整个关掉后没有标签页应答，自然退出。
 * localStorage 里只留一个不含令牌的提示位，避免每次冷启动都白等应答。
 */

const ACCESS_KEY = 'access_token'
const REFRESH_KEY = 'refresh_token'
// 「曾经有标签页用 sessionStorage 登录过」：只有这时新标签页才需要去借令牌
const SESSION_HINT_KEY = 'auth_session_tabs'
const CHANNEL_NAME = 'gbp-auth'
const SHARE_TIMEOUT_MS = 300
// 本标签页内存中的令牌对（access 必须与对应 refresh 配对）
let memoryTokens = { access: null, refresh: null, remember: false }

function storage(name) {
  try {
    const store = globalThis[name]
    return store && typeof store.getItem === 'function' ? store : null
  } catch {
    return null
  }
}

function safeGet(store, key) {
  try {
    return store?.getItem(key) || null
  } catch {
    return null
  }
}

function safeSet(store, key, value) {
  try {
    if (value) store?.setItem(key, value)
    else store?.removeItem(key)
  } catch { /* 隐私模式/配额已满：本标签页内存里仍有令牌 */ }
}

/** refresh：localStorage 优先，其次 sessionStorage；access 只返回内存配对值，并清理旧版遗留。 */
export function readStoredTokens() {
  const local = storage('localStorage')
  const session = storage('sessionStorage')
  safeSet(local, ACCESS_KEY, null)
  safeSet(session, ACCESS_KEY, null)
  const refresh = safeGet(local, REFRESH_KEY)
  if (refresh) {
    return {
      access: memoryTokens.refresh === refresh ? memoryTokens.access : null,
      refresh,
      remember: true,
    }
  }
  const sessionRefresh = safeGet(session, REFRESH_KEY)
  return {
    access: sessionRefresh && memoryTokens.refresh === sessionRefresh ? memoryTokens.access : null,
    refresh: sessionRefresh,
    remember: false,
  }
}

export function writeStoredTokens(access, refresh, remember) {
  memoryTokens = { access: access || null, refresh: refresh || null, remember: !!remember }
  const local = storage('localStorage')
  const session = storage('sessionStorage')
  const [target, other] = remember ? [local, session] : [session, local]
  safeSet(local, ACCESS_KEY, null)
  safeSet(session, ACCESS_KEY, null)
  safeSet(target, REFRESH_KEY, refresh)
  safeSet(other, REFRESH_KEY, null)
  safeSet(local, SESSION_HINT_KEY, !remember && refresh ? '1' : null)
}

export function clearStoredTokens() {
  memoryTokens = { access: null, refresh: null, remember: false }
  for (const store of [storage('localStorage'), storage('sessionStorage')]) {
    safeSet(store, ACCESS_KEY, null)
    safeSet(store, REFRESH_KEY, null)
  }
  safeSet(storage('localStorage'), SESSION_HINT_KEY, null)
}

let channel = null

function getChannel() {
  if (channel) return channel
  if (typeof BroadcastChannel !== 'function') return null
  try {
    channel = new BroadcastChannel(CHANNEL_NAME)
  } catch {
    channel = null
  }
  return channel
}

/**
 * 应答其他标签页的借令牌请求（只借出 sessionStorage 里的令牌；免登录模式
 * 本来就在 localStorage，新标签页自己能读到）。应用启动时调用一次。
 */
export function refreshClaims(token) {
  try {
    const encoded = token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/')
    const claims = JSON.parse(atob(encoded))
    if (claims.type === 'refresh' && claims.sub && claims.sid) return claims
  } catch { /* 旧格式或已损坏的 token 交由服务端判定 */ }
  return null
}

export function isNewerRefresh(original, candidate) {
  const a = refreshClaims(original)
  const b = refreshClaims(candidate)
  if (!a || !b || a.sid !== b.sid || a.sub !== b.sub) return false
  const aVer = Number(a.ver || 0)
  const bVer = Number(b.ver || 0)
  if (bVer !== aVer) return bVer > aVer
  return Number(b.gen || 0) > Number(a.gen || 0)
}

export function announceRefresh(access, refresh) {
  if (refreshClaims(refresh)) getChannel()?.postMessage({ type: 'rotation', access, refresh })
}

// sessionStorage 标签页不能直接读取彼此的令牌。持锁者先查找同一会话
// 更新的一代，解决后台标签页错过广播或等锁期间被冻结的问题。
export async function findRefreshedTokens(original, waitMs = SHARE_TIMEOUT_MS, waitForRemembered = false) {
  const stored = readStoredTokens()
  if (stored.access && isNewerRefresh(original, stored.refresh)) return stored
  // access 仅存内存时，记住登录的另一个标签页可能已把新 refresh 写入 localStorage 后关闭。
  let fallbackRefresh = stored.remember && isNewerRefresh(original, stored.refresh) ? stored.refresh : null
  const claims = refreshClaims(original)
  if (!claims) return fallbackRefresh ? { access: null, refresh: fallbackRefresh, remember: true } : null
  if (stored.remember && !waitForRemembered && !fallbackRefresh) return null
  const bus = getChannel()
  if (!bus) return fallbackRefresh ? { access: null, refresh: fallbackRefresh, remember: true } : null
  return new Promise((resolve) => {
    const finish = (tokens) => {
      clearTimeout(timer)
      bus.removeEventListener('message', receive)
      globalThis.removeEventListener?.('storage', onStorage)
      resolve(tokens)
    }
    function receive({ data }) {
      if (data?.type === 'rotation' && data.access && isNewerRefresh(original, data.refresh)) finish(data)
    }
    function onStorage() {
      const next = readStoredTokens()
      if (next.access && isNewerRefresh(original, next.refresh)) finish(next)
      else if (next.remember && isNewerRefresh(original, next.refresh)) fallbackRefresh = next.refresh
    }
    const timer = setTimeout(() => {
      finish(fallbackRefresh ? { access: null, refresh: fallbackRefresh, remember: true } : null)
    }, waitMs)
    globalThis.addEventListener?.('storage', onStorage)
    bus.addEventListener('message', receive)
    bus.postMessage({
      type: 'rotation-request',
      sub: claims.sub,
      sid: claims.sid,
      ver: Number(claims.ver || 0),
      gen: Number(claims.gen || 0),
    })
  })
}

export function startTokenSharing(onRotation = () => {}) {
  const bus = getChannel()
  if (!bus) return () => {}
  const onMessage = (event) => {
    const data = event?.data
    if (!data) return
    const tokens = memoryTokens
    if (data.type === 'rotation') {
      if (data.access && data.refresh) onRotation(data)
      return
    }
    if (data.type === 'rotation-request') {
      const claims = refreshClaims(tokens.refresh)
      if (!tokens.access || !claims || claims.sid !== data.sid) return
      if (data.sub != null && String(claims.sub) !== String(data.sub)) return
      const curVer = Number(claims.ver || 0)
      const reqVer = Number(data.ver || 0)
      const curGen = Number(claims.gen || 0)
      const reqGen = Number(data.gen || 0)
      if (curVer > reqVer || (curVer === reqVer && curGen > reqGen)) {
        bus.postMessage({ type: 'rotation', access: tokens.access, refresh: tokens.refresh })
      }
      return
    }
    if (data.type !== 'request') return
    if (tokens.remember || !tokens.access || !tokens.refresh) return
    bus.postMessage({ type: 'share', access: tokens.access, refresh: tokens.refresh })
  }
  bus.addEventListener('message', onMessage)
  return () => bus.removeEventListener('message', onMessage)
}

/**
 * 本标签页没有令牌、但其他标签页可能以「未勾选免登录」方式登录着：向它们
 * 借一份，写进本标签页的 sessionStorage。返回借到的令牌或 null。
 */
export async function borrowSessionTokens(timeoutMs = SHARE_TIMEOUT_MS) {
  const current = readStoredTokens()
  if (current.access || current.refresh) return null
  const local = storage('localStorage')
  if (!safeGet(local, SESSION_HINT_KEY)) return null
  const bus = getChannel()
  if (!bus) return null
  const tokens = await new Promise((resolve) => {
    const timer = setTimeout(() => {
      bus.removeEventListener('message', onMessage)
      resolve(null)
    }, timeoutMs)
    function onMessage(event) {
      const data = event?.data
      if (data?.type !== 'share' || !data.access || !data.refresh) return
      clearTimeout(timer)
      bus.removeEventListener('message', onMessage)
      resolve({ access: data.access, refresh: data.refresh })
    }
    bus.addEventListener('message', onMessage)
    bus.postMessage({ type: 'request' })
  })
  if (tokens) {
    writeStoredTokens(tokens.access, tokens.refresh, false)
  } else {
    // 没有任何标签页应答 = 浏览器关过了，这次登录已经结束
    safeSet(local, SESSION_HINT_KEY, null)
  }
  return tokens
}

// 测试用：重置模块内的频道单例
export function __resetTokenSharingForTests() {
  memoryTokens = { access: null, refresh: null, remember: false }
  try {
    channel?.close?.()
  } catch { /* ignore */ }
  channel = null
}
