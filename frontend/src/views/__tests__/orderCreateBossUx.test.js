import { readFileSync } from 'node:fs'

import { compileScript, compileTemplate, parse } from '@vue/compiler-sfc'
import { describe, expect, it } from 'vitest'
import { ref } from 'vue'
import { useOrderQuoteSummary } from '@/composables/orderCreate/useOrderQuoteSummary'

const source = readFileSync(new URL('../OrderCreate.vue', import.meta.url), 'utf8')

function orderQuote({ balance = 20, admin = false } = {}) {
  const walletBalance = ref(balance)
  const quote = useOrderQuoteSummary({
    formData: ref({ price: '10.00', max_claims: 3 }),
    claimMode: ref('public'),
    isAdminPublisher: ref(admin),
    walletBalance,
    individualServiceFeeEnabled: ref(false),
    globalServiceFeeRate: ref(0),
  })
  return { quote, walletBalance }
}

function slice(startMarker, endMarker) {
  const start = source.indexOf(startMarker)
  expect(start, `missing ${startMarker}`).toBeGreaterThan(-1)
  const end = source.indexOf(endMarker, start + startMarker.length)
  expect(end, `missing ${endMarker}`).toBeGreaterThan(start)
  return source.slice(start, end)
}

describe('发单页（老板视角）', () => {
  it('compiles script and template without errors', () => {
    const { descriptor, errors } = parse(source, { filename: 'OrderCreate.vue' })
    expect(errors).toEqual([])
    const script = compileScript(descriptor, { id: 'OrderCreate' })
    const template = compileTemplate({
      source: descriptor.template.content,
      filename: 'OrderCreate.vue',
      id: 'OrderCreate',
      compilerOptions: { bindingMetadata: script.bindings },
    })
    expect(template.errors).toEqual([])
  })

  it('blocks publishing when the balance cannot cover 单价 × 人数, and links to recharge', () => {
    const canPublish = slice('const canPublish = computed', 'function handleGameChange')
    expect(canPublish).toMatch(/formData\.value\.boss_contact\.trim\(\)/)
    expect(canPublish).toMatch(/balanceShortfall\.value === 0/)
    const { quote, walletBalance } = orderQuote()
    expect(quote.escrowTotal.value).toBe(30)
    expect(quote.balanceShortfall.value).toBe(10)
    walletBalance.value = 30
    expect(quote.balanceShortfall.value).toBe(0)
    expect(source).toMatch(/name: 'wallet', query: \{ recharge: '1', amount: Math\.ceil\(balanceShortfall\) \}/)
    // 去充值回来刷新余额
    expect(source).toMatch(/window\.addEventListener\('focus', loadBalance\)/)
    expect(source).toMatch(/window\.removeEventListener\('focus', loadBalance\)/)
  })

  it.each([
    { balance: null, admin: false, reason: 'the balance is unavailable' },
    { balance: 0, admin: true, reason: 'an administrator publishes without escrow' },
  ])('does not block publishing when $reason', ({ balance, admin }) => {
    const { quote } = orderQuote({ balance, admin })
    expect(quote.escrowTotal.value).toBe(30)
    expect(quote.balanceShortfall.value).toBe(0)
  })

  it('tells the user exactly what is missing instead of a generic error', () => {
    const missing = slice('const missingItems = computed', '// 老板ID记在本机')
    for (const item of ['选择游戏', '填写标题', '填写价格', '选择指定达人', '填写老板ID']) {
      expect(missing).toContain(item)
    }
    expect(source).toContain('还差：{{ missingItems.join(\'、\') }}')
  })

  it('remembers the boss ID per account and only after a successful publish', () => {
    expect(source).toMatch(/saveOrderMemory\(authStore\.user\?\.id/)
    expect(source).toContain('OrderMemoryControls')
    const publish = slice('async function publishOrder(', '\nwatch(')
    const createdIndex = publish.indexOf('createdOrderId.value = result.data.id')
    const saveIndex = publish.indexOf('saveBossContact(bossContact)')
    expect(saveIndex).toBeGreaterThan(createdIndex)
    // 重建/续单带原单的老板ID，不用记忆值覆盖
    expect(source).toMatch(/if \(!wantsRecycle && !formData\.value\.boss_contact\)/)
  })

  it('keeps advanced options collapsed but opens them when one of them is invalid', () => {
    expect(source).toMatch(/const advancedOpen = ref\(false\)/)
    const publish = slice('async function publishOrder(', '\nwatch(')
    expect(publish).toMatch(/炸单赔偿金需为大于 0 的金额'\s*advancedOpen\.value = true/)
    expect(publish).toMatch(/errorMessage\.value = payoutDelay\.error\s*advancedOpen\.value = true/)
    expect(publish).toMatch(/服务费费率需为 0-100 之间的数值'\s*advancedOpen\.value = true/)
    expect(source).toMatch(/v-show="advancedOpen" id="create-advanced"/)
  })

  it('appends picked images, previews them and frees preview URLs', () => {
    const pick = slice('function onPickFiles(event)', 'function removeAttachment(')
    expect(pick).toMatch(/formData\.value\.attachments = \[\.\.\.current, \.\.\.accepted\]/)
    expect(pick).toMatch(/maxAttachmentCount - current\.length/)
    expect(source).toMatch(/URL\.revokeObjectURL/)
    expect(source).toMatch(/<SignedImage v-else :raw-url="item\.url"/)
  })

  it('sends bosses to the new order, workbench users back to their order list', () => {
    expect(source).toMatch(/await router\.push\(inBossShell\.value\s*\? \{ name: 'order-detail', params: \{ id: result\.data\.id \} \}\s*: \{ name: 'orders' \}\)/)
    // 与 App.vue 包老板端外壳的判断一致
    expect(source).toMatch(/const inBossShell = computed\(\(\) => !authStore\.isBooster && !authStore\.isAdmin\)/)
  })

  it('uses the boss-side word 达人 instead of 打手 in user-facing copy', () => {
    const template = source.slice(source.indexOf('<template>'), source.indexOf('<style'))
    expect(template).not.toMatch(/打手/)
  })
})
