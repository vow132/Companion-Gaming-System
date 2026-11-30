const moduleGroups = [
  {
    label: '运营',
    items: [
      { key: 'dashboard', label: '数据看板' },
      { key: 'orders', label: '派单管理' },
      { key: 'order-analytics', label: '发单数据', adminOnly: true },
      { key: 'afterSales', label: '售后管理' },
      { key: 'announcements', label: '公告管理', adminOnly: true },
      { key: 'publishRequests', label: '发单申请', adminOnly: true },
    ],
  },
  {
    label: '达人',
    items: [
      { key: 'boosterApplications', label: '入驻审核', adminOnly: true },
      { key: 'users', label: '用户管理', adminOnly: true },
      { key: 'deposit', label: '保证金管理', adminOnly: true },
      { key: 'depositLedger', label: '保证金流水', adminOnly: true },
    ],
  },
  {
    label: '资金',
    items: [
      { key: 'finance', label: '财务报表', adminOnly: true },
      { key: 'withdrawals', label: '提现处理' },
      { key: 'payout-batches', label: '打款批次', adminOnly: true },
      { key: 'wallet-adjust', label: '钱包调账' },
      { key: 'recharges', label: '支付记录', adminOnly: true },
      { key: 'service-fee', label: '服务费设置', adminOnly: true },
      { key: 'withdrawal-rule', label: '提现规则', adminOnly: true },
      { key: 'withdrawal-category', label: '提现分类', adminOnly: true },
    ],
  },
  {
    label: '营销与商品',
    items: [
      { key: 'marketing', label: '营销管理', adminOnly: true },
      { key: 'products', label: '商品管理', adminOnly: true },
      { key: 'games', label: '游戏管理' },
    ],
  },
  {
    label: '系统',
    items: [
      { key: 'audit', label: '审计日志', adminOnly: true },
      { key: 'site', label: '站点管理', adminOnly: true },
      { key: 'storage', label: '对象存储', adminOnly: true },
      { key: 'payment', label: '支付设置', adminOnly: true },
      { key: 'mail', label: '邮件设置', adminOnly: true },
      { key: 'sounds', label: '通知音频', adminOnly: true },
    ],
  },
]

export function adminModuleGroups(isAdmin) {
  return moduleGroups
    .map(group => ({ ...group, items: group.items.filter(item => !item.adminOnly || isAdmin) }))
    .filter(group => group.items.length)
}

export function resolveAdminTab(queryTab, groups) {
  const tab = Array.isArray(queryTab) ? queryTab[0] : queryTab
  return groups.some(group => group.items.some(item => item.key === tab)) ? tab : 'dashboard'
}
