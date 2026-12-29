/**
 * Authentication store using Pinia.
 * Manages user authentication state, tokens, and auth operations.
 */

import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import api, { refreshAccessToken } from '@/utils/api'
import { clearCheckoutDraft } from '@/utils/checkoutDraft'
import { clearSignedUrlCache } from '@/utils/signedImage'
import { unsubscribeFromPush } from '@/services/push'
import { normalizeLogoutReason, reasonFromError } from '@/utils/authReason'
import { clearPrivateSession } from '@/utils/privateSession'
import { beginSessionRotation, resetSessionRotation } from '@/utils/sessionRotation'
import {
  announceRefresh,
  borrowSessionTokens,
  clearStoredTokens,
  readStoredTokens,
  writeStoredTokens,
} from '@/utils/tokenStorage'

const DEVICE_ID_STORAGE_KEY = 'device_id'

// 同一浏览器的稳定设备标识：后端按它复用会话行、并把超限账号最早登录的
// 设备踢下线（WS close 4002）。没有 crypto.randomUUID（旧内核/非安全上下文）
// 时用 Math.random 拼一个 UUID v4 形态的字符串兜底。
function createDeviceId() {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID()
  }
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (char) => {
    const random = (Math.random() * 16) | 0
    const value = char === 'x' ? random : (random & 0x3) | 0x8
    return value.toString(16)
  })
}

function readOrCreateDeviceId() {
  try {
    const existing = localStorage.getItem(DEVICE_ID_STORAGE_KEY)
    if (existing) return existing
    const created = createDeviceId()
    localStorage.setItem(DEVICE_ID_STORAGE_KEY, created)
    return created
  } catch {
    // 隐私模式/存储被禁用：本次会话内仍保持同一 id，只是一个不持久的临时值
    return createDeviceId()
  }
}

