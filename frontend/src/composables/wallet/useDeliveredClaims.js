import { computed } from 'vue'
import { getClaimSettlementMeta } from '@/utils/order'

/** Delivered claims and their review/settlement pagination. */
export function useDeliveredClaims(context) {
  const { ordersStore, authStore } = context

  // 交付后的订单按审核与自动结算拆分，避免把已审核记录继续显示为待审核。
  const reviewClaims = computed(() => ordersStore.myClaims)

  const pendingReviewClaims = computed(() => reviewClaims.value.filter((claim) => getClaimSettlementMeta(claim, context.now.value).isPendingReview))

  const pendingSettlementClaims = computed(() => reviewClaims.value.filter((claim) => getClaimSettlementMeta(claim, context.now.value).isPendingSettlement))

  const reviewLoading = computed(() => ordersStore.myClaimsLoading)

  const reviewPagination = computed(() => ordersStore.myClaimsPagination)

  async function fetchReviewClaims(page = 1) {
    if (!authStore.isBooster) return
    // 待审核/待结算共用 DELIVERED 列表；服务端分页，翻页展示全部而不是只看到前 20 条
    await ordersStore.fetchMyClaims('DELIVERED', page, 20)
  }

  function handleReviewPage(page) {
    if (page < 1 || page > reviewPagination.value.pages || page === reviewPagination.value.page) return
    fetchReviewClaims(page)
  }

  return {
    reviewClaims,
    pendingReviewClaims,
    pendingSettlementClaims,
    reviewLoading,
    reviewPagination,
    fetchReviewClaims,
    handleReviewPage
  }
}
