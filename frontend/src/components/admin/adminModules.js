const OPERATOR = ['SUPER_ADMIN', 'OPERATOR']
const FINANCE = ['SUPER_ADMIN', 'FINANCE']
const ALL = ['SUPER_ADMIN', 'OPERATOR', 'FINANCE']
const SUPER = ['SUPER_ADMIN']
const item = (key, label, roles, children) => ({ key, label, roles, children })
const moduleGroups = [
  { label: '运营', items: [
    item('dashboard', '数据看板', ALL),
    item('orders', '订单与售后', ALL, [item('orders', '派单管理', ALL), item('afterSales', '售后管理', ALL), item('order-analytics', '发单数据', ALL)]),
    item('announcements', '公告管理', OPERATOR),
    item('publishRequests', '发单申请', OPERATOR),
    item('operational-alerts', '运营预警', OPERATOR),
    item('chat-risk', '聊天风控', OPERATOR),
  ] },
  { label: '达人', items: [
    item('boosterApplications', '入驻审核', OPERATOR),
    item('users', '用户与巡检', OPERATOR, [item('users', '用户管理', OPERATOR), item('moderation', '内容巡检', OPERATOR)]),
    item('deposit', '保证金', FINANCE, [item('deposit', '保证金管理', FINANCE), item('depositLedger', '保证金流水', FINANCE)]),
  ] },
  { label: '资金', items: [
    item('finance', '财务报表', FINANCE),
    item('order-tips', '打赏流水', FINANCE),
    item('withdrawals', '提现与打款', FINANCE, [item('withdrawals', '提现处理', FINANCE), item('payout-batches', '打款批次', FINANCE), item('withdrawal-rule', '提现规则', SUPER), item('withdrawal-category', '提现分类', SUPER)]),
    item('wallet-adjust', '钱包调账', FINANCE),
    item('recharges', '支付与服务费', FINANCE, [item('recharges', '支付记录', FINANCE), item('payment', '支付设置', SUPER), item('service-fee', '服务费设置', SUPER)]),
  ] },
  { label: '商品与系统', items: [
    item('products', '商品与营销', OPERATOR, [item('products', '商品管理', OPERATOR), item('games', '游戏管理', OPERATOR), item('marketing', '营销管理', OPERATOR)]),
    item('audit', '审计日志', SUPER),
    item('site', '系统设置', SUPER, [item('site', '站点管理', SUPER), item('storage', '对象存储', SUPER), item('mail', '邮件设置', SUPER), item('sounds', '通知音频', SUPER), item('backup', '数据库备份', SUPER)]),
  ] },
]

export function adminModuleGroups(admin = false) {
  const role = typeof admin === 'string' ? admin : admin ? 'SUPER_ADMIN' : null
  return moduleGroups.map(group => ({ ...group, items: group.items
    .filter(entry => entry.roles.includes(role))
    .map(entry => ({ ...entry, children: entry.children?.filter(child => child.roles.includes(role)) }))
  })).filter(group => group.items.length)
}

export function resolveAdminTab(queryTab, groups) {
  const tab = Array.isArray(queryTab) ? queryTab[0] : queryTab
  return groups.some(group => group.items.some(entry => entry.key === tab || entry.children?.some(child => child.key === tab))) ? tab : groups[0]?.items[0]?.key || 'dashboard'
}
