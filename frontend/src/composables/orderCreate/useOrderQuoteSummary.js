import { computed, ref } from 'vue'
import { DEFAULT_PAYOUT_DELAY_DAYS, formatFeeRate, serviceFeeBreakdown } from '@/utils/display'

/** Quote, cash shortfall and the summary of optional publishing fields. */
export function useOrderQuoteSummary({ formData, claimMode, isAdminPublisher, walletBalance, individualServiceFeeEnabled, globalServiceFeeRate }) {
  const unitPrice = computed(() => {
    const price = Number(formData.value.price)
    return Number.isFinite(price) && price > 0 ? price : 0
  })
  const effectiveClaims = computed(() => claimMode.value === 'designated' ? 1 : Math.max(1, Math.trunc(Number(formData.value.max_claims) || 1)))
  const escrowTotal = computed(() => Math.round(unitPrice.value * effectiveClaims.value * 100) / 100)
  const coupon = ref(null)
  const couponReady = ref(false)
  const couponRevision = ref(0)
  const couponDiscount = computed(() => isAdminPublisher.value ? 0 : Math.min(Number(coupon.value?.discount || 0), escrowTotal.value))
  const payableTotal = computed(() => Math.max(0, Math.round((escrowTotal.value - couponDiscount.value) * 100) / 100))
  const balanceShortfall = computed(() => isAdminPublisher.value || walletBalance.value == null ? 0 : Math.max(0, Math.round((payableTotal.value - walletBalance.value) * 100) / 100))
  const effectiveFeeRate = computed(() => {
    if (!individualServiceFeeEnabled.value) return globalServiceFeeRate.value
    if (!formData.value.service_fee_enabled) return 0
    const typed = Number(formData.value.service_fee_rate)
    return formData.value.service_fee_rate === '' || formData.value.service_fee_rate == null || !Number.isFinite(typed) ? globalServiceFeeRate.value : typed
  })
  const talentNet = computed(() => unitPrice.value > 0 && effectiveFeeRate.value > 0 ? serviceFeeBreakdown(unitPrice.value, effectiveFeeRate.value).net : null)
  const advancedSummary = computed(() => {
    const fields = formData.value
    const parts = []
    const days = Number(fields.payout_delay_days)
    const hours = Number(fields.payout_delay_hours)
    const unset = (fields.payout_delay_days === '' || fields.payout_delay_days == null) && (fields.payout_delay_hours === '' || fields.payout_delay_hours == null)
    if (unset) parts.push(`${DEFAULT_PAYOUT_DELAY_DAYS} 天到账`)
    else {
      const text = `${days > 0 ? `${days}天` : ''}${hours > 0 ? `${hours}小时` : ''}`
      parts.push(text ? `${text}到账` : '到账时效不能为 0')
    }
    parts.push(fields.require_delivery_image ? '结单需截图' : '结单不强制截图')
    const compensation = Number(fields.compensation_amount)
    parts.push(fields.compensation_enabled && compensation > 0 ? `炸单赔偿 ¥${compensation}` : '无炸单赔偿')
    if (effectiveFeeRate.value > 0) parts.push(`服务费 ${formatFeeRate(effectiveFeeRate.value)}`)
    if ((fields.notes || '').trim()) parts.push('有备注')
    return parts.join(' · ')
  })
  return { unitPrice, effectiveClaims, escrowTotal, coupon, couponReady, couponRevision, couponDiscount, payableTotal, balanceShortfall, effectiveFeeRate, talentNet, advancedSummary }
}
