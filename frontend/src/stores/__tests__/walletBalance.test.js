import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import api from '@/utils/api'
import { clearPrivateSession } from '@/utils/privateSession'
import { useWalletStore } from '../wallet'

vi.mock('@/utils/api', () => ({ default: { get: vi.fn() } }))

beforeEach(() => {
  setActivePinia(createPinia())
  vi.resetAllMocks()
})

describe('钱包余额快照', () => {
  it('流水游标按会话清理，迟到请求不能清除新请求的loading', async () => {
    const store = useWalletStore()
    api.get.mockResolvedValueOnce({ data: { items: [{ id: 1 }], page: 1, page_size: 10, total: 20, pages: 2, next_cursor: 'account-a-cursor' } })
    await store.fetchTransactions({ page: 1 })
    let rejectOld
    api.get.mockImplementationOnce(() => new Promise((resolve, reject) => { rejectOld = reject }))
    const old = store.fetchTransactions({ page: 2 })
    expect(api.get.mock.calls.at(-1)[1].params.cursor).toBe('account-a-cursor')
    clearPrivateSession()
    let resolveNew
    api.get.mockImplementationOnce(() => new Promise(resolve => { resolveNew = resolve }))
    const current = store.fetchTransactions({ page: 2 })
    expect(api.get.mock.calls.at(-1)[1].params.cursor).toBeUndefined()
    rejectOld(new Error('旧账号请求失败'))
    expect(await old).toMatchObject({ stale: true })
    expect(store.transactionsLoading).toBe(true)
    expect(store.error).toBeNull()
    resolveNew({ data: { items: [{ id: 2 }], page: 2, page_size: 10, total: 20, pages: 2 } })
    await current
    expect(store.transactions).toEqual([{ id: 2 }])
    expect(store.transactionsLoading).toBe(false)
  })
  it('首次失败与真实零余额可区分，刷新失败保留上次成功时间和金额', async () => {
    const store = useWalletStore()
    api.get.mockRejectedValueOnce(new Error('余额离线'))
    await store.fetchWallet()
    expect(store.walletError).toBe('余额离线')
    expect(store.wallet).toBeNull()
    expect(store.walletUpdatedAt).toBeNull()

    api.get.mockResolvedValueOnce({ data: { available_balance: '0.00', total_income: '42.60' } })
    await store.fetchWallet()
    expect(store.walletError).toBeNull()
    expect(store.wallet.available_balance).toBe(0)
    expect(store.wallet.total_income).toBe(42.6)
    expect(store.wallet.total_withdrawn).toBeNull()
    const updatedAt = store.walletUpdatedAt
    expect(Date.parse(updatedAt)).toBeGreaterThan(0)

    api.get.mockResolvedValueOnce({ data: {} })
    await store.fetchWallet()
    expect(store.walletError).toBeTruthy()
    expect(store.wallet.total_income).toBe(42.6)
    expect(store.walletUpdatedAt).toBe(updatedAt)
  })

  it('旧读取与上一会话的迟到响应不能覆盖新钱包', async () => {
    const store = useWalletStore()
    let resolveOld
    api.get.mockImplementationOnce(() => new Promise(resolve => { resolveOld = resolve }))
    const older = store.fetchWallet()
    api.get.mockResolvedValueOnce({ data: { available_balance: '12.50' } })
    await store.fetchWallet()
    resolveOld({ data: { available_balance: 1 } })
    expect(await older).toMatchObject({ stale: true })
    expect(store.wallet.available_balance).toBe(12.5)

    api.get.mockImplementationOnce(() => new Promise(resolve => { resolveOld = resolve }))
    const previousSession = store.fetchWallet()
    clearPrivateSession()
    resolveOld({ data: { available_balance: 99 } })
    expect(await previousSession).toMatchObject({ stale: true })
    expect(store.wallet.available_balance).toBe(12.5)
  })
})
