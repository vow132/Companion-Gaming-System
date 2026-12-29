import { afterEach, beforeEach, describe, expect, it } from 'vitest'

import {
  __resetTokenSharingForTests,
  borrowSessionTokens,
  clearStoredTokens,
  findRefreshedTokens,
  isNewerRefresh,
  readStoredTokens,
  startTokenSharing,
  writeStoredTokens,
} from '@/utils/tokenStorage'

function memoryStorage() {
  const map = new Map()
  return {
    map,
    getItem: (key) => (map.has(key) ? map.get(key) : null),
    setItem: (key, value) => map.set(key, String(value)),
    removeItem: (key) => map.delete(key),
    clear: () => map.clear(),
  }
}

let local
let session
const otherTabs = []

beforeEach(() => {
  local = memoryStorage()
  session = memoryStorage()
  globalThis.localStorage = local
  globalThis.sessionStorage = session
  __resetTokenSharingForTests()
})

afterEach(() => {
  while (otherTabs.length) otherTabs.pop().close()
  __resetTokenSharingForTests()
})

describe('令牌存放位置跟随「N 天内免登录」', () => {
  it('勾选时写 localStorage，未勾选时写本标签页 sessionStorage', () => {
    writeStoredTokens('a1', 'r1', true)
    // access 只存内存，不落任何 Web Storage
    expect(local.getItem('access_token')).toBeNull()
    expect(local.getItem('refresh_token')).toBe('r1')
    expect(session.getItem('access_token')).toBeNull()
    expect(readStoredTokens()).toEqual({ access: 'a1', refresh: 'r1', remember: true })

    writeStoredTokens('a2', 'r2', false)
    expect(local.getItem('access_token')).toBeNull()
    expect(local.getItem('refresh_token')).toBeNull()
    expect(session.getItem('access_token')).toBeNull()
    expect(session.getItem('refresh_token')).toBe('r2')
    expect(readStoredTokens()).toEqual({ access: 'a2', refresh: 'r2', remember: false })
  })

  it('退出时两处都清空', () => {
    writeStoredTokens('a', 'r', false)
    local.setItem('access_token', 'stale')
    clearStoredTokens()
    expect(readStoredTokens()).toEqual({ access: null, refresh: null, remember: false })
    expect(local.getItem('auth_session_tabs')).toBeNull()
  })

  it('存储不可用时不抛错', () => {
    globalThis.sessionStorage = undefined
    expect(() => writeStoredTokens('a', 'r', false)).not.toThrow()
    // sessionStorage 不可用时 refresh 无处可存，access 内存配对失效
    expect(readStoredTokens().access).toBeNull()
  })
})

describe('新标签页向已登录的标签页借令牌', () => {
  it('从未以「不免登录」方式登录过：不等待、直接返回', async () => {
    const started = Date.now()
    expect(await borrowSessionTokens(1000)).toBeNull()
    expect(Date.now() - started).toBeLessThan(50)
  })

  it('其他标签页应答时写入本标签页 sessionStorage', async () => {
    local.setItem('auth_session_tabs', '1')
    const tab = new BroadcastChannel('gbp-auth')
    otherTabs.push(tab)
    tab.onmessage = (event) => {
      if (event.data?.type === 'request') tab.postMessage({ type: 'share', access: 'shared-a', refresh: 'shared-r' })
    }
    const tokens = await borrowSessionTokens(1000)
    expect(tokens).toEqual({ access: 'shared-a', refresh: 'shared-r' })
    expect(session.getItem('access_token')).toBeNull()
    expect(session.getItem('refresh_token')).toBe('shared-r')
    expect(readStoredTokens().remember).toBe(false)
  })

  it('没有标签页应答（浏览器关过）：清掉提示位，下次不再等待', async () => {
    local.setItem('auth_session_tabs', '1')
    expect(await borrowSessionTokens(30)).toBeNull()
    expect(local.getItem('auth_session_tabs')).toBeNull()
  })

  it('只借出 sessionStorage 里的令牌，免登录模式不应答', async () => {
    const tab = new BroadcastChannel('gbp-auth')
    otherTabs.push(tab)
    const replies = []
    tab.onmessage = (event) => replies.push(event.data)
    const stop = startTokenSharing()

    writeStoredTokens('remembered', 'r', true)
    tab.postMessage({ type: 'request' })
    await new Promise((resolve) => setTimeout(resolve, 30))
    expect(replies).toEqual([])

    writeStoredTokens('tab-a', 'tab-r', false)
    tab.postMessage({ type: 'request' })
    await new Promise((resolve) => setTimeout(resolve, 30))
    expect(replies).toEqual([{ type: 'share', access: 'tab-a', refresh: 'tab-r' }])
    stop()
  })
})

function refreshToken(sid, gen, sub = '5', ver = 0) {
  return `jwt.${btoa(JSON.stringify({ type: 'refresh', sub, sid, gen, ver }))}.test`
}

describe('跨标签页同步轮换令牌', () => {
  it('只接受同账号、同设备会话的更新一代', async () => {
    const original = refreshToken('session-a', 0)
    expect(isNewerRefresh(original, refreshToken('session-a', 0))).toBe(false)
    expect(isNewerRefresh(original, refreshToken('session-a', 1, '6'))).toBe(false)
    expect(isNewerRefresh(original, refreshToken('session-b', 1))).toBe(false)
    writeStoredTokens('new-access', refreshToken('session-a', 1), true)
    const result = await findRefreshedTokens(original)
    expect(result.access).toBe('new-access')
  })

  it('改密码递增 ver（gen 不变）时也按 (ver, gen) 字典序识别并同步新令牌', async () => {
    const original = refreshToken('session-a', 2, '5', 0)
    const nextVersion = refreshToken('session-a', 2, '5', 1)
    expect(isNewerRefresh(original, nextVersion)).toBe(true)
    expect(isNewerRefresh(nextVersion, refreshToken('session-a', 9, '5', 0))).toBe(false)

    writeStoredTokens('ver1-access', nextVersion, false)
    const stop = startTokenSharing()
    const peer = new BroadcastChannel('gbp-auth')
    otherTabs.push(peer)
    const replies = []
    peer.onmessage = ({ data }) => replies.push(data)
    peer.postMessage({ type: 'rotation-request', sub: '5', sid: 'session-a', ver: 0, gen: 2 })
    await new Promise((resolve) => setTimeout(resolve, 30))
    expect(replies).toEqual([{ type: 'rotation', access: 'ver1-access', refresh: nextVersion }])
    stop()
  })

  it('未勾选记住登录时恢复另一个标签页已刷新的令牌，不将令牌持久化', async () => {
    const original = refreshToken('session-a', 0)
    const refresh = refreshToken('session-a', 1)
    writeStoredTokens('old-access', original, false)
    const peer = new BroadcastChannel('gbp-auth')
    otherTabs.push(peer)
    peer.onmessage = ({ data }) => {
      if (data.type === 'rotation-request') peer.postMessage({ type: 'rotation', access: 'new-access', refresh })
    }
    const result = await findRefreshedTokens(original, 1000)
    expect(result.refresh).toBe(refresh)
    expect(local.getItem('refresh_token')).toBeNull()
  })

  it('记住登录时另一个标签页已刷新并关闭（内存无 access），回退返回 localStorage 中更新一代 refresh', async () => {
    const original = refreshToken('session-a', 0)
    const newerRefresh = refreshToken('session-a', 1)
    local.setItem('refresh_token', newerRefresh)
    const result = await findRefreshedTokens(original, 30)
    expect(result).toEqual({ access: null, refresh: newerRefresh, remember: true })
  })
})
