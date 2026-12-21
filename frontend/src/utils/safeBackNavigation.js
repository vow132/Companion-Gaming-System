/** Only Vue Router's known, internal previous route can be used for back. */
export function safeBackTarget(router, route, state) {
  const previous = state?.back
  if (typeof previous !== 'string' || !previous.startsWith('/') || previous.startsWith('//') || /[\\\x00-\x1f]/.test(previous)) return null
  try {
    const resolved = router.resolve(previous)
    if (!resolved.matched?.length || resolved.matched.some((record) => record.path?.includes(':pathMatch'))) return null
    if (['login', 'register'].includes(resolved.name) || resolved.fullPath === route.fullPath) return null
    return resolved
  } catch { return null }
}

export function bossBackFallback(route) {
  if (route.name === 'boss-checkout') return { name: 'boss-product', params: { id: route.params.id } }
  if (route.name === 'boss-product') return { name: 'boss-category' }
  if (['boss-booster', 'service-detail'].includes(route.name)) return { name: 'boss-boosters' }
  if (['order-detail', 'order-create', 'afterSaleApply'].includes(route.name)) return { name: 'orders', query: { tab: 'published' } }
  if (route.name === 'chat-detail') return { name: 'message-center' }
  return { name: 'boss-me' }
}

export function navigateSafelyBack(router, route, state, fallback = bossBackFallback(route)) {
  if (safeBackTarget(router, route, state)) router.back()
  else router.replace(fallback)
}
