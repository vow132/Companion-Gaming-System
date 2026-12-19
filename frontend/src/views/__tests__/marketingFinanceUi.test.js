import { readPageContractSource } from "../../test/pageContractSource.js"
import { readFileSync } from 'node:fs'

import { compileScript, compileTemplate, parse } from '@vue/compiler-sfc'
import { describe, expect, it } from 'vitest'
import { adminModuleGroups, resolveAdminTab } from '@/components/admin/adminModules'

function read(path) {
  return readPageContractSource(new URL(path, import.meta.url))
}

const files = {
  BossCouponsView: '../boss/BossCouponsView.vue',
  BossInviteView: '../boss/BossInviteView.vue',
  BossCheckoutView: '../boss/BossCheckoutView.vue',
  CouponPicker: '../../components/boss/CouponPicker.vue',
  AdminFinanceReports: '../../components/admin/AdminFinanceReports.vue',
  AdminMarketing: '../../components/admin/AdminMarketing.vue',
  AdminServiceFeeSettings: '../../components/admin/AdminServiceFeeSettings.vue',
  BoosterIncomePanel: '../../components/wallet/BoosterIncomePanel.vue',
  OrderHallView: '../OrderHallView.vue',
  OrderCreate: '../OrderCreate.vue',
}
const src = Object.fromEntries(Object.entries(files).map(([k, v]) => [k, read(v)]))

describe('营销 / 分成 / 财务报表页面', () => {
  for (const [name, source] of Object.entries(src)) {
    it(`${name} compiles`, () => {
      const { descriptor, errors } = parse(source, { filename: `${name}.vue` })
      expect(errors).toEqual([])
      const script = compileScript(descriptor, { id: name })
      const template = compileTemplate({
        source: descriptor.template.content,
        filename: `${name}.vue`,
        id: name,
        compilerOptions: { bindingMetadata: script.bindings },
      })
      expect(template.errors).toEqual([])
    })
  }

  it('结算页和发单页都按「实付 = 托管总额 - 优惠」校验余额并提交 coupon_id', () => {
    expect(src.BossCheckoutView).toMatch(/<CouponPicker :key="couponRevision" v-model="coupon" scope="PRODUCT" :total="total" @ready="couponReady = \$event" \/>/)
    expect(src.BossCheckoutView).toContain('Math.round((payable.value - balance.value) * 100)')
    expect(src.BossCheckoutView).toMatch(/coupon_id: coupon\.value\?\.id \|\| undefined/)
    expect(src.OrderCreate).toMatch(/<CouponPicker [^>]*scope="CUSTOM" [^>]*@ready="couponReady = \$event"/)
    expect(src.OrderCreate).toMatch(/Math\.round\(\(payableTotal\.value - walletBalance\.value\) \* 100\)/)
    expect(src.OrderCreate).toMatch(/payload\.coupon_id = coupon\.value\.id/)
  })

  it('选券组件：自动选最优、手动不使用后不再自动选、金额变化重新拉取', () => {
    expect(src.CouponPicker).toMatch(/\/marketing\/checkout-coupons/)
    expect(src.CouponPicker).toMatch(/!optedOut\.value && usable\.value\.length/)
    expect(src.CouponPicker).toMatch(/watch\(\(\) => \[props\.total, props\.scope\]/)
  })

  it('打手大厅按自己的档位费率显示到手金额（仅全局费率订单）', () => {
    expect(src.OrderHallView).toMatch(/api\.get\('\/me\/commission'\)/)
    expect(src.OrderHallView).toContain('boosterFeeBreakdown(order, myCommission.value)')
    expect(src.OrderHallView).toContain('每人预计到手')
  })

  it('财务报表可导出 CSV，管理台分组并注册新 tab', () => {
    expect(src.AdminFinanceReports).toMatch(/format: 'csv'/)
    expect(src.AdminFinanceReports).toMatch(/responseType: 'blob'/)
    const admin = read('../AdminView.vue')
    const sidebar = read('../../components/admin/AdminSidebar.vue')
    expect(admin).toMatch(/<AdminFinanceReports v-else-if="activeTab === 'finance'" \/>/)
    expect(admin).toMatch(/<AdminMarketing v-else-if="activeTab === 'marketing'" \/>/)
    const groups = adminModuleGroups(true)
    expect(groups.find(group => group.label === '资金').items.flatMap(item => item.children || [item]))
      .toContainEqual(expect.objectContaining({ key: 'finance', label: '财务报表', roles: expect.arrayContaining(['FINANCE']) }))
    expect(resolveAdminTab('products', groups)).toBe('products')
    expect(resolveAdminTab('boosterApplications', groups)).toBe('boosterApplications')
    expect(admin).toMatch(/<optgroup v-for="group in visibleGroups"/)
    expect(sidebar).toMatch(/role="group"/)
    expect(sidebar).toMatch(/:aria-label="group\.label"/)
    expect(admin).toMatch(/router\.push\(\{ name: 'admin', query: \{ tab \} \}\)/)
  })

  it('注册页带上邀请码', () => {
    const register = read('../RegisterView.vue')
    expect(register).toMatch(/route\.query\.invite/)
    expect(register).toMatch(/inviteCode: inviteCode\.value/)
    const auth = read('../../stores/auth.js')
    expect(auth).toMatch(/if \(inviteCode\) payload\.invite_code = String\(inviteCode\)\.trim\(\)/)
  })
})
