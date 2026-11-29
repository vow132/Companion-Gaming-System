/**
 * 登录令牌的存放位置取决于「N 天内免登录」：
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

/** 读当前令牌：localStorage（免登录）优先，其次本标签页的 sessionStorage。 */
export function readStoredTokens() {
  const local = storage('localStorage')
  const access = safeGet(local, ACCESS_KEY)
  const refresh = safeGet(local, REFRESH_KEY)
  if (access || refresh) return { access, refresh, remember: true }
  const session = storage('sessionStorage')
  return {
    access: safeGet(session, ACCESS_KEY),
    refresh: safeGet(session, REFRESH_KEY),
    remember: false,
  }
}

export function writeStoredTokens(access, refresh, remember) {
  const local = storage('localStorage')
  const session = storage('sessionStorage')
  const [target, other] = remember ? [local, session] : [session, local]
  safeSet(target, ACCESS_KEY, access)
  safeSet(target, REFRESH_KEY, refresh)
  safeSet(other, ACCESS_KEY, null)
  safeSet(other, REFRESH_KEY, null)
  if (!remember) safeSet(local, SESSION_HINT_KEY, '1')
}

export function clearStoredTokens() {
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
export function startTokenSharing() {
  const bus = getChannel()
  if (!bus) return () => {}
  const onMessage = (event) => {
    if (event?.data?.type !== 'request') return
    const tokens = readStoredTokens()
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
  try {
    channel?.close?.()
  } catch { /* ignore */ }
  channel = null
}
