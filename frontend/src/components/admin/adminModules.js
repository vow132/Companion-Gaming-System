const OPERATOR = ['SUPER_ADMIN', 'OPERATOR']
const FINANCE = ['SUPER_ADMIN', 'FINANCE']
const ALL = ['SUPER_ADMIN', 'OPERATOR', 'FINANCE']
const SERVICE = ['SUPER_ADMIN', 'OPERATOR', 'SUPPORT']
const READ_ORDERS = [...ALL, 'SUPPORT']
const SUPER = ['SUPER_ADMIN']
const item = (key, label, roles, options = {}) => ({
  key,
  label,
  roles,
  icon: options.icon || 'CircleDot',
  keywords: options.keywords || [],
  children: options.children,
})
const moduleGroups = [
  { label: '运营', items: [
    item('dashboard', '数据看板', ALL, { icon: 'LayoutDashboard', keywords: ['overview', 'stats', 'kpi', '趋势', '总览', '营收', '排行'] }),
    item('support', '客服待办', SERVICE, { icon: 'MessagesSquare', keywords: ['排队', '回复', '模板', '超时'] }),
    item('orders', '订单与售后', READ_ORDERS, {
      icon: 'ClipboardList',
      keywords: ['派单', '争议', '退款', 'orders'],
      children: [
        item('orders', '订单管理', READ_ORDERS, { icon: 'ClipboardList', keywords: ['订单', 'dispatch', '改派'] }),
        item('afterSales', '售后管理', READ_ORDERS, { icon: 'ShieldAlert', keywords: ['争议', '退款', '仲裁', 'aftersale'] }),
        item('order-analytics', '发单数据', ALL, { icon: 'TrendingUp', keywords: ['分析', '统计', 'analytics'] }),
      ],
    }),
    item('announcements', '公告管理', OPERATOR, { icon: 'Megaphone', keywords: ['通知', '弹窗', 'notice'] }),
    item('publishRequests', '发单申请', OPERATOR, { icon: 'FileCheck2', keywords: ['权限', '审批', 'publish'] }),
    item('operational-alerts', '运营预警', OPERATOR, { icon: 'BellRing', keywords: ['超时', '风险', '监控', 'alerts'] }),
    item('chat-risk', '聊天风控', SERVICE, { icon: 'MessageSquareWarning', keywords: ['引流', '违规', '敏感词', 'chat'] }),
  ] },
  { label: '达人', items: [
    item('boosterApplications', '入驻审核', OPERATOR, { icon: 'UserCheck', keywords: ['打手', '陪玩', '申请', '试音'] }),
    item('users', '用户与巡检', SERVICE, {
      icon: 'Users',
      keywords: ['封禁', '王牌', '审核', '语音'],
      children: [
        item('users', '用户查询', SERVICE, { icon: 'Users', keywords: ['账号', '等级', '权限', 'users'] }),
        item('moderation', '内容巡检', OPERATOR, { icon: 'ShieldCheck', keywords: ['服务卡', '评价', '语音审核', 'moderation'] }),
      ],
    }),
    item('deposit', '保证金', FINANCE, {
      icon: 'Vault',
      keywords: ['押金', '赔付', 'deposit'],
      children: [
        item('deposit', '保证金管理', FINANCE, { icon: 'Vault', keywords: ['档位', '退回', '设置'] }),
        item('depositLedger', '保证金流水', FINANCE, { icon: 'ScrollText', keywords: ['明细', 'ledger'] }),
      ],
    }),
  ] },
  { label: '资金', items: [
    item('fund-reviews', '资金双人复核', FINANCE, { icon: 'ShieldCheck', keywords: ['大额', '审核', '双人'] }),
    item('exports', '导出中心', ALL, { icon: 'Download', keywords: ['csv', '异步', '下载'] }),
    item('finance', '财务报表', FINANCE, { icon: 'BarChart3', keywords: ['报表', '导出', '对账', 'finance'] }),
    item('order-tips', '打赏流水', FINANCE, { icon: 'HeartHandshake', keywords: ['小费', 'tip'] }),
    item('withdrawals', '提现与打款', FINANCE, {
      icon: 'Wallet',
      keywords: ['批量打款', '回执', 'withdrawal'],
      children: [
        item('withdrawals', '提现处理', FINANCE, { icon: 'Wallet', keywords: ['打款', '审核', '二维码'] }),
        item('payout-batches', '打款批次', FINANCE, { icon: 'Layers', keywords: ['导出', '核销', '回执', 'batch'] }),
        item('withdrawal-rule', '提现规则', SUPER, { icon: 'SlidersHorizontal', keywords: ['手续费', '限额'] }),
        item('withdrawal-category', '提现分类', SUPER, { icon: 'Tags', keywords: ['渠道', '支付宝', '微信', '银行卡'] }),
      ],
    }),
    item('wallet-adjust', '钱包调账', FINANCE, { icon: 'ArrowLeftRight', keywords: ['余额', '补账', '扣款', 'adjust'] }),
    item('recharges', '支付与服务费', FINANCE, {
      icon: 'CreditCard',
      keywords: ['充值', '费率', '网关', '易支付'],
      children: [
        item('recharges', '支付记录', FINANCE, { icon: 'Receipt', keywords: ['充值记录', '补单', 'recharge'] }),
        item('payment', '支付设置', SUPER, { icon: 'CreditCard', keywords: ['易支付', '商户', 'gateway'] }),
        item('service-fee', '服务费设置', SUPER, { icon: 'Percent', keywords: ['抽成', '费率', 'fee'] }),
      ],
    }),
  ] },
  { label: '商品与系统', items: [
    item('products', '商品与营销', OPERATOR, {
      icon: 'ShoppingBag',
      keywords: ['sku', '优惠券', '游戏', '邀请'],
      children: [
        item('products', '商品管理', OPERATOR, { icon: 'ShoppingBag', keywords: ['分类', '上架', 'sku', 'product'] }),
        item('games', '游戏管理', OPERATOR, { icon: 'Gamepad2', keywords: ['专区', 'logo', 'game'] }),
        item('marketing', '营销管理', OPERATOR, { icon: 'TicketPercent', keywords: ['优惠券', '返利', '邀请', 'coupon'] }),
      ],
    }),
    item('audit', '审计日志', SUPER, { icon: 'FileSearch', keywords: ['操作记录', 'ip', 'diff', 'audit'] }),
    item('site', '系统设置', SUPER, {
      icon: 'Settings',
      keywords: ['品牌', 'cos', 'smtp', '备份'],
      children: [
        item('site', '站点管理', SUPER, { icon: 'Globe', keywords: ['名称', 'logo', '页脚', '验证码'] }),
        item('storage', '对象存储', SUPER, { icon: 'HardDrive', keywords: ['cos', '迁移', 'cdn', 'storage'] }),
        item('mail', '邮件设置', SUPER, { icon: 'Mail', keywords: ['smtp', '邮箱', 'mail'] }),
        item('sounds', '通知音频', SUPER, { icon: 'Volume2', keywords: ['提示音', '音效', 'sound'] }),
        item('backup', '数据库备份', SUPER, { icon: 'DatabaseBackup', keywords: ['容灾', '快照', '恢复', 'backup'] }),
      ],
    }),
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

export function flattenAdminModules(groups) {
  const entries = []
  for (const group of groups || []) {
    for (const entry of group.items || []) {
      if (entry.children?.length) {
        for (const child of entry.children) {
          entries.push({
            key: child.key,
            label: child.label,
            parentLabel: entry.label,
            groupLabel: group.label,
            icon: child.icon || entry.icon || 'CircleDot',
            keywords: [...(entry.keywords || []), ...(child.keywords || [])],
          })
        }
      } else {
        entries.push({
          key: entry.key,
          label: entry.label,
          parentLabel: '',
          groupLabel: group.label,
          icon: entry.icon || 'CircleDot',
          keywords: entry.keywords || [],
        })
      }
    }
  }
  return entries
}
