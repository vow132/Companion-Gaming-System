import { createRenderer, nextTick, ssrContextKey } from 'vue'
import { createPinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const fixture = vi.hoisted(() => ({ navigate: vi.fn() }))
vi.mock('@/router', () => ({ default: { push: vi.fn(), currentRoute: { value: { fullPath: '/login' } } } }))
vi.mock('vue-router', () => ({ useRoute: () => ({ query: {} }), useRouter: () => ({ push: fixture.navigate, resolve: () => ({ matched: [] }) }) }))
vi.mock('@/stores/games', () => ({ useGamesStore: () => ({ ensureCatalog: async () => {}, catalogGames: [], randomGame: null }) }))
vi.mock('@/stores/site', () => ({ useSiteStore: () => ({ settings: { login_session_days: 7 }, fetchSettings: async () => {} }) }))

import api from '@/utils/api'
import { useAuthStore } from '@/stores/auth'
import Login from '../LoginView.vue'

const captchaRequired = { status: 429, detail: { code: 'login_captcha_required', message: '登录尝试较多，请完成图形验证码后继续', captcha_required: true } }
const challenge = { verification_required: true, challenge_token: 'email-challenge', masked_email: 'b***@example.com', resend_after: 60 }
const success = { access_token: 'access', refresh_token: 'refresh', user: { id: 5, role: 'USER' } }
let app, auth, decisions, requests, captchaCalls, captchaFailure, holdCaptcha, releaseCaptcha
beforeEach(() => {
  const storage = () => { const values = new Map(); return { getItem: key => values.get(key) || null, setItem: (key, value) => values.set(key, value), removeItem: key => values.delete(key) } }
  vi.stubGlobal('localStorage', storage()); vi.stubGlobal('sessionStorage', storage())
  fixture.navigate.mockReset(); requests = []; decisions = []; captchaCalls = 0; captchaFailure = false; holdCaptcha = false
  const pinia = createPinia(); auth = useAuthStore(pinia)
  api.defaults.adapter = async config => {
    if (config.url === '/auth/captcha') {
      captchaCalls++; requests.push({ path: config.url, params: config.params })
      if (holdCaptcha) await new Promise(resolve => { releaseCaptcha = resolve })
      if (captchaFailure) throw new Error('Network Error')
      return { status: 200, data: { captcha_id: `captcha-${captchaCalls}`, image: `data:image/png;base64,image-${captchaCalls}` }, headers: {}, config }
    }
    if (config.url === '/auth/login') {
      requests.push({ path: config.url, payload: JSON.parse(config.data) })
      const decision = decisions.shift() || success
      if (decision.status) {
        const error = new Error('Login rejected'); error.config = config; error.response = { status: decision.status, data: { detail: decision.detail }, headers: {}, config }; throw error
      }
      return { status: 200, data: decision, headers: {}, config }
    }
    throw new Error(`Unexpected path: ${config.url}`)
  }
  app = createRenderer({ createComment: () => ({}), insert() {}, remove() {} }).createApp({ ...Login, render: () => null })
  app.use(pinia); app.provide(ssrContextKey, {}); app.mount({})
})
afterEach(() => { app?.unmount(); vi.unstubAllGlobals() })
async function form() {
  const view = app._instance.setupState
  view.email = ' Buyer@Example.com '; view.password = 'Password123'; await nextTick()
  return view
}
async function requireCaptcha(view) { decisions.push(captchaRequired); await view.handleLogin() }

describe('conditional login captcha with the real authentication and HTTP client', () => {
  it('keeps ordinary login free of captcha requests and fields', async () => {
    const view = await form(); await view.handleLogin()
    expect(captchaCalls).toBe(0); expect(requests[0].payload).not.toHaveProperty('captcha_id')
    expect(requests[0].payload).not.toHaveProperty('captcha_code'); expect(fixture.navigate).toHaveBeenCalledWith('/')
  })
  it('shows and fetches an email-bound captcha only after the server requires it', async () => {
    const view = await form(); await requireCaptcha(view)
    expect(view.loginCaptchaRequired).toBe(true); expect(view.loginCaptchaId).toBe('captcha-1')
    expect(view.loginCaptchaImage).toBe('data:image/png;base64,image-1')
    expect(requests[1]).toEqual({ path: '/auth/captcha', params: { scene: 'login', email: 'buyer@example.com' } })
    expect(view.isFormValid).toBe(false); expect(fixture.navigate).not.toHaveBeenCalled()
  })
  it('submits the one-use captcha and preserves the email verification step', async () => {
    const view = await form(); await requireCaptcha(view)
    expect(view.loginCaptchaRequired).toBe(true)
    view.loginCaptchaCode = ' AB12 '; decisions.push(challenge); await view.handleLogin()
    expect(requests[2].payload).toMatchObject({ captcha_id: 'captcha-1', captcha_code: 'AB12' })
    expect(view.challenge).toMatchObject({ token: 'email-challenge', maskedEmail: 'b***@example.com' })
    expect(view.loginCaptchaCode).toBe(''); expect(fixture.navigate).not.toHaveBeenCalled()
  })
  it('refreshes a consumed captcha after a wrong password while retaining the error', async () => {
    const view = await form(); await requireCaptcha(view)
    view.loginCaptchaCode = 'AB12'; decisions.push({ status: 401, detail: '用户名或密码错误' }); await view.handleLogin()
    expect(view.errorMessage).toBe('用户名或密码错误'); expect(view.loginCaptchaId).toBe('captcha-2')
    expect(view.loginCaptchaCode).toBe(''); expect(view.loginCaptchaRequired).toBe(true)
  })
  it('clears the email-bound challenge and discards its late image when the email changes', async () => {
    const view = await form(); await requireCaptcha(view)
    expect(view.loginCaptchaRequired).toBe(true)
    holdCaptcha = true; const pending = view.refreshLoginCaptcha()
    await vi.waitFor(() => expect(captchaCalls).toBe(2))
    view.email = 'other@example.com'; await nextTick(); releaseCaptcha(); await pending
    expect(view.loginCaptchaId).toBe(''); expect(view.loginCaptchaImage).toBe('')
    expect(view.loginCaptchaCode).toBe(''); expect(view.loginCaptchaRequired).toBe(false)
  })
  it('allows retrying a failed captcha fetch without submitting an incomplete challenge', async () => {
    const view = await form(); captchaFailure = true; await requireCaptcha(view)
    expect(view.loginCaptchaRequired).toBe(true); expect(view.loginCaptchaError).toContain('网络')
    expect(view.isFormValid).toBe(false)
    const before = requests.filter(request => request.path === '/auth/login').length
    await view.handleLogin()
    expect(requests.filter(request => request.path === '/auth/login')).toHaveLength(before)
    captchaFailure = false; await view.refreshLoginCaptcha()
    expect(view.loginCaptchaId).toBe('captcha-2'); expect(view.loginCaptchaError).toBe('')
  })
})
