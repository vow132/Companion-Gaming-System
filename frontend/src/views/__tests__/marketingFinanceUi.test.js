import { readFileSync } from 'node:fs'

import { compileScript, compileTemplate, parse } from '@vue/compiler-sfc'
import { describe, expect, it } from 'vitest'

function read(path) {
  return readFileSync(new URL(path, import.meta.url), 'utf8')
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
    expect(src.BossCheckoutView).toMatch(/shortfall = computed\(\(\) => Math\.max\(0, Math\.round\(\(payable\.value - balance\.value\)/)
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
    expect(src.OrderHallView).toMatch(/myCommission\.value\?\.enabled && order\.service_fee_source === 'GLOBAL'/)
    expect(src.OrderHallView).toMatch(/到手约/)
  })

  it('财务报表可导出 CSV，管理台分组并注册新 tab', () => {
    expect(src.AdminFinanceReports).toMatch(/format: 'csv'/)
    expect(src.AdminFinanceReports).toMatch(/responseType: 'blob'/)
    const admin = read('../AdminView.vue')
    expect(admin).toMatch(/<AdminFinanceReports v-else-if="activeTab === 'finance'" \/>/)
    expect(admin).toMatch(/<AdminMarketing v-else-if="activeTab === 'marketing'" \/>/)
    expect(admin).toMatch(/class="tab-group" role="group" aria-label="资金"/)
    expect(admin).toMatch(/'products', 'boosterApplications'/)
  })

  it('注册页带上邀请码', () => {
    const register = read('../RegisterView.vue')
    expect(register).toMatch(/route\.query\.invite/)
    expect(register).toMatch(/inviteCode: inviteCode\.value/)
    const auth = read('../../stores/auth.js')
    expect(auth).toMatch(/if \(inviteCode\) payload\.invite_code = String\(inviteCode\)\.trim\(\)/)
  })
})
