import { computed, ref } from 'vue'
import api from '@/utils/api'

/** Review target selection, loading, edits and submission. */
export function useOrderReviews(context) {
  const { ordersStore, props } = context

  const reviews = ref([])

  let reviewsLoadSeq = 0

  const reviewForm = ref({ rating: 5, content: '' })

  const editingReview = ref(false)

  const reviewTargets = computed(() => {
    if (!context.order.value || !context.currentUser.value) return []
    if (!context.isOwner.value) {
      return (context.myClaim.value?.status === 'SETTLED' || (!context.myClaim.value && context.order.value.status === 'COMPLETED' && context.isAssignedBooster.value))
        ? [{ id: context.order.value.user_id, name: '老板' }] : []
    }
    const claims = ordersStore.claims.filter(c => Number(c.order_id) === Number(context.order.value.id))
    if (claims.length) return claims.filter(c => c.status === 'SETTLED').map(c => ({ id: c.booster_id, name: context.claimBoosterName(c) }))
    return context.order.value.status === 'COMPLETED' && context.order.value.booster_id ? [{ id: context.order.value.booster_id, name: '接单打手' }] : []
  })

  const remainingReviewTargets = computed(() => reviewTargets.value.filter(target =>
    !reviews.value.some(r => r.reviewer_id === context.currentUser.value?.id && r.target_id === target.id)))

  async function fetchReviews(orderId = context.order.value?.id, loadSeq = context.detailLoadSeq) {
    if (!orderId || (context.order.value?.status !== 'COMPLETED' && !context.order.value?.settled_count && context.myClaim.value?.status !== 'SETTLED')) {
      if (loadSeq === context.detailLoadSeq && String(props.id) === String(orderId)) {
        reviews.value = []
      }
      return { success: true, skipped: true }
    }

    const requestSeq = ++reviewsLoadSeq
    try {
      const resp = await api.get(`/orders/${orderId}/reviews`)
      if (requestSeq !== reviewsLoadSeq || loadSeq !== context.detailLoadSeq || String(props.id) !== String(orderId)) {
        return { success: true, stale: true }
      }
      reviews.value = resp.data.items || []
      return { success: true }
    } catch {
      if (requestSeq !== reviewsLoadSeq || loadSeq !== context.detailLoadSeq || String(props.id) !== String(orderId)) {
        return { success: false, stale: true }
      }
      reviews.value = []
      return { success: false }
    }
  }

  function resetReviewForm() {
    editingReview.value = false
    reviewForm.value = { rating: 5, content: '' }
  }

  function startEditReview(review) {
    reviewForm.value = { target_id: review.target_id, rating: review.rating, content: review.content || '' }
    editingReview.value = true
  }

  async function submitReview() {
    context.errorMessage.value = ''
    context.successMessage.value = ''
    const isEditing = editingReview.value

    try {
      if (isEditing) {
        await api.put(`/orders/${context.order.value.id}/reviews`, reviewForm.value)
      } else {
        const targetId = Number(reviewForm.value.target_id || remainingReviewTargets.value[0]?.id)
        if (!remainingReviewTargets.value.some(t => t.id === targetId)) throw new Error('请选择评价对象')
        await api.post(`/orders/${context.order.value.id}/reviews`, { ...reviewForm.value, target_id: targetId })
      }
      resetReviewForm()
      context.successMessage.value = isEditing ? '评价更新了' : context.isAssignedBooster.value ? '评价已提交' : '谢谢，你的反馈会帮助更多人找到靠谱的代练'
      await fetchReviews()
    } catch (err) {
      context.errorMessage.value = err.message || '评价失败'
    }
  }

  return {
    reviews,
    get reviewsLoadSeq() { return reviewsLoadSeq },
    set reviewsLoadSeq(value) { reviewsLoadSeq = value },
    reviewForm,
    editingReview,
    reviewTargets,
    remainingReviewTargets,
    fetchReviews,
    resetReviewForm,
    startEditReview,
    submitReview
  }
}
