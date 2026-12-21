import { describe, expect, it } from 'vitest'
import { reorderTarget } from '../reorderTarget'

describe('reorderTarget', () => {
  it('preserves product, sku, designated booster and source in current checkout', () => {
    expect(reorderTarget({ id: 12, product_id: 3, sku_id: 4, designated_booster_id: 5 }).to).toEqual({
      name: 'boss-checkout', params: { id: 3 }, query: { source_order_id: '12', sku: '4', booster: '5' },
    })
  })
  it('preserves the service and source, and reports removed products', () => {
    expect(reorderTarget({ id: 12, service_id: 8 }).to).toEqual({
      name: 'service-detail', params: { id: 8 }, query: { source_order_id: '12' },
    })
    expect(reorderTarget({ id: 12, order_source: 'PRODUCT' }).error).toContain('重新选择')
  })
  it('guides custom publishers without permission to the application', () => {
    expect(reorderTarget({ id: 12 }, { canPublish: false }).to).toEqual({ name: 'publish-permission' })
    expect(reorderTarget({ id: 12 }).to).toEqual({ path: '/orders/create', query: { recycle: '12', mode: 'repeat' } })
  })
})
