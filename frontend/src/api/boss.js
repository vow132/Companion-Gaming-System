/**
 * 老板端接口（2026-11-29，见 docs/ROADMAP.md 第四节）。
 * 浏览类接口免登录；下单、打手资料需要登录。
 */
import api from '@/utils/api'

function clean(params = {}) {
  return Object.fromEntries(
    Object.entries(params).filter(([, value]) => value !== undefined && value !== null && value !== ''),
  )
}

/** 把后端错误转成一句给人看的话 */
export function errorText(error, fallback = '操作失败，请稍后重试') {
  const detail = error?.errors ?? error?.original?.response?.data?.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail) && detail[0]?.msg) return String(detail[0].msg).replace(/^Value error, /, '')
  if (detail?.message) return detail.message
  return (typeof error?.message === 'string' && error.message) || fallback
}

export const bossApi = {
  announcements: () => api.get('/announcements').then((r) => r.data),
  categories: () => api.get('/products/categories').then((r) => r.data),
  products: (params) => api.get('/products', { params: clean(params) }).then((r) => r.data),
  product: (id) => api.get(`/products/${id}`).then((r) => r.data),
  orderProduct: (id, payload) => api.post(`/products/${id}/order`, payload).then((r) => r.data),
  customerRank: (period = 'week') => api.get('/products/leaderboard/customers', { params: { period } }).then((r) => r.data),
  boosterRank: (period = 'week') => api.get('/leaderboard', { params: { period } }).then((r) => r.data),

  boosters: (params) => api.get('/boosters', { params: clean(params) }).then((r) => r.data),
  booster: (id) => api.get(`/boosters/${id}`).then((r) => r.data),
  updateMyBoosterProfile: (payload) => api.put('/boosters/me/profile', payload).then((r) => r.data),
  myProducts: () => api.get('/boosters/me/products').then((r) => r.data),
  setMyProducts: (productIds) => api.put('/boosters/me/products', { product_ids: productIds }).then((r) => r.data),

  orderService: (id, payload) => api.post(`/services/${id}/order`, payload).then((r) => r.data),
  myOrders: (params) => api.get('/orders/', { params: clean({ mine_published: true, ...params }) }).then((r) => r.data),
  myOrderCounts: () => api.get('/orders/my-counts').then((r) => r.data),
  wallet: () => api.get('/wallet').then((r) => r.data),

  boosterApplication: () => api.get('/users/me/booster-application').then((r) => r.data),
  submitBoosterApplication: (formData) => api.post('/users/booster-application', formData).then((r) => r.data),
}

export const adminCatalogApi = {
  categories: () => api.get('/admin/product-categories').then((r) => r.data),
  createCategory: (payload) => api.post('/admin/product-categories', payload).then((r) => r.data),
  updateCategory: (id, payload) => api.put(`/admin/product-categories/${id}`, payload).then((r) => r.data),
  deleteCategory: (id) => api.delete(`/admin/product-categories/${id}`).then((r) => r.data),
  products: (params) => api.get('/admin/products', { params: clean(params) }).then((r) => r.data),
  product: (id) => api.get(`/admin/products/${id}`).then((r) => r.data),
  createProduct: (payload) => api.post('/admin/products', payload).then((r) => r.data),
  updateProduct: (id, payload) => api.put(`/admin/products/${id}`, payload).then((r) => r.data),
  deleteProduct: (id) => api.delete(`/admin/products/${id}`).then((r) => r.data),
  uploadProductImage: (file) => {
    const form = new FormData()
    form.append('image', file)
    return api.post('/admin/products/upload-image', form).then((r) => r.data.url)
  },
  updateBooster: (userId, payload) => api.put(`/admin/boosters/${userId}`, payload).then((r) => r.data),
  applications: (status) => api.get('/admin/users/applications', { params: clean({ status }) }).then((r) => r.data),
  // 入驻审核按申请版本校验。
  reviewApplication: (userId, payload) => api.put(`/admin/users/${userId}/review`, payload).then((r) => r.data),
}

export const WORK_STATUS_LABEL = { AVAILABLE: '可接单', BUSY: '忙碌中', RESTING: '休息中' }
export const LEVEL_LABEL = { NORMAL: '普通打手', ACE: '王牌打手' }

export function formatMoney(value) {
  const num = Number(value)
  if (!Number.isFinite(num)) return '--'
  return Number.isInteger(num) ? String(num) : num.toFixed(2)
}
