import { defineStore } from 'pinia'
import { ref } from 'vue'
import api from '@/utils/api'
import { confirmDialog } from '@/utils/dialog'

const emptyPagination = { page: 1, pageSize: 20, total: 0, pages: 0 }

export const useAdminUsersStore = defineStore('adminUsers', () => {
  const users = ref([])
  const pagination = ref({ ...emptyPagination })
  const loading = ref(false)
  const error = ref('')

  async function fetchUsers(options = {}) {
    loading.value = true
    error.value = ''
    try {
      const response = await api.get('/admin/users', { params: {
        page: options.page || pagination.value.page, page_size: options.pageSize || pagination.value.pageSize,
        query: options.query || undefined, role: options.role || undefined,
        is_active: options.isActive === '' || options.isActive == null ? undefined : options.isActive,
        // 权限筛选走后端（才能保证分页口径与总数正确）
        can_publish: options.can_publish === '' || options.can_publish == null ? undefined : options.can_publish,
        can_accept: options.can_accept === '' || options.can_accept == null ? undefined : options.can_accept,
        // 封禁筛选：true=只看被封禁发单的用户
        publish_banned: options.publish_banned === '' || options.publish_banned == null ? undefined : options.publish_banned,
      } })
      const data = response.data || {}
      users.value = data.items || []
      pagination.value = { page: data.page || 1, pageSize: data.page_size || 20, total: data.total || 0, pages: data.pages || 0 }
      return { success: true, data }
    } catch (err) { error.value = err.message || '加载用户失败'; return { success: false, error: error.value } }
    finally { loading.value = false }
  }

  async function getUser(id) { try { const r = await api.get(`/admin/users/${id}`); return { success: true, data: r.data } } catch (e) { return fail(e) } }
  async function updateUser(id, payload) { try { const r = await api.patch(`/admin/users/${id}`, payload); replace(r.data); return { success: true, data: r.data } } catch (e) { return fail(e) } }
  async function resetPassword(id, password) { try { const r = await api.post(`/admin/users/${id}/reset-password`, { password }); return { success: true, data: r.data } } catch (e) { return fail(e) } }
  async function setStatus(id, isActive) { try { const r = await api.post(`/admin/users/${id}/status`, { is_active: isActive }); replace(r.data); return { success: true, data: r.data } } catch (e) { return fail(e) } }
  async function setRestrictions(id, payload) { try { const r = await api.post(`/admin/users/${id}/restrictions`, payload); replace(r.data); return { success: true, data: r.data } } catch (e) { return fail(e) } }
  // GET /admin/users/bulk-publish-permission/preview —— { eligible, pending }
  // eligible=启用中非管理员用户数；pending=其中有待审核申请的去重用户数
  async function fetchBulkPreview() { try { const r = await api.get('/admin/users/bulk-publish-permission/preview'); return { success: true, data: r.data } } catch (e) { return fail(e) } }
  // POST /admin/users/bulk-publish-permission —— { scope:'selected'|'all_non_admin', user_ids?, can_publish }
  async function bulkPublishPermission(payload) { try { const r = await api.post('/admin/users/bulk-publish-permission', payload); return { success: true, data: r.data } } catch (e) { return fail(e) } }
  async function confirmAdjustment(id, amount, reason, type, requestKey) {
    let preview
    try { preview = { success: true, data: (await api.get(`/admin/users/${id}/balance`)).data } }
    catch (e) { preview = fail(e) }
    if (!preview.success) return preview
    const isDeposit = type === 'deposit'
    if (isDeposit && amount > 0 && preview.data.role !== 'BOOSTER') {
      return { success: false, error: '只有打手可以转入保证金；老板账号不适用保证金权益' }
    }
    const label = isDeposit ? '保证金' : '可用余额'
    const before = Number(isDeposit ? preview.data.wallet.deposit_balance : preview.data.wallet.available)
    const projected = (Math.round(before * 100) + Math.round(amount * 100)) / 100
    if (projected < 0) return { success: false, error: `本次扣减超过用户${label}` }
    const prompt = [
      `确认调整 ${preview.data.username}（#${id}）的${label}？`,
      `变动 ${amount > 0 ? '+' : ''}${amount.toFixed(2)} 元，¥${before.toFixed(2)} → 预计 ¥${projected.toFixed(2)}`,
      `原因：${reason}`,
    ].join('\n')
    const ok = await confirmDialog({
      title: `确认调整${label}`,
      message: prompt,
      confirmText: '确认调整',
      tone: amount < 0 ? 'danger' : 'default',
    })
    if (!ok) return { success: false, cancelled: true }
    try {
      const body = isDeposit ? { delta: amount, remark: reason } : { amount, reason }
      const response = requestKey
        ? await api.post(`/admin/users/${id}/adjust-${type}`, body, { headers: { 'Idempotency-Key': requestKey } })
        : await api.post(`/admin/users/${id}/adjust-${type}`, body)
      const { data } = response
      return { success: true, data }
    } catch (e) { return fail(e) }
  }
  async function fetchUserTransactions(id, page = 1) {
    try {
      const r = await api.get(`/admin/users/${id}/transactions`, { params: { page, page_size: 20 } })
      return { success: true, data: r.data }
    } catch (e) { return fail(e) }
  }
  async function fetchUserOrders(id, options = {}) {
    try {
      const r = await api.get(`/admin/users/${id}/orders`, { params: {
        status: options.status || undefined,
        page: options.page || 1,
        page_size: options.pageSize || 20,
        q: options.q || undefined,
      } })
      return { success: true, data: r.data }
    } catch (e) { return fail(e) }
  }
  function replace(user) { const index = users.value.findIndex((item) => item.id === user?.id); if (index >= 0) users.value.splice(index, 1, user) }
  function fail(e) { return { success: false, error: e.message || '操作失败' } }
  return { users, pagination, loading, error, fetchUsers, getUser, updateUser, resetPassword, setStatus, setRestrictions, fetchBulkPreview, bulkPublishPermission, confirmAdjustment, fetchUserTransactions, fetchUserOrders }
})
