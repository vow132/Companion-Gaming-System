import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, disposePinia, setActivePinia } from 'pinia'

const apiGet = vi.fn()
const apiPost = vi.fn()
vi.mock('@/utils/api', () => ({
  default: { get: (...args) => apiGet(...args), post: (...args) => apiPost(...args) },
  refreshAccessToken: vi.fn(),
}))
vi.mock('@/utils/sound', () => ({
  playChatMessage: vi.fn(),
  playClaimed: vi.fn(),
  playNewOrder: vi.fn(),
}))

import { useAuthStore } from '@/stores/auth'
import { useChatStore } from '@/stores/chat'

beforeEach(() => {
  apiGet.mockReset().mockResolvedValue({ data: { total_unread: 0, items: [] } })
  apiPost.mockReset()
  vi.stubGlobal('location', { protocol: 'https:', host: 'example.test' })
  vi.stubGlobal('document', { visibilityState: 'visible' })
  const windowListeners = new Map()
  vi.stubGlobal('window', {
    setInterval: (...args) => globalThis.setInterval(...args),
    clearInterval: (...args) => globalThis.clearInterval(...args),
    setTimeout: (...args) => globalThis.setTimeout(...args),
    clearTimeout: (...args) => globalThis.clearTimeout(...args),
    addEventListener: (name, listener) => windowListeners.set(name, listener),
    removeEventListener: (name, listener) => windowListeners.delete(name, listener),
    dispatchEvent: (event) => windowListeners.get(event.type)?.(event),
  })
  vi.stubGlobal('localStorage', {
    values: new Map(),
    getItem(key) { return this.values.get(key) ?? null },
    setItem(key, value) { this.values.set(key, String(value)) },
    removeItem(key) { this.values.delete(key) },
  })
  const pinia = createPinia()
  setActivePinia(pinia)
  const auth = useAuthStore()
  auth.setTokens('test-access-token', 'test-refresh-token')
  auth.setUser({ id: 1, role: 'ADMIN' })
  globalThis.__testPinia = pinia
})

afterEach(() => {
  disposePinia(globalThis.__testPinia)
  delete globalThis.__testPinia
  vi.unstubAllGlobals()
})

describe('chat startConversation stale success', () => {
  const riskEvent = (revision, reminder = null) => ({ data: JSON.stringify({ event: 'message_risk_updated', data: {
    conversation_id: 42, message_id: 7, risk_reminder: reminder, risk_revision: revision,
  } }) })
  const staleMessage = () => ({ id: 7, content: '原文', meta_json: { risk_reminder: '待核查', other: '保留', risk_revision: 1 } })

  it.each([null, 10])('preserves an ALLOWED event when an older history request completes (before=%s)', async beforeId => {
    const chat = useChatStore()
    chat.messagesByConversation = { 42: [staleMessage()] }
    let finish
    apiGet.mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    const pending = chat.fetchMessages(42, beforeId)
    await chat.handleWsMessage(riskEvent(2))
    finish({ data: [staleMessage()] })
    const response = await pending
    expect(response.success).toBe(true)
    expect(chat.messagesByConversation[42][0].meta_json.risk_reminder).toBeUndefined()
    expect(response.data[0].meta_json.risk_reminder).toBeUndefined()
    expect(chat.messagesByConversation[42][0].meta_json.other).toBe('保留')
  })

  it('remembers a release arriving before the message is first loaded', async () => {
    const chat = useChatStore()
    await chat.handleWsMessage(riskEvent(2))
    apiGet.mockResolvedValueOnce({ data: [staleMessage()] })
    await chat.fetchMessages(42)
    expect(chat.messagesByConversation[42][0].meta_json.risk_reminder).toBeUndefined()
  })

  it('ignores older review events and accepts a newer history snapshot', async () => {
    const chat = useChatStore()
    chat.messagesByConversation = { 42: [staleMessage()] }
    await chat.handleWsMessage(riskEvent(3))
    await chat.handleWsMessage(riskEvent(2, '旧确认提醒'))
    expect(chat.messagesByConversation[42][0].meta_json.risk_reminder).toBeUndefined()
    apiGet.mockResolvedValueOnce({ data: [{ ...staleMessage(), meta_json: { risk_reminder: '新确认提醒', risk_revision: 4 } }] })
    await chat.fetchMessages(42)
    expect(chat.messagesByConversation[42][0].meta_json.risk_reminder).toBe('新确认提醒')
    await chat.handleWsMessage(riskEvent(3))
    expect(chat.messagesByConversation[42][0].meta_json.risk_reminder).toBe('新确认提醒')
  })

  it('clears remembered reviews together with chat session state', async () => {
    const chat = useChatStore()
    await chat.handleWsMessage(riskEvent(2))
    chat.disconnectWebSocket({ clearState: true })
    apiGet.mockResolvedValueOnce({ data: [staleMessage()] })
    await chat.fetchMessages(42)
    expect(chat.messagesByConversation[42][0].meta_json.risk_reminder).toBe('待核查')
  })

  it('clears a released risk reminder in place without changing unread or message content', async () => {
    const chat = useChatStore()
    chat.messagesByConversation = { 42: [{ id: 7, content: '原文', meta_json: { risk_reminder: '待核查', other: '保留' } }] }
    chat.unreadTotal = 3
    await chat.handleWsMessage({ data: JSON.stringify({ event: 'message_risk_updated', data: {
      conversation_id: 42, message_id: 7, risk_reminder: null,
    } }) })
    expect(chat.messagesByConversation[42][0]).toMatchObject({ content: '原文', meta_json: { other: '保留' } })
    expect(chat.messagesByConversation[42][0].meta_json.risk_reminder).toBeUndefined()
    expect(chat.unreadTotal).toBe(3)
  })
  it('returns the created conversation payload when the session rotates mid-flight', async () => {
    // 线上缺陷：access token 过期 → 401 → axios 拦截器刷新换新 token，
    // 会话其实已创建成功，但旧逻辑只回 { success: true, stale: true }，
    // 调用方对 undefined 取 id 抛 TypeError，按钮永久卡「打开中…」。
    const chat = useChatStore()
    const auth = useAuthStore()
    const conversation = { id: 42, target_user_id: 7, order_id: 9, unread_count: 0 }

    apiPost.mockImplementation(async () => {
      // 模拟拦截器在 POST 在飞期间刷新令牌，导致 auth context 翻转
      auth.setTokens('rotated-access-token', 'test-refresh-token')
      return { data: conversation }
    })

    const result = await chat.startConversation(7, 9)

    expect(result).toEqual({ success: true, stale: true, data: conversation })
    // 契约：success 为 true 时必须带 data，调用方才敢取 result.data.id
    expect(result.success === true ? result.data : true).toBeTruthy()
    // stale 路径不回写 store（context 已翻转，数据可能属于旧会话视角）
    expect(chat.conversations).toEqual([])
    expect(chat.unreadByConversation).toEqual({})
  })

  it('returns the conversation and writes it to the store on the normal path', async () => {
    const chat = useChatStore()
    const conversation = { id: 42, target_user_id: 7, order_id: 9, unread_count: 2 }

    apiPost.mockResolvedValue({ data: conversation })

    const result = await chat.startConversation(7, 9)

    expect(result.success).toBe(true)
    expect(result.stale).toBeUndefined()
    expect(result.data).toEqual(conversation)
    expect(chat.conversations.map((item) => item.id)).toEqual([42])
    expect(chat.unreadByConversation[42]).toBe(2)
  })
})
