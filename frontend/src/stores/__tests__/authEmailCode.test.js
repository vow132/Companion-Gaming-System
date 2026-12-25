import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, disposePinia, setActivePinia } from 'pinia'

const apiPost = vi.fn()

vi.mock('@/utils/api', () => ({
  default: {
    get: vi.fn(),
    post: (...args) => apiPost(...args),
    put: vi.fn(),
  },
  refreshAccessToken: vi.fn(),
}))

import { useAuthStore } from '@/stores/auth'

function memoryStorage() {
  const map = new Map()
  return {
    getItem: (key) => (map.has(key) ? map.get(key) : null),
    setItem: (key, value) => map.set(key, String(value)),
    removeItem: (key) => map.delete(key),
    clear: () => map.clear(),
  }
}

let pinia

beforeEach(() => {
  globalThis.localStorage = memoryStorage()
  globalThis.sessionStorage = memoryStorage()
  apiPost.mockReset()
  pinia = createPinia()
  setActivePinia(pinia)
})

afterEach(() => disposePinia(pinia))

const tokenResponse = {
  data: {
    access_token: 'acc',
    refresh_token: 'ref',
    token_type: 'bearer',
    expires_in: 7200,
    user: { id: 7, email: 'u@example.com', username: 'U', role: 'USER' },
  },
}

describe('登录邮箱验证码', () => {
  it('需要验证码时返回挑战而不保存令牌', async () => {
    const store = useAuthStore()
    apiPost.mockResolvedValueOnce({
      data: {
        verification_required: true,
        challenge_token: 'chal',
        masked_email: 'u***@example.com',
        resend_after: 60,
        expires_in: 600,
      },
    })
    const result = await store.login('u@example.com', 'Pass1234', { remember: true })
    expect(apiPost).toHaveBeenCalledWith('/auth/login', expect.objectContaining({
      email: 'u@example.com',
      remember_device: true,
      device_id: store.deviceId,
    }))
    expect(result).toMatchObject({
      success: true,
      verificationRequired: true,
      challengeToken: 'chal',
      maskedEmail: 'u***@example.com',
      resendAfter: 60,
      remember: true,
    })
    expect(store.accessToken).toBeNull()
    expect(store.loading).toBe(false)
  })

  it('验证通过后按「免登录」选择保存令牌', async () => {
    const store = useAuthStore()
    apiPost.mockResolvedValueOnce(tokenResponse)
    const result = await store.verifyLogin('chal', ' 123456 ', { remember: true })
    expect(result).toEqual({ success: true })
    expect(apiPost).toHaveBeenCalledWith('/auth/login/verify', {
      challenge_token: 'chal',
      code: '123456',
      device_id: store.deviceId,
    })
    expect(store.accessToken).toBe('acc')
    expect(store.refreshToken).toBe('ref')
    // access 只存内存，不落 Web Storage；refresh 按免登录选择存 localStorage
    expect(localStorage.getItem('access_token')).toBeNull()
    expect(sessionStorage.getItem('access_token')).toBeNull()
    expect(localStorage.getItem('refresh_token')).toBe('ref')
    expect(sessionStorage.getItem('refresh_token')).toBeNull()
    expect(store.rememberDevice).toBe(true)
    expect(store.user.id).toBe(7)
  })

  it('不勾选免登录：令牌只在本标签页', async () => {
    const store = useAuthStore()
    apiPost.mockResolvedValueOnce(tokenResponse)
    await store.login('u@example.com', 'Pass1234')
    expect(store.accessToken).toBe('acc')
    expect(sessionStorage.getItem('access_token')).toBeNull()
    expect(localStorage.getItem('access_token')).toBeNull()
    expect(sessionStorage.getItem('refresh_token')).toBe('ref')
    expect(localStorage.getItem('refresh_token')).toBeNull()
    expect(localStorage.getItem('auth_session_tabs')).toBe('1')
    // 刷新令牌沿用原位置
    store.setTokens('acc2', 'ref2')
    expect(store.accessToken).toBe('acc2')
    expect(sessionStorage.getItem('access_token')).toBeNull()
    expect(sessionStorage.getItem('refresh_token')).toBe('ref2')
    store.logout()
    expect(sessionStorage.getItem('access_token')).toBeNull()
    expect(sessionStorage.getItem('refresh_token')).toBeNull()
  })

  it('错误结果带上结构化 code 与 retry_after', async () => {
    const store = useAuthStore()
    apiPost.mockRejectedValueOnce({
      status: 429,
      message: '验证码已发送，请 42 秒后再试',
      retryAfter: 42,
      original: { response: { data: { detail: { code: 'email_code_rate_limited', retry_after: 42 } } } },
    })
    const result = await store.resendLoginCode('chal')
    expect(result).toMatchObject({
      success: false,
      status: 429,
      code: 'email_code_rate_limited',
      retryAfter: 42,
    })
  })
})

describe('注册邮箱验证码', () => {
  it('获取验证码带上图形验证码', async () => {
    const store = useAuthStore()
    apiPost.mockResolvedValueOnce({ data: { masked_email: 'n***@example.com', resend_after: 60, expires_in: 600 } })
    const result = await store.sendRegisterCode('new@example.com', 'cid', 'abcd')
    expect(apiPost).toHaveBeenCalledWith('/auth/email-code', {
      email: 'new@example.com',
      captcha_id: 'cid',
      captcha_code: 'abcd',
    })
    expect(result).toEqual({ success: true, maskedEmail: 'n***@example.com', resendAfter: 60 })
  })

  it('注册提交邮箱验证码与免登录选择', async () => {
    const store = useAuthStore()
    apiPost.mockResolvedValueOnce(tokenResponse)
    await store.register('new@example.com', 'New', 'Pass1234', '', '', { emailCode: '654321', remember: true })
    const payload = apiPost.mock.calls[0][1]
    expect(payload).toMatchObject({ email_code: '654321', remember_device: true })
    expect(payload).not.toHaveProperty('captcha_id')
    expect(localStorage.getItem('access_token')).toBeNull()
    expect(localStorage.getItem('refresh_token')).toBe('ref')
  })
})
