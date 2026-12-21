import { ref } from 'vue'
import { describe, expect, it } from 'vitest'
import { useOrderQuoteSummary } from '../useOrderQuoteSummary'

function setup() {
  const context = { formData: ref({ price: '10.01', max_claims: 3, service_fee_enabled: false, service_fee_rate: '', notes: '',
    payout_delay_days: '', payout_delay_hours: '', require_delivery_image: true }), claimMode: ref('public'),
    isAdminPublisher: ref(false), walletBalance: ref(20), individualServiceFeeEnabled: ref(false), globalServiceFeeRate: ref(10) }
  return { ...context, quote: useOrderQuoteSummary(context) }
}

describe('publishing quote summary', () => {
  it('keeps cents exact and applies the coupon to funded escrow', () => {
    const { quote } = setup()
    quote.coupon.value = { discount: 2 }
    expect(quote.escrowTotal.value).toBe(30.03)
    expect(quote.payableTotal.value).toBe(28.03)
    expect(quote.balanceShortfall.value).toBe(8.03)
    expect(quote.talentNet.value).toBe(9.01)
  })
  it('uses one slot for designated orders, caps subsidies, and handles admin quotes', () => {
    const { quote, claimMode, isAdminPublisher } = setup()
    claimMode.value = 'designated'
    quote.coupon.value = { discount: 100 }
    expect(quote.effectiveClaims.value).toBe(1)
    expect(quote.payableTotal.value).toBe(0)
    isAdminPublisher.value = true
    expect(quote.payableTotal.value).toBe(10.01)
    expect(quote.balanceShortfall.value).toBe(0)
  })
  it('uses global fees by default and describes missing versus zero arrival times', () => {
    const { quote, formData, individualServiceFeeEnabled } = setup()
    expect(quote.advancedSummary.value).toContain('3 天到账')
    expect(quote.effectiveFeeRate.value).toBe(10)
    individualServiceFeeEnabled.value = true
    expect(quote.effectiveFeeRate.value).toBe(0)
    formData.value.payout_delay_days = 0
    formData.value.payout_delay_hours = 0
    expect(quote.advancedSummary.value).toContain('到账时效不能为 0')
    formData.value.price = 'not a price'
    expect(quote.unitPrice.value).toBe(0)
  })
})
