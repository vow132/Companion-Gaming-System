/** Reorders always pass through a current quote and preserve the original order. */
export function reorderTarget(order, { canPublish = true, mode = 'repeat' } = {}) {
  if (!order?.id) return { error: '原订单不存在，请重新选择。' }
  const query = { source_order_id: String(order.id), ...(mode === 'rebuild' ? { mode } : {}) }
  if (order.order_source === 'PRODUCT' || order.product_id) {
    if (!order.product_id) return { error: '原商品已不可用，请从商品列表重新选择。' }
    if (order.sku_id) query.sku = String(order.sku_id)
    const booster = order.designated_booster_id || order.booster_id
    if (mode === 'repeat' && booster) query.booster = String(booster)
    return { to: { name: 'boss-checkout', params: { id: order.product_id }, query } }
  }
  if (order.order_source === 'SERVICE' || order.service_id) {
    if (!order.service_id) return { error: '原服务已不可用，请从达人服务中重新选择。' }
    return { to: { name: 'service-detail', params: { id: order.service_id }, query } }
  }
  return { to: canPublish
    ? { path: '/orders/create', query: { recycle: String(order.id), mode } }
    : { name: 'publish-permission' } }
}
