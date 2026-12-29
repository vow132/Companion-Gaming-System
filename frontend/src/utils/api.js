/**
 * Axios HTTP client configuration with JWT interceptor.
 * Automatically injects authentication token into requests.
 */

import axios from 'axios'
import { useAuthStore } from '@/stores/auth'
import router from '@/router'
import { syncServerTime } from '@/utils/display'
import { getNextRetryDelayMs, shouldRetryRequest } from '@/utils/apiRetry'
import { normalizeLogoutReason, reasonFromError } from '@/utils/authReason'
import { announceRefresh, findRefreshedTokens, isNewerRefresh, refreshClaims } from '@/utils/tokenStorage'
import { privateSessionEpoch } from '@/utils/privateSession'
import { pendingSessionRotation } from '@/utils/sessionRotation'
import { requestAdminReauth } from '@/utils/adminReauth'

const rawApiBaseURL = import.meta.env.VITE_API_BASE_URL || '/api/v1'
const apiBaseURL = rawApiBaseURL.endsWith('/')
  ? rawApiBaseURL.slice(0, -1)
  : rawApiBaseURL

function apiPath(path) {
  return `${apiBaseURL}${path}`
}

// Create axios instance with base configuration
const api = axios.create({
  baseURL: apiBaseURL,
  timeout: 30000,
  headers: {
    'Content-Type': 'application/json',
  },
})

// Request interceptor - inject JWT token
api.interceptors.request.use(
  (config) => {
    const authStore = useAuthStore()
    if (config.privateEpoch != null && config.privateEpoch !== privateSessionEpoch()) {
      return Promise.reject({ stale: true, message: '登录会话已切换' })
    }
    config.privateEpoch = privateSessionEpoch()
    const token = authStore.accessToken
    config.authGeneration = authStore.sessionGeneration
    if (typeof FormData !== 'undefined' && config.data instanceof FormData) {
      // Let the browser add the multipart boundary; JSON defaults otherwise
      // cause Axios to serialize uploaded files instead of sending their bytes.
      if (typeof config.headers.delete === 'function') config.headers.delete('Content-Type')
      else delete config.headers['Content-Type']
    }
    
    if (token) {
      config.headers.Authorization = `Bearer ${token}`
    }
    
    return config
  },
  (error) => {
    return Promise.reject(error)
  }
)

const pendingRefresh = new Map()

export function refreshAccessToken(authStore) {
  const original = authStore.refreshToken
  if (pendingRefresh.has(original)) return pendingRefresh.get(original)

  async function rotate() {
    let activeRefresh = original
    const alreadyRotated = () => isNewerRefresh(original, authStore.refreshToken) && authStore.accessToken
    const adopt = (tokens) => {
      if ((authStore.refreshToken === original || authStore.refreshToken === activeRefresh) && tokens?.access && tokens.refresh) {
        authStore.setTokens(tokens.access, tokens.refresh)
        return tokens.access
      }
      return alreadyRotated()
    }
    const found = await findRefreshedTokens(original)
    const existing = alreadyRotated() || adopt(found)
    if (existing) return existing
    if (found?.refresh && isNewerRefresh(original, found.refresh)) activeRefresh = found.refresh
    if (authStore.refreshToken !== original) throw new Error('登录会话已切换')
    const requestRefresh = async (token) => {
      const { data } = await axios.post(apiPath('/auth/refresh'), { refresh_token: token }, { timeout: 15000 })
      const access = adopt({ access: data.access_token, refresh: data.refresh_token })
      if (!access) throw new Error('登录会话已切换')
      announceRefresh(authStore.accessToken, authStore.refreshToken)
      return access
    }
    try {
      return await requestRefresh(activeRefresh)
    } catch (error) {
      // 无 Web Locks 的浏览器可能同时提交旧一代。读取同会话获胜者的结果。
      if (error.response?.status === 401) {
        const retryFound = await findRefreshedTokens(original, 1500, true)
        const fresh = alreadyRotated() || adopt(retryFound)
        if (fresh) return fresh
        // 获胜标签页写入 localStorage 后已关闭（内存 access 为空）：用更新一代 refresh 再换一次。
        if (retryFound?.refresh && isNewerRefresh(activeRefresh, retryFound.refresh)) {
          activeRefresh = retryFound.refresh
          if (authStore.refreshToken !== original) throw new Error('登录会话已切换')
          return await requestRefresh(activeRefresh)
        }
      }
      throw error
    }
  }

  const sid = refreshClaims(original)?.sid
  const locks = globalThis.navigator?.locks
  const request = sid && locks ? locks.request(`gbp-refresh-${sid}`, rotate) : rotate()
  const result = request.finally(() => pendingRefresh.delete(original))
  pendingRefresh.set(original, result)
  return result
}

