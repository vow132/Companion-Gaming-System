import { setImmediate as settle } from 'node:timers/promises'
import { createRenderer, ssrContextKey } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import RankView from '../boss/BossRankView.vue'

const { api, auth, replace } = vi.hoisted(() => ({
  api: { boosterRank: vi.fn(), customerRank: vi.fn() },
  auth: { accessToken: 'token' },
  replace: vi.fn(),
}))
vi.mock('@/api/boss', () => ({ bossApi: api, formatMoney: String }))
vi.mock('@/utils/api', () => ({ default: {} }))
vi.mock('@/stores/auth', () => ({ useAuthStore: () => auth }))
vi.mock('vue-router', () => ({
  useRoute: () => ({ query: {}, fullPath: '/rank' }),
  useRouter: () => ({ replace }),
}))

function deferred() {
  let resolve, reject
  const promise = new Promise((yes, no) => { resolve = yes; reject = no })
  return { promise, resolve, reject }
}

let app
function openRank() {
  const renderer = createRenderer({ createComment: () => ({}), insert() {}, remove() {} })
  app = renderer.createApp({ ...RankView, render: () => null })
  app.provide(ssrContextKey, {})
  app.mount({})
  return app._instance.setupState
}

beforeEach(() => {
  vi.resetAllMocks()
  auth.accessToken = 'token'
  replace.mockResolvedValue(undefined)
})
afterEach(() => app?.unmount())

describe('排行榜慢 GET 请求与切换竞态', () => {
  it('旧 GET 完成时不能结束新周期的加载，也不能写入旧榜单', async () => {
    const old = deferred(), latest = deferred()
    api.boosterRank.mockReturnValueOnce(old.promise).mockReturnValueOnce(latest.promise)
    const view = openRank()
    view.period = 'day'
    expect(api.boosterRank).toHaveBeenLastCalledWith('day')
    old.resolve({ items: [{ rank: 1, username: '旧周榜', amount: 100 }] })
    await settle()
    expect(view.loading).toBe(true)
    expect(view.items).toEqual([])
    latest.resolve({ items: [{ rank: 1, username: '新日榜', amount: 200 }] })
    await settle()
    expect(view.rows[0].name).toBe('新日榜')
    expect(view.loading).toBe(false)
  })

  it('先返回的新标签榜单不被后返回的旧榜单覆盖', async () => {
    const old = deferred()
    api.boosterRank.mockReturnValue(old.promise)
    api.customerRank.mockResolvedValue({ items: [{ rank: 1, display_name: '客户', total_amount: 30, order_count: 2 }] })
    const view = openRank()
    view.tab = 'customer'
    await settle()
    old.resolve({ items: [{ rank: 1, username: '旧陪玩', amount: 100 }] })
    await settle()
    expect(view.rows[0].name).toBe('客户')
    expect(view.rows[0].value).toBe(30)
  })

  it('旧请求的迟到 401 不污染新标签的错误和加载状态', async () => {
    const old = deferred(), latest = deferred()
    api.boosterRank.mockReturnValue(old.promise)
    api.customerRank.mockReturnValue(latest.promise)
    const view = openRank()
    view.tab = 'customer'
    old.reject({ response: { status: 401 } })
    await settle()
    expect(view.loading).toBe(true)
    expect(view.needLogin).toBe(false)
    expect(view.loadError).toBe(false)
    latest.resolve({ items: [] })
    await settle()
    expect(view.loading).toBe(false)
  })

  it('最新 GET 失败会显示错误，并允许重试恢复', async () => {
    api.boosterRank.mockRejectedValueOnce(new Error('离线')).mockResolvedValueOnce({ items: [{ rank: 1, username: '恢复', amount: 1 }] })
    const view = openRank()
    await settle()
    expect(view.loadError).toBe(true)
    expect(view.loading).toBe(false)
    await expect(view.load()).resolves.toBeUndefined()
    expect(view.loadError).toBe(false)
    expect(view.rows[0].name).toBe('恢复')
  })
})
