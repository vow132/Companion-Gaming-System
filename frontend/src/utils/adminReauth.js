import { reactive } from 'vue'

export const adminReauthState = reactive({ open: false, busy: false, error: '' })
let pending = null
let finish = null
let verifyPassword = null

export function requestAdminReauth(verify) {
  if (pending) return pending
  adminReauthState.open = true
  adminReauthState.error = ''
  verifyPassword = verify
  pending = new Promise(resolve => { finish = resolve })
  return pending
}

export async function submitAdminReauth(password) {
  if (!password || adminReauthState.busy) return
  adminReauthState.busy = true
  adminReauthState.error = ''
  try {
    await verifyPassword(password)
    complete(true)
  } catch (e) { adminReauthState.error = e.message || '验证失败，请重试' }
  finally { adminReauthState.busy = false }
}

function complete(success) {
  finish?.(success)
  finish = null
  pending = null
  verifyPassword = null
  adminReauthState.open = false
}
export function cancelAdminReauth() {
  if (!adminReauthState.busy) complete(false)
}