// ── Error message extraction ──
// 后端 422 验证失败返回 { detail, errors: [{field, message}] }，把 errors 的
// 具体原因合并成一句可读文案；其余错误沿用 detail。所有 store/页面统一受益。
function readableApiError(error) {
  let data = error.response?.data
  if (typeof ArrayBuffer !== 'undefined' && data instanceof ArrayBuffer) {
    try {
      data = JSON.parse(new TextDecoder('utf-8').decode(new Uint8Array(data)))
    } catch {
      data = null
    }
  }
  const messages = []

  if (Array.isArray(data?.errors)) {
    for (const item of data.errors) {
      if (typeof item === 'string') {
        messages.push(item)
      } else if (item?.message) {
        messages.push(item.message)
      }
    }
    if (messages.length > 0) return messages.join('；')
  }

  const detail = data?.detail
  if (detail && typeof detail === 'object' && !Array.isArray(detail)) {
    // 结构化错误（如 {code, message, ...}）：message 作为可读文案；
    // 完整结构保留在 rejected.original，供需要字段级处理的调用方取用。
    if (typeof detail.message === 'string' && detail.message) return detail.message
  }
  if (Array.isArray(detail)) {
    for (const item of detail) {
      if (typeof item === 'string') {
        messages.push(item)
      } else if (item?.msg) {
        messages.push(item.msg)
      }
    }
    if (messages.length > 0) return messages.join('；')
  }

  // 网络层失败（没收到任何响应）：把 axios 的英文原始报错（"timeout of
  // 10000ms exceeded" / "Network Error"）翻译成可操作的中文提示，
  // 避免用户对着一句英文不知道发生了什么。
  if (!data && error.message) {
    if (/timeout/i.test(error.message)) return '网络连接超时，请检查网络后重试'
    if (/network/i.test(error.message)) return '网络连接失败，请检查网络后重试'
  }

  return detail || error.message || '请求失败'
}

// 429 的 Retry-After：优先响应头（标准），其次后端结构化 detail（限流接口
// 统一在 detail.retry_after 里带秒数）。解析失败返回 null，调用方按默认退避。
function readRetryAfterSeconds(error) {
  const response = error.response
  if (!response) return null
  const raw = response.headers?.['retry-after']
    ?? response.headers?.['Retry-After']
    ?? response.data?.detail?.retry_after
  const seconds = Number(raw)
  return Number.isFinite(seconds) && seconds > 0 ? seconds : null
}

