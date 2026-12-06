import { describe, expect, it } from 'vitest'
import { publisherPaidAmount } from '@/utils/publisherPaidAmount'

describe('老板订单实付按服务端流水金额显示', () => {
  it('取消券单名额后保留服务器已扣除退款的实付，不二次减券', () => {
    expect(publisherPaidAmount({ price: '100', coupon_discount: '20', publisher_paid_amount: '90.00' })).toBe(90)
    expect(publisherPaidAmount({ publisher_paid_amount: '0.00' })).toBe(0)
  })
  it('历史单或非法财务流水金额显示未知，不猜测金额', () => {
    expect(publisherPaidAmount({ price: '100', coupon_discount: '20' })).toBeNull()
    expect(publisherPaidAmount({ publisher_paid_amount: 'invalid' })).toBeNull()
  })
})