export const useAuthStore = defineStore('auth', () => {
  // State
  const user = ref(null)
  const deviceId = ref(readOrCreateDeviceId())
  // 令牌位置由「N 天内免登录」决定（localStorage / 本标签页 sessionStorage），
  // 见 utils/tokenStorage.js
  const storedTokens = readStoredTokens()
  // access 只在内存：整页刷新后由 initialize() 用 refresh 换新
  const accessToken = ref(null)
  const refreshToken = ref(storedTokens.refresh)
  const rememberDevice = ref(storedTokens.remember)
  const loading = ref(false)
  const error = ref(null)
  // Monotonic session generation invalidates in-flight requests when the
  // authenticated account changes or the current session is logged out.
  const sessionGeneration = ref(0)
  // 最近一次退出的原因（null = 用户主动登出）。被服务端踢下线时写入
  // device-limit / password-changed / password-reset / account-disabled /
  // session-expired / session-invalidated（映射见 utils/authReason.js），
  // 让登录页能解释"为什么突然回到这里"，而不是让用户一脸茫然地重新输入
  // 密码。持久化到 sessionStorage：被踢后整页刷新/重开标签页也能保留原因
  // （内存里的 ref 会随刷新丢失）。
  const readStoredLogoutReason = () => {
    try {
      return sessionStorage.getItem('logout_reason') || null
    } catch {
      return null
    }
  }
  const lastLogoutReason = ref(readStoredLogoutReason())

  // Getters
  const isAuthenticated = computed(() => !!accessToken.value && !!user.value)
  // 老板端拆分（2026-11-29，见 docs/ROADMAP.md）：USER=老板（只下单），
  // BOOSTER=打手（经管理员审核/升级，可抢单/交付/提现），ADMIN=管理员
  const isBooster = computed(() => user.value?.role === 'BOOSTER')
  const isBoss = computed(() => user.value?.role === 'USER')
  const isAdmin = computed(() => user.value?.role === 'ADMIN')
  const userRole = computed(() => user.value?.role || null)
  // 发单/接单权限：管理员不受限。发单以后端快照 can_publish_effective 为准
  // （全站开放/管理员/个人封禁的最终判定），旧响应没有该字段时回退到
  // publish_banned / can_publish 的默认放行逻辑，兼容旧接口和旧测试 fixture。
  const canPublish = computed(() => {
    if (isAdmin.value) return true
    if (user.value?.can_publish_effective === true) return true
    if (user.value?.can_publish_effective === false) return false
    if (user.value?.publish_banned === true) return false
    return user.value?.can_publish !== false
  })
  const canAccept = computed(() => isAdmin.value || user.value?.can_accept !== false)

  // Actions
  let authRequestSeq = 0

  // remember 省略时沿用当前存放位置（刷新令牌、改密码只换令牌不换位置）
  function setTokens(access, refresh, remember) {
    if (typeof remember === 'boolean') rememberDevice.value = remember
    accessToken.value = access
    refreshToken.value = refresh
    writeStoredTokens(access, refresh, rememberDevice.value)
  }

  function clearTokens() {
    accessToken.value = null
    refreshToken.value = null
    clearStoredTokens()
  }

  // 新标签页：其他标签页以「未勾选免登录」登录时，向它借一份令牌。
  // 只在本标签页没有任何令牌时等待（最多约 300ms），同一页面只做一次。
  let hydratePromise = null
  function hydrateFromOtherTabs() {
    if (accessToken.value || refreshToken.value) return Promise.resolve(false)
    if (!hydratePromise) {
      hydratePromise = borrowSessionTokens()
        .then((tokens) => {
          if (!tokens || accessToken.value || refreshToken.value) return false
          rememberDevice.value = false
          accessToken.value = tokens.access
          refreshToken.value = tokens.refresh
          return true
        })
        .catch(() => false)
    }
    return hydratePromise
  }

  function applyTokenResponse(data, remember) {
    const { access_token, refresh_token, user: userData } = data
    // Explicit login starts a new session even when the account is unchanged.
    // A token refresh uses setTokens directly and preserves this generation.
    if (user.value?.id != null && user.value.id === userData?.id) {
      clearPrivateSession()
      clearSignedUrlCache()
      clearCheckoutDraft()
      sessionGeneration.value += 1
    }
    setTokens(access_token, refresh_token, remember)
    setUser(userData)
  }

  function errorResult(err) {
    const detail = err?.original?.response?.data?.detail ?? err?.response?.data?.detail
    const retryAfter = Number(
      (detail && typeof detail === 'object' ? detail.retry_after : null) ?? err?.retryAfter,
    )
    return {
      success: false,
      error: err?.message || '请求失败',
      status: err?.status,
      code: detail && typeof detail === 'object' ? detail.code || null : null,
      captchaRequired: Boolean(detail && typeof detail === 'object' && detail.captcha_required),
      retryAfter: Number.isFinite(retryAfter) && retryAfter > 0 ? retryAfter : null,
    }
  }

  function setUser(userData) {
    const previousUserId = user.value?.id ?? null
    const nextUserId = userData?.id ?? null
    if (previousUserId !== nextUserId && (previousUserId !== null || nextUserId !== null)) {
      if (previousUserId !== null) { clearPrivateSession(); clearSignedUrlCache(); clearCheckoutDraft() }
      sessionGeneration.value += 1
    }
    user.value = userData
  }

  async function fetchCaptcha(params) {
    try {
      const response = await api.get('/auth/captcha', params ? { params } : undefined)
      return { success: true, captchaId: response.data.captcha_id, image: response.data.image }
    } catch (err) {
      return { success: false, error: err.message }
    }
  }

  async function register(email, username, password, captchaId, captchaCode, options = {}) {
    const { emailCode = '', remember = false, inviteCode = '' } = options
    loading.value = true
    error.value = null

    try {
      // 注册验证码关闭时后端不要求这两个字段：只在拿到验证码时提交，
      // 避免把空串当成一次无效的验证码校验。
      const payload = {
        email,
        username,
        password,
        device_id: deviceId.value,
        remember_device: !!remember,
      }
      if (captchaId) payload.captcha_id = captchaId
      if (captchaCode) payload.captcha_code = captchaCode
      if (emailCode) payload.email_code = String(emailCode).trim()
      if (inviteCode) payload.invite_code = String(inviteCode).trim()

      const response = await api.post('/auth/register', payload)
      applyTokenResponse(response.data, !!remember)
      return { success: true }
    } catch (err) {
      error.value = err.message
      return errorResult(err)
    } finally {
      loading.value = false
    }
  }

  // 注册前获取邮箱验证码（后台开启图形验证码时先校验图形码）
  async function sendRegisterCode(email, captchaId, captchaCode) {
    try {
      const payload = { email }
      if (captchaId) payload.captcha_id = captchaId
      if (captchaCode) payload.captcha_code = captchaCode
      const response = await api.post('/auth/email-code', payload)
      return {
        success: true,
        maskedEmail: response.data.masked_email,
        resendAfter: Number(response.data.resend_after) || 60,
      }
    } catch (err) {
      return errorResult(err)
    }
  }

  // 登录：后台开启登录邮箱验证时，密码正确后返回 verificationRequired，
  // 页面再收集验证码调用 verifyLogin（remember 由挑战令牌带到服务端）。
  async function login(email, password, options = {}) {
    const remember = !!options.remember
    const captchaId = options.captchaId || ''
    const captchaCode = typeof options.captchaCode === 'string' ? options.captchaCode.trim() : ''
    loading.value = true
    error.value = null

    try {
      const payload = {
        email,
        password,
        // 后端按 device_id 复用同一浏览器的会话，并据此执行同时在线设备上限
        device_id: deviceId.value,
        remember_device: remember,
      }
      if (captchaId) payload.captcha_id = captchaId
      if (captchaCode) payload.captcha_code = captchaCode
      const response = await api.post('/auth/login', payload)
      if (response.data?.verification_required) {
        return {
          success: true,
          verificationRequired: true,
          challengeToken: response.data.challenge_token,
          maskedEmail: response.data.masked_email,
          resendAfter: Number(response.data.resend_after) || 60,
          remember,
        }
      }
      applyTokenResponse(response.data, remember)
      return { success: true }
    } catch (err) {
      error.value = err.message
      return errorResult(err)
    } finally {
      loading.value = false
    }
  }

  async function verifyLogin(challengeToken, code, options = {}) {
    const remember = !!options.remember
    loading.value = true
    error.value = null
    try {
      const response = await api.post('/auth/login/verify', {
        challenge_token: challengeToken,
        code: String(code || '').trim(),
        device_id: deviceId.value,
      })
      applyTokenResponse(response.data, remember)
      return { success: true }
    } catch (err) {
      error.value = err.message
      return errorResult(err)
    } finally {
      loading.value = false
    }
  }

  async function resendLoginCode(challengeToken) {
    try {
      const response = await api.post('/auth/login/resend', { challenge_token: challengeToken })
      return {
        success: true,
        maskedEmail: response.data.masked_email,
        resendAfter: Number(response.data.resend_after) || 60,
      }
    } catch (err) {
      return errorResult(err)
    }
  }

  // 并发去重：路由守卫、生命周期、initialize 可能同时请求 /auth/me。
  // 只有同一 token/session 的请求才共享，避免账号切换时复用旧 Promise。
  let meInFlight = null
  let meInFlightToken = null
  let meInFlightGeneration = null

  async function fetchCurrentUser() {
    if (!accessToken.value) {
      return { success: false }
    }
    const generation = sessionGeneration.value
    const token = accessToken.value
    if (meInFlight && meInFlightToken === token && meInFlightGeneration === generation) {
      return meInFlight
    }
    const requestSeq = ++authRequestSeq
    meInFlightToken = token
    meInFlightGeneration = generation
    meInFlight = (async () => {
      loading.value = true
      error.value = null
      try {
        const response = await api.get('/auth/me')
        // 注意：这里不能用 token 是否变化来判断 stale——401 拦截器刷新令牌是
        // 请求成功路径的常态（冷加载 access 过期时），刷新后 token 必然变化，
        // 但响应就是同一个账号的有效会话；把这种结果当 stale 丢弃会导致
        // "带着新令牌却永远未登录"。账号切换/登出由 sessionGeneration 覆盖。
        if (requestSeq !== authRequestSeq || generation !== sessionGeneration.value) {
          return { success: false, stale: true }
        }
        setUser(response.data)
        return { success: true }
      } catch (err) {
        // Token might be invalid, clear everything, but only for this session.
        if (requestSeq !== authRequestSeq || generation !== sessionGeneration.value) {
          return { success: false, stale: true, error: err.message }
        }
        if (err.status === 401) {
          // 拦截器可能刚按结构化 detail.code 写入精确原因（改密码/设备超限/
          // 管理员重置/停用/过期）；已有原因时不能再用无参 logout 清掉它。
          const reason = normalizeLogoutReason(lastLogoutReason.value)
            || reasonFromError(err)
          logout(reason)
        } else {
          error.value = err.message
        }
        return { success: false, error: err.message }
      } finally {
        if (requestSeq === authRequestSeq) {
          loading.value = false
          meInFlight = null
          meInFlightToken = null
          meInFlightGeneration = null
        }
      }
    })()
    return meInFlight
  }

  async function updateProfile(data) {
    loading.value = true
    error.value = null
    
    try {
      const response = await api.put('/auth/me', data)
      setUser(response.data)
      return { success: true }
    } catch (err) {
      error.value = err.message
      return { success: false, error: err.message }
    } finally {
      loading.value = false
    }
  }

  // 改密码会作废旧令牌并返回新令牌。在这段"令牌正在轮换"的窗口里，其他
  // 在飞请求可能带着旧令牌拿到 401 —— 此时绝不能走刷新（旧 refresh 已被
  // 服务端版本号作废，刷新必失败 → 把操作者自己当成被盗号踢下线）。闸门
  // 让拦截器先等轮换完成，再用新令牌重放。
  async function changePassword(currentPassword, newPassword) {
    loading.value = true
    error.value = null
    const endRotation = beginSessionRotation()

    try {
      const response = await api.post(
        '/auth/change-password',
        {
          current_password: currentPassword,
          new_password: newPassword,
        },
        // 本请求自己不能等闸门，否则会等自己形成死锁
        { skipSessionRotationWait: true },
      )
      const { access_token, refresh_token, user: userData } = response.data
      if (access_token && refresh_token) {
        setTokens(access_token, refresh_token)
        announceRefresh(access_token, refresh_token)
      }
      if (userData) {
        setUser(userData)
      }
      return { success: true }
    } catch (err) {
      error.value = err.message
      return { success: false, error: err.message }
    } finally {
      endRotation()
      loading.value = false
    }
  }

  async function signOut() {
    const context = getSessionContext()
    try {
      await unsubscribeFromPush(() => isCurrentSession(context)).catch(() => {})
      if (context.generation === sessionGeneration.value && accessToken.value) {
        await api.post('/auth/logout', null, { skipAuthRecovery: true })
      }
    } finally {
      if (context.generation === sessionGeneration.value) logout()
    }
  }

  function logout(reason = null) {
    clearPrivateSession()
    clearSignedUrlCache()
    clearCheckoutDraft()
    const normalizedReason = normalizeLogoutReason(reason)
    authRequestSeq += 1
    meInFlight = null
    meInFlightToken = null
    meInFlightGeneration = null
    sessionGeneration.value += 1
    resetSessionRotation()
    lastLogoutReason.value = normalizedReason
    try {
      if (normalizedReason) sessionStorage.setItem('logout_reason', normalizedReason)
      else sessionStorage.removeItem('logout_reason')
    } catch { /* 隐私模式下不可用，忽略 */ }
    clearTokens()
    user.value = null
    error.value = null
    // 注销会作废在飞的 fetchCurrentUser：其 finally 因序号不匹配跳过复位，
    // 这里必须兜底清掉 loading，否则登录页的按钮会被永久禁用（"一直点没反应"），
    // 只有整页刷新才能恢复。
    loading.value = false
  }

  function clearLogoutReason() {
    lastLogoutReason.value = null
    try {
      sessionStorage.removeItem('logout_reason')
    } catch { /* 隐私模式下不可用，忽略 */ }
  }

  function getSessionContext() {
    return { generation: sessionGeneration.value, userId: user.value?.id ?? null, token: accessToken.value }
  }

  function isCurrentSession(context, { requireAuthenticated = true, requireSameToken = true } = {}) {
    if (!context || context.generation !== sessionGeneration.value) {
      return false
    }
    // Business requests can survive a normal access-token refresh; socket and
    // subscription operations keep the original-token check by default.
    if (requireSameToken && context.token !== accessToken.value) return false
    if (context.userId !== (user.value?.id ?? null)) {
      return false
    }
    return !requireAuthenticated || isAuthenticated.value
  }

  // Initialize - try to fetch user if token exists
  async function initialize() {
    await hydrateFromOtherTabs()
    if (accessToken.value) {
      await fetchCurrentUser()
      return
    }
    // 只有 refresh token（access 过期/丢失）也要恢复会话，否则带着有效
    // 登录凭证打开页面会停在未登录态。刷新失败再清空。
    if (refreshToken.value) {
      const attempted = refreshToken.value
      try {
        await refreshAccessToken({
          get refreshToken() { return refreshToken.value },
          get accessToken() { return accessToken.value },
          setTokens,
        })
        await fetchCurrentUser()
      } catch (error) {
        if (refreshToken.value !== attempted || error.response?.status !== 401) return
        // 刷新失败：先按结构化的 detail.code 记下原因，再清令牌/用户。
        // 已有精确原因（例如并发 WS 4002 已写入 device-limit）时不覆盖。
        const reason = normalizeLogoutReason(lastLogoutReason.value)
          || reasonFromError(error)
        logout(reason)
      }
    }
  }

  return {
    // State
    user,
    deviceId,
    accessToken,
    refreshToken,
    rememberDevice,
    loading,
    error,
    sessionGeneration,
    lastLogoutReason,
    // Getters
    isAuthenticated,
    isBooster,
    isBoss,
    isAdmin,
    userRole,
    canPublish,
    canAccept,
    // Actions
    setTokens,
    clearTokens,
    setUser,
    fetchCaptcha,
    hydrateFromOtherTabs,
    register,
    sendRegisterCode,
    login,
    verifyLogin,
    resendLoginCode,
    fetchCurrentUser,
    updateProfile,
    changePassword,
    logout,
    signOut,
    clearLogoutReason,
    getSessionContext,
    isCurrentSession,
    initialize,
  }
})