// Response interceptor - handle errors and token refresh
api.interceptors.response.use(
  // 每个响应的 Date 头用于校准服务器时钟（倒计时锚点），见 display.js
  (response) => {
    if (response.config?.privateEpoch != null && response.config.privateEpoch !== privateSessionEpoch()) {
      return Promise.reject({ stale: true, message: '登录会话已切换' })
    }
    syncServerTime(response.headers?.date)
    return response
  },
  async (error) => {
    const originalRequest = error.config
    if (error.stale || (originalRequest?.privateEpoch != null && originalRequest.privateEpoch !== privateSessionEpoch())) {
      return Promise.reject({ stale: true, message: '登录会话已切换' })
    }
    const authStore = useAuthStore()

    // 网络层失败（超时/连接被重置，没收到任何响应）且为幂等 GET：
    // 等待片刻后换一条新连接重试，把跨境链路偶发的连接黑洞对用户隐藏。
    // 只重试一次，且绝不覆盖写请求——见 utils/apiRetry.js。
    if (originalRequest && shouldRetryRequest(error, originalRequest._netRetryCount || 0)) {
      const delay = getNextRetryDelayMs(originalRequest._netRetryCount || 0)
      originalRequest._netRetryCount = (originalRequest._netRetryCount || 0) + 1
      await new Promise((resolve) => setTimeout(resolve, delay))
      return api(originalRequest)
    }

    const reauthHeader = error.response?.headers?.get?.('x-admin-reauth')
      ?? error.response?.headers?.['x-admin-reauth']
      ?? error.response?.headers?.['X-Admin-Reauth']
    if (error.response?.status === 403 && originalRequest && !originalRequest._adminReauthed
      && authStore.isAdmin && (reauthHeader === 'required' || error.response?.data?.detail === '请先验证管理员密码')) {
      originalRequest._adminReauthed = true
      const approved = await requestAdminReauth(password => api.post('/admin/security/reauth', { password }))
      if (approved && originalRequest.authGeneration === authStore.sessionGeneration) return api(originalRequest)
      return Promise.reject({ status: 403, message: '操作已取消，请验证管理员身份后再试' })
    }

    // Handle 401 Unauthorized
    if (error.response?.status === 401 && originalRequest && !originalRequest._retry
      && !originalRequest.skipAuthRecovery && !/^\/auth\/login(?:\/|$)/.test(originalRequest.url)) {
      originalRequest._retry = true
      if (originalRequest.authGeneration !== authStore.sessionGeneration) {
        return Promise.reject({ message: '登录会话已切换' })
      }
      const sentToken = originalRequest.headers?.Authorization
      if (sentToken && authStore.accessToken && sentToken !== `Bearer ${authStore.accessToken}`) {
        return api(originalRequest)
      }

      // 设备被挤下线：直接按 device-limit 登出，不再尝试 refresh
      //（refresh 也必然失败，且会多一次无意义请求）。
      if (error.response?.data?.detail?.code === 'device_limit') {
        authStore.logout('device-limit')
        router.push({ name: 'login', query: { redirect: router.currentRoute.value.fullPath, reason: 'device-limit' } })
        return Promise.reject(error)
      }

      // 改密码正在进行令牌轮换：此时带旧令牌回来的 401 属正常现象，不能
      // 走刷新（旧 refresh 已被服务端作废，刷新必失败会把自己踢下线）。
      // 等轮换完成，用新令牌重放原请求。改密码请求自身带 skipSessionRotationWait，
      // 否则它会等自己。
      if (!originalRequest.skipSessionRotationWait) {
        const rotation = pendingSessionRotation()
        if (rotation) {
          await rotation
          const rotatedToken = authStore.accessToken
          if (rotatedToken && originalRequest.authGeneration === authStore.sessionGeneration) {
            originalRequest.headers = originalRequest.headers || {}
            originalRequest.headers.Authorization = `Bearer ${rotatedToken}`
            return api(originalRequest)
          }
        }
      }

      if (authStore.refreshToken) {
        const attemptedToken = authStore.refreshToken
        try {
          const newToken = await refreshAccessToken(authStore)
          originalRequest.headers.Authorization = `Bearer ${newToken}`
          return api(originalRequest)
        } catch (refreshError) {
          if (originalRequest.authGeneration !== authStore.sessionGeneration || attemptedToken !== authStore.refreshToken) {
            return Promise.reject({ message: '登录会话已切换' })
          }
          if (!refreshError.response || refreshError.response.status !== 401) {
            return Promise.reject({ message: readableApiError(refreshError), status: refreshError.response?.status })
          }
          // 已由 WS 4002/其他并发 401 写入的精确原因优先，不能被并发请求
          // 改写成笼统的「登录过期」；没有既有原因时才按刷新失败的 detail
          // code 映射（session_expired / password_changed / admin_reset...）。
          const existingReason = normalizeLogoutReason(authStore.lastLogoutReason)
          const logoutReason = existingReason || reasonFromError(refreshError)
          authStore.logout(logoutReason)
          router.push({ name: 'login', query: { redirect: router.currentRoute.value.fullPath, reason: logoutReason } })
          return Promise.reject(error)
        }
      } else {
        const existingReason = normalizeLogoutReason(authStore.lastLogoutReason)
        const logoutReason = existingReason || reasonFromError(error)
        authStore.logout(logoutReason)
        router.push({ name: 'login', query: { redirect: router.currentRoute.value.fullPath, reason: logoutReason } })
      }
    }

    return Promise.reject({
      status: error.response?.status,
      message: readableApiError(error),
      errors: error.response?.data?.errors,
      // 429 退避用：大厅摘要/列表需要按 Retry-After 精确等待，不能立即重试
      retryAfter: readRetryAfterSeconds(error),
      original: error,
    })
  }
)

export default api
