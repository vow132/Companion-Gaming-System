import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import api from '@/utils/api'
import { restorePushSubscription, subscribeToPush, unsubscribeFromPush } from './push'

vi.mock('@/utils/api', () => ({ default: { get: vi.fn(), post: vi.fn(), delete: vi.fn() } }))

function device(endpoint) {
  return {
    endpoint,
    unsubscribe: vi.fn().mockResolvedValue(true),
    toJSON: () => ({ endpoint, keys: { p256dh: 'public', auth: 'key' } }),
  }
}

describe('后台通知与设备会话', () => {
  let oldDevice
  let newDevice
  let pushManager

  beforeEach(() => {
    oldDevice = device('https://push.example/old')
    newDevice = device('https://push.example/new')
    pushManager = {
      getSubscription: vi.fn().mockResolvedValue(oldDevice),
      subscribe: vi.fn().mockResolvedValue(newDevice),
    }
    const registration = { pushManager }
    vi.stubGlobal('window', { PushManager: {}, Notification: {} })
    vi.stubGlobal('Notification', { permission: 'granted' })
    vi.stubGlobal('navigator', { serviceWorker: {
      ready: Promise.resolve(registration), getRegistration: async () => registration,
    } })
    vi.clearAllMocks()
  })
  afterEach(() => vi.unstubAllGlobals())

  it('另一个会话留下的浏览器订阅不会被自动绑定或注销', async () => {
    api.get.mockResolvedValue({ data: [] })
    const status = await restorePushSubscription()
    expect(status.subscribed).toBe(false)
    expect(api.post).not.toHaveBeenCalled()
    expect(oldDevice.unsubscribe).not.toHaveBeenCalled()
  })

  it('退出未订阅的会话会保留其他账号的浏览器订阅', async () => {
    api.get.mockResolvedValue({ data: [] })
    await unsubscribeFromPush()
    expect(api.delete).not.toHaveBeenCalled()
    expect(oldDevice.unsubscribe).not.toHaveBeenCalled()
  })

  it('当前会话可以刷新已登记的浏览器订阅', async () => {
    api.get.mockResolvedValue({ data: [{ enabled: true, endpoint: oldDevice.endpoint }] })
    expect((await restorePushSubscription()).subscribed).toBe(true)
    expect(api.post).toHaveBeenCalledWith('/push/subscribe', expect.objectContaining({ endpoint: oldDevice.endpoint }))
  })

  it('用户主动开启后才为当前账号建立独立订阅', async () => {
    api.get.mockResolvedValueOnce({ data: { public_key: 'QUJD' } }).mockResolvedValueOnce({ data: [] })
    await subscribeToPush()
    expect(oldDevice.unsubscribe).toHaveBeenCalledOnce()
    expect(api.post).toHaveBeenCalledWith('/push/subscribe', expect.objectContaining({ endpoint: newDevice.endpoint }))
  })
})
