import api from '@/utils/api'

export function base64ToUint8Array(value) {
  const padding = '='.repeat((4 - (value.length % 4)) % 4)
  const binary = atob((value + padding).replace(/-/g, '+').replace(/_/g, '/'))
  return Uint8Array.from(binary, (char) => char.charCodeAt(0))
}

export function pushCapability() {
  return typeof window !== 'undefined' && 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window
}

function subscriptionPayload(subscription) {
  const { endpoint, keys, expirationTime } = subscription.toJSON()
  return { endpoint, p256dh: keys.p256dh, auth: keys.auth, expiration_time: expirationTime ? new Date(expirationTime).toISOString() : null }
}

async function isRegisteredHere(subscription) {
  const { data } = await api.get('/push/subscribe')
  return data.some(item => item.enabled && item.endpoint === subscription.endpoint)
}

export async function getPushStatus() {
  if (!pushCapability()) return { supported: false, permission: 'unsupported', subscribed: false }
  const registration = await navigator.serviceWorker.getRegistration()
  const subscription = await registration?.pushManager.getSubscription()
  const subscribed = Boolean(subscription && await isRegisteredHere(subscription))
  return { supported: true, permission: Notification.permission, subscribed, subscription }
}

export async function subscribeToPush(isCurrent = () => true) {
  if (!pushCapability()) throw new Error('当前浏览器不支持后台通知')
  if (Notification.permission !== 'granted') {
    const permission = await Notification.requestPermission()
    if (permission !== 'granted') throw new Error('通知权限未开启')
  }
  const keyResponse = await api.get('/push/public-key')
  const publicKey = keyResponse.data?.public_key || keyResponse.data?.publicKey || keyResponse.data?.key
  if (!publicKey) throw new Error('后台通知尚未配置')
  const registration = await navigator.serviceWorker.ready
  let subscription = await registration.pushManager.getSubscription()
  if (subscription && !await isRegisteredHere(subscription)) {
    if (!isCurrent()) return
    await subscription.unsubscribe()
    subscription = null
  }
  if (!isCurrent()) return
  subscription ||= await registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: base64ToUint8Array(publicKey) })
  if (!isCurrent()) return
  await api.post('/push/subscribe', subscriptionPayload(subscription))
  return subscription
}

export async function restorePushSubscription({ isCurrent = () => true } = {}) {
  const status = await getPushStatus()
  if (status.subscribed && isCurrent()) {
    await api.post('/push/subscribe', subscriptionPayload(status.subscription))
  }
  return status
}

export async function unsubscribeFromPush(isCurrent = () => true) {
  if (!pushCapability()) return
  const registration = await navigator.serviceWorker.getRegistration()
  const subscription = await registration?.pushManager.getSubscription()
  if (!subscription || !isCurrent()) return
  const registered = await isRegisteredHere(subscription)
  if (!registered || !isCurrent()) return
  try {
    await api.delete('/push/subscribe', { data: { endpoint: subscription.endpoint } })
  } finally {
    if (isCurrent()) await subscription.unsubscribe()
  }
}
