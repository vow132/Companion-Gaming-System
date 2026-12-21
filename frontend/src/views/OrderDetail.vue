<script setup>
import { safeNote } from '@/utils/safeHtml'
import { reorderTarget } from '@/utils/reorderTarget'
import { AlertTriangle, Clock, Search } from 'lucide-vue-next'


import Lightbox from '@/components/Lightbox.vue'
import AfterSaleStatusModal from '@/components/AfterSaleStatusModal.vue'
import BlacklistConfirmModal from '@/components/BlacklistConfirmModal.vue'
import ChatFloatingWindow from '@/components/chat/ChatFloatingWindow.vue'
import OrderDeliverModal from '@/components/OrderDeliverModal.vue'
import OrderReviewsPanel from '@/components/order/OrderReviewsPanel.vue'
import OrderTipsPanel from '@/components/order/OrderTipsPanel.vue'
import OrderTimeline from '@/components/OrderTimeline.vue'
import SignedImage from '@/components/SignedImage.vue'








import { formatDateTime, formatMoneyFixed, formatOrderPrice, formatPayoutDelay, formatPrice, formatSettlementDelay } from '@/utils/display'
import { getClaimSettlementMeta } from '@/utils/order'


const props = defineProps({
  id: {
    type: [String, Number],
    required: true,
  },
})

function buyAgain() {
  const target = reorderTarget(order.value, { canPublish: authStore.canPublish })
  if (target.error) errorMessage.value = target.error
  else router.push(target.to)
}

import { useOrderDetailPage } from '@/composables/orderDetail/useOrderDetailPage'

const {
  router,
  authStore,
  chatStore,
  ordersStore,
  afterSalesStore,
  blacklistStore,
  siteStore,
  canPublish,
  canAccept,
  publishApplyEnabled,
  errorMessage,
  successMessage,
  actionLoading,
  detailLoadSeq,
  order,
  detailLoading,
  detailGone,
  detailError,
  currentUser,
  isBooster,
  isOwner,
  isAssignedBooster,
  isAdmin,
  canManageFunds,
  statusMeta,
  viewRole,
  humanStatusLabel,
  humanStatusSubtitle,
  isPending,
  detailStats,
  isLocked,
  isDelivered,
  isBoostOrder,
  heroStyle,
  deadlineRemaining,
  isDeadlineOverdue,
  myClaim,
  isClaimDelivered,
  bossContactCopied,
  copyBossContact,
  orderCancelPending,
  myClaimCancelPending,
  viewCancelPending,
  heroStatusClass,
  heroStatusLabel,
  hasClaimed,
  claimSubject,
  compactSummary,
  claimPreflightLoading,
  claimFailShouldReload,
  showClaimModal,
  showClaimFailModal,
  claimFailNeedsRecharge,
  showDailyLimitModal,
  dailyLimitInfo,
  claimCaptchaId,
  claimCaptchaCode,
  claimCaptchaImage,
  claimCaptchaLoading,
  claimCaptchaError,
  claimCaptchaSeq,
  claimCaptchaRequired,
  claimCaptchaReady,
  refreshAcceptCaptcha,
  clearClaimCaptcha,
  handleRefreshCaptchaClick,
  goRechargeFromFail,
  rejectingDesignation,
  rejectDesignation,
  hasDesignatedBooster,
  isDesignatedBooster,
  designatedBoosterName,
  designationLabel,
  acceptBlocked,
  acceptBlockedReason,
  acceptWindowPending,
  canAcceptOrder,
  now,
  claimCountdownTimer,
  acceptGateOverrideUntil,
  acceptGateOverrideSeconds,
  acceptWaitMeta,
  acceptWaitSeconds,
  acceptRequiredWait,
  acceptWaitState,
  claimButtonLabel,
  claimConfirmLabel,
  openClaimModal,
  closeClaimFailModal,
  closeClaimModal,
  parseAcceptWaitSeconds,
  isUnavailableAcceptError,
  parseDailyLimitInfo,
  closeDailyLimitModal,
  handleConfirmClaim,
  orderLightboxVisible,
  orderLightboxIndex,
  deliveryLightboxVisible,
  deliveryLightboxIndex,
  claimPreview,
  claimPreviewIndex,
  claimPreviewVisible,
  openClaimPreview,
  deliveryAttachments,
  deliveryNoteText,
  orderAttachments,
  myClaimAttachmentsCount,
  attachmentUrl,
  attachmentName,
  openOrderLightbox,
  openDeliveryLightbox,
  ownerClaims,
  pendingReviewCount,
  pendingSettlementCount,
  showPayoutModal,
  payoutForm,
  payoutSubmitting,
  showRejectionModal,
  rejectionForm,
  rejectionSubmitting,
  rejectionError,
  claimBoosterName,
  payoutDelayIsDefault,
  myCommission,
  serviceFeeView,
  openPayoutModal,
  submitPayout,
  openRejectionModal,
  submitRejection,
  loadClaims,
  showBlacklistConfirm,
  blacklistTarget,
  canBlacklistOrderBooster,
  openBlacklistConfirm,
  openBlacklistConfirmForOrderBooster,
  onBlacklistBlocked,
  confirmSuccess,
  showDeliverModal,
  showDisputeModal,
  disputeForm,
  deletingDeliveryAttachmentIndex,
  canDeliver,
  openDeliverModal,
  onDeliverSuccess,
  handleDeleteDeliveryAttachment,
  handleConfirm,
  disputeClaims,
  handleDispute,
  submitDispute,
  cancelRequestModalOpen,
  cancelRequestSubmitting,
  cancelRequestError,
  cancelRequestForm,
  decisionSubmittingId,
  decisionError,
  rejectDraft,
  activeClaims,
  myNegotiableClaim,
  cancelRequests,
  isCancelRequestPending,
  isCancelRequestRejected,
  cancelRequestRejectedOutcome,
  cancelRequestRole,
  myPendingCancelRequest,
  requestableClaims,
  myRequestableClaim,
  canInitiateCancelRequest,
  canSeeCancelNegotiation,
  CANCEL_REQUEST_STATUS_META,
  cancelRequestStatusMeta,
  cancelRequestRoleLabel,
  isPublisherCancelRequest,
  cancelRequestForClaim,
  claimRowStatusMeta,
  cancelRequestClaim,
  cancelRequestMaxAmount,
  openCancelRequestModal,
  submitCancelRequest,
  startRejectCancelRequest,
  cancelRejectDraft,
  decideCancelRequest,
  loadCancelRequests,
  chatLoading,
  chatFloatingOpen,
  chatFloatingConversationId,
  chatError,
  chatTargetUserId,
  orderChatConversation,
  canStartChat,
  orderChatUnread,
  resolveChatFailureText,
  handleStartConversation,
  closeChatFloating,
  expandChatFloating,
  handleContactAdmin,
  showAfterSaleAssist,
  showAfterSaleModal,
  onAfterSaleAccepted,
  afterSaleApproved,
  otherAfterSaleEligible,
  showAfterSaleStatusModal,
  returnToOrderList,
  goToAfterSaleApply,
  refreshAfterSaleGate,
  onAfterSaleWithdrawn,
  reviews,
  reviewsLoadSeq,
  reviewForm,
  editingReview,
  reviewTargets,
  remainingReviewTargets,
  fetchReviews,
  resetReviewForm,
  startEditReview,
  submitReview,
  loadDetail,
  handleDetailVisibility,
  rebuildOrder,
  repeatOrder,
  handleCancel
} = useOrderDetailPage(props)
</script>

<template>
  <div class="page-shell od-page space-y-6">
    <div v-if="detailLoading" class="space-y-6" aria-busy="true">
      <div class="skeleton h-44 !rounded-panel"></div>
      <div class="grid gap-6 xl:grid-cols-[1.02fr_0.98fr]">
        <div class="skeleton h-72 !rounded-card"></div>
        <div class="skeleton h-72 !rounded-card"></div>
      </div>
      <!-- 加载期间移动端固定底栏：真实操作栏在下面的 order 分支里，loading 时
           会被一起卸载，手机上就只剩一片（几乎不可见的）骨架屏、没有任何可点
           元素。这里补一条常驻返回底栏，弱网上至少能退回去。 -->
      <div
        class="fixed inset-x-0 z-30 border-t border-line-1 bg-surface p-3 xl:hidden"
        style="bottom: calc(56px + env(safe-area-inset-bottom))"
      >
        <button type="button" class="btn-secondary w-full py-3" @click="returnToOrderList">
          返回列表
        </button>
      </div>
    </div>

    <template v-else-if="order">
      <div v-if="errorMessage" class="message-error">{{ errorMessage }}</div>
      <div v-if="successMessage" class="message-success">{{ successMessage }}</div>
      <p v-if="order.source_order_id" class="info-tile text-sm text-ink-2">续单来源：<RouterLink :to="`/orders/${order.source_order_id}`" class="text-primary underline">原订单 #{{ order.source_order_id }}</RouterLink></p>

      <section class="hero-panel p-6 sm:p-8 lg:p-10" :style="heroStyle">
        <div class="relative z-10 flex flex-col gap-6 lg:flex-row lg:items-end lg:justify-between">
          <div class="min-w-0 space-y-3">
            <div class="flex flex-wrap items-center gap-3">
              <span class="tag">{{ order.game_name }}</span>
              <span :class="heroStatusClass">{{ heroStatusLabel }}</span>
            </div>
            <p v-if="humanStatusSubtitle" class="mt-1 text-sm text-ink-2">{{ humanStatusSubtitle }}</p>
            <h1 class="section-title break-words">{{ order.title || order.game_name || '代练订单' }}</h1>
            <p v-if="order.intro || compactSummary()" class="break-words text-sm text-ink-2">{{ order.intro || compactSummary() }}</p>
          </div>

          <!-- 统计卡：只显示已填写参数（未填不占位），移动端不再纵向堆叠占屏 -->
          <div class="grid grid-cols-2 gap-3 sm:gap-4">
            <article v-for="item in detailStats" :key="item.label" class="stat-card flex h-16 items-center gap-3 overflow-hidden sm:h-[4.5rem] sm:gap-4">
              <div class="flex h-10 w-10 shrink-0 items-center justify-center rounded-tile border border-line-1 bg-primary-soft text-base font-semibold text-primary sm:h-11 sm:w-11 sm:text-lg">{{ item.icon }}</div>
              <div class="min-w-0 flex-1"><p class="text-xs uppercase tracking-[0.12em] text-ink-3">{{ item.label }}</p><p class="mt-1.5 truncate text-sm font-medium tabular-nums text-ink-1 sm:mt-2" :class="item.valueClass">{{ item.value }}</p></div>
            </article>
          </div>
        </div>
      </section>

            <OrderTimeline :order="order" />

      <section class="surface-card od-key p-6 sm:p-8">
        <h2 class="text-lg font-semibold text-ink-1">关键信息</h2>
        <div class="od-key__grid mt-4">
          <div v-if="!serviceFeeView?.free" class="od-key__item od-key__item--price">
            <p class="info-tile__label">{{ Number(order.max_claims) > 1 ? '每人订单金额' : '订单金额' }}</p>
            <p class="od-key__price">{{ formatOrderPrice(order) }}</p>
          </div>
          <div v-if="serviceFeeView?.fee != null && !serviceFeeView.free" class="od-key__item">
            <p class="info-tile__label">服务费 {{ serviceFeeView.rate }}</p>
            <p class="info-tile__value tabular-nums text-warning">-{{ formatMoneyFixed(serviceFeeView.fee) }}</p>
          </div>
          <div v-if="serviceFeeView" class="od-key__item">
            <p class="info-tile__label">{{ serviceFeeView.label }}<template v-if="serviceFeeView.free"> · 免服务费</template></p>
            <p v-if="serviceFeeView.net != null" class="od-key__price">{{ formatMoneyFixed(serviceFeeView.net) }}</p>
            <router-link v-else-if="serviceFeeView.settled" :to="{ name: 'wallet' }" class="text-sm text-primary underline">{{ serviceFeeView.hint }}</router-link>
            <p v-else class="text-sm text-ink-2">{{ serviceFeeView.hint }}</p>
          </div>
          <div v-if="order.server" class="od-key__item">
            <p class="info-tile__label">区服</p>
            <p class="info-tile__value break-words">{{ order.server }}</p>
          </div>
          <div v-if="order.deadline" class="od-key__item">
            <p class="info-tile__label">截止</p>
            <p class="od-key__deadline" :class="isDeadlineOverdue ? 'text-danger' : 'text-ink-1'">{{ deadlineRemaining }} &middot; {{ formatDateTime(order.deadline) }}</p>
            <p v-if="isDeadlineOverdue" class="mt-1 text-xs font-semibold text-danger">已截止，请尽快处理</p>
          </div>
          <div v-if="order.compensation_amount" class="od-key__item">
            <p class="info-tile__label">炸单赔偿金</p>
            <p class="info-tile__value tabular-nums text-warning">{{ formatPrice(order.compensation_amount) }}</p>
          </div>
          <!-- 到账时效：发布时没填也照样展示默认 3 天（不能 v-if 隐藏，
               否则用户看到的是"这个订单没有到账时间"——老板 2026-10-18 反馈）。 -->
          <div class="od-key__item">
            <p class="info-tile__label">到账时效</p>
            <p class="info-tile__value">
              {{ formatPayoutDelay(order) }}<span v-if="payoutDelayIsDefault(order)" class="text-ink-3">（默认）</span>
            </p>
          </div>
          <!-- 接单方式：公开单可照常显示；指定单明确说明仅该指定用户可见可接 -->
          <div class="od-key__item">
            <p class="info-tile__label">接单方式</p>
            <p v-if="!hasDesignatedBooster" class="info-tile__value">公开接单</p>
            <template v-else>
              <p class="info-tile__value">
                <span class="tag !bg-primary-soft !text-primary">{{ designationLabel }}</span>
              </p>
              <p class="mt-1 text-xs font-semibold text-primary">仅该指定用户可见和可接</p>
            </template>
          </div>
          <div v-if="order.require_delivery_image" class="od-key__item">
            <p class="info-tile__label">结单要求</p>
            <p class="info-tile__value font-semibold text-warning">必须上传完成截图</p>
          </div>
          <div class="od-key__item">
            <p class="info-tile__label">订单号</p>
            <p class="info-tile__value tabular-nums">#{{ order.id }}</p>
          </div>
        </div>

        <!-- 老板ID：接单后（my_claim 存在）才可见，打手据此加老板好友 -->
        <div class="mt-4 info-tile min-w-0" :class="myClaim ? '!border-primary/40' : ''">
          <p class="info-tile__label">老板ID</p>
          <div v-if="order.boss_contact" class="flex flex-wrap items-center gap-3">
            <p class="info-tile__value break-all font-semibold text-ink-1">{{ order.boss_contact }}</p>
            <button
              v-if="myClaim"
              type="button"
              class="btn-secondary shrink-0 !min-h-[32px] !px-3 !py-1 text-xs"
              @click="copyBossContact"
            >{{ bossContactCopied ? '已复制 ✓' : '复制' }}</button>
          </div>
          <p v-else-if="myClaim" class="info-tile__value text-ink-3">发布人未填写老板ID</p>
          <p v-else-if="isOwner" class="info-tile__value text-ink-3">未填写老板ID（打手接单后看不到）</p>
          <p v-else class="info-tile__value text-ink-3">接单后可见，用于添加老板好友</p>
          <p v-if="myClaim && order.boss_contact" class="mt-1 text-xs text-ink-3">接单后请尽快添加老板好友沟通进度</p>
        </div>

        <div v-if="myClaim && (order.game_account || order.game_password)" class="mt-4 info-tile">
          <p class="info-tile__label">游戏登录信息</p>
          <p v-if="order.game_account" class="break-all">账号 {{ order.game_account }}</p>
          <details v-if="order.game_password">
            <summary class="cursor-pointer">显示游戏密码</summary>
            <p class="break-all">{{ order.game_password }}</p>
          </details>
        </div>

        <div v-if="order.description_raw || order.notes || order.user?.username || order.booster" class="mt-6 grid gap-4 sm:grid-cols-2">
          <div v-if="order.description_raw" class="info-tile min-w-0">
            <p class="info-tile__label">需求</p>
            <p class="info-tile__value break-words">{{ order.description_raw }}</p>
          </div>
          <div v-if="order.notes" class="info-tile min-w-0">
            <p class="info-tile__label">备注</p>
            <!-- 备注支持HTML（与公告同一套后端清洗）：老数据纯文本已转义，新数据保留排版 -->
            <div class="info-tile__value rich-note break-words" v-html="safeNote(order.notes)"></div>
          </div>
          <div v-if="order.user?.username" class="info-tile min-w-0">
            <p class="info-tile__label">用户</p>
            <p class="info-tile__value break-words">{{ order.user.username }}</p>
          </div>
          <div v-if="order.booster" class="info-tile min-w-0">
            <p class="info-tile__label">打手</p>
            <div class="info-tile__value flex flex-wrap items-center gap-3 break-words">
              <router-link
                :to="{ name: 'booster-profile', params: { id: order.booster_id } }"
                class="text-primary underline-offset-4 hover:underline"
              >{{ order.booster.username }}</router-link>
              <!-- 快捷拉黑从「我的派单」列表移到订单概要的打手行：发单人在这里就能操作 -->
              <button
                v-if="canBlacklistOrderBooster"
                type="button"
                class="btn-secondary shrink-0 !min-h-[32px] !px-3 !py-1 text-xs"
                :disabled="blacklistStore.isBlocked(order.booster_id)"
                @click.stop="openBlacklistConfirmForOrderBooster"
              >{{ blacklistStore.isBlocked(order.booster_id) ? '已拉黑' : '拉黑' }}</button>
            </div>
          </div>
        </div>
      </section>

      <!-- 取消协商：双方直接同意/拒绝，无管理员介入；按名额维度处理 -->
      <section v-if="canSeeCancelNegotiation" class="surface-card p-6 sm:p-8">
        <div class="flex flex-wrap items-center justify-between gap-3">
          <h2 class="text-lg font-semibold text-ink-1">取消协商</h2>
          <button
            v-if="canInitiateCancelRequest"
            type="button"
            class="btn-secondary !px-4 !py-2"
            :disabled="actionLoading"
            @click="openCancelRequestModal"
          >
            申请取消
          </button>
        </div>
        <p class="mt-1 text-xs text-ink-3">
          双方直接协商：发起方填原因与金额，另一方同意或拒绝。同意后只结束该名额；拒绝后订单与名额状态不变，可修改后重提。
        </p>

        <div v-if="ordersStore.cancelRequestsLoading" class="mt-4 space-y-2" aria-busy="true">
          <div class="skeleton-line h-12 w-full"></div>
        </div>
        <template v-else>
          <div v-for="request in cancelRequests" :key="request.id" class="mt-4 stat-card">
            <div class="flex flex-wrap items-center gap-2">
              <span :class="cancelRequestStatusMeta(request).tagClass">{{ cancelRequestStatusMeta(request).label }}</span>
              <span class="text-sm font-semibold text-ink-1">{{ request.requester_name || `用户 #${request.requester_id}` }}</span>
              <span class="text-xs text-ink-3">{{ cancelRequestRoleLabel(request) }} → {{ request.recipient_name || `用户 #${request.recipient_id}` }}</span>
              <span class="text-xs text-ink-3">· 名额 #{{ request.claim_id }}</span>
            </div>
            <p class="mt-2 text-sm text-ink-2">原因：{{ request.reason }}</p>
            <p class="mt-1 text-sm text-ink-2">
              <template v-if="isPublisherCancelRequest(request)">发单员提议从该打手处扣除赔偿（冻结赔付→余额→保证金）：</template>
              <template v-else>打手愿意从自己处赔偿发单员（冻结赔付→余额→保证金）：</template>
              <span class="font-semibold tabular-nums text-price">{{ formatPrice(request.compensation_amount) }}</span>
            </p>
            <p class="mt-1 text-xs text-ink-3">
              发起于 {{ formatDateTime(request.created_at) }}<template v-if="request.resolved_at"> · 处理于 {{ formatDateTime(request.resolved_at) }}</template>
            </p>
            <p v-if="request.decision_reason" class="mt-1 text-xs text-ink-2">处理意见：{{ request.decision_reason }}</p>
            <!-- 结果文案：拒绝要说清是谁拒绝的，避免只看到一个「已拒绝」标签 -->
            <p v-if="isCancelRequestRejected(request)" class="mt-1 text-sm font-semibold text-danger">
              {{ cancelRequestRejectedOutcome(request) }}，可修改后重新发起。
            </p>

            <!-- 收件方：同意 / 拒绝（拒绝理由选填） -->
            <div v-if="isCancelRequestPending(request) && cancelRequestRole(request) === 'recipient'" class="mt-3 flex flex-wrap items-center gap-2">
              <button
                type="button"
                class="btn-primary !px-4 !py-2"
                :disabled="decisionSubmittingId === request.id"
                @click="decideCancelRequest(request, 'approve')"
              >
                {{ decisionSubmittingId === request.id ? '处理中…' : '同意取消' }}
              </button>
              <button
                type="button"
                class="btn-secondary !px-4 !py-2"
                :disabled="decisionSubmittingId === request.id"
                @click="startRejectCancelRequest(request)"
              >
                拒绝
              </button>
            </div>
            <div v-if="rejectDraft.requestId === request.id" class="mt-2">
              <label class="label" :for="`reject-reason-${request.id}`">拒绝理由（选填）</label>
              <textarea
                :id="`reject-reason-${request.id}`"
                v-model="rejectDraft.reason"
                rows="2"
                maxlength="500"
                class="input resize-none"
                placeholder="可选，告诉对方为什么拒绝"
              ></textarea>
              <div class="mt-2 flex gap-2">
                <button
                  type="button"
                  class="btn-danger !px-4 !py-2"
                  :disabled="decisionSubmittingId === request.id"
                  @click="decideCancelRequest(request, 'reject')"
                >
                  确认拒绝
                </button>
                <button type="button" class="btn-ghost !px-4 !py-2" @click="cancelRejectDraft">再想想</button>
              </div>
            </div>
            <!-- 发起方：等待对方处理 -->
            <p v-if="isCancelRequestPending(request) && cancelRequestRole(request) === 'requester'" class="mt-2 text-xs font-semibold text-warning">
              已发起，等待对方处理…
            </p>
            <p v-if="decisionError && cancelRequestRole(request) === 'recipient'" class="mt-2 text-sm text-danger">{{ decisionError }}</p>
          </div>
          <p v-if="!cancelRequests.length" class="mt-4 text-sm text-ink-3">暂无取消协商记录。</p>
        </template>
      </section>

      <!-- 发布人审核区：打手提交汇报后由发布人审核打款（管理员也可在派单台处理） -->
      <section v-if="isOwner && ownerClaims.length" class="surface-card p-6 sm:p-8">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <h2 class="text-lg font-semibold text-ink-1">接单名单</h2>
          <div class="flex flex-wrap items-center justify-end gap-2 text-xs font-semibold">
            <span v-if="pendingReviewCount" class="rounded-full bg-warning/15 px-3 py-1 text-warning">{{ pendingReviewCount }} 条待审核</span>
            <span v-if="pendingSettlementCount" class="rounded-full bg-info/15 px-3 py-1 text-info">{{ pendingSettlementCount }} 条待自动结算</span>
          </div>
        </div>
        <p class="mt-1 text-xs text-ink-3">未审核的汇报可点「通过审核」；审核通过后按结算时间自动结算。</p>
        <div class="mt-4 space-y-3">
          <div v-for="claim in ownerClaims" :key="claim.id" class="info-tile flex flex-wrap items-center justify-between gap-3">
            <div class="min-w-0">
              <p class="truncate text-sm font-medium text-ink-1">
                {{ claimBoosterName(claim) }}
                <span v-if="claim.is_first" class="ml-1 text-xs font-semibold text-primary">首抢</span>
              </p>
              <p v-if="claim.dispute_pending" class="text-sm text-warning">平台介入中 · {{ claim.dispute_reason }}</p>
              <p v-else-if="claim.dispute_resolution" class="text-sm text-ink-2">平台处理结果 · {{ claim.dispute_resolution }}</p>
              <!-- 取消协商待处理摘要：这名额正在谈取消时，一眼看出谁在等谁 -->
              <p
                v-if="cancelRequestForClaim(claim.id)"
                class="mt-0.5 text-xs font-semibold"
                :class="isCancelRequestPending(cancelRequestForClaim(claim.id)) ? 'text-warning' : 'text-ink-2'"
              >
                取消协商{{ cancelRequestStatusMeta(cancelRequestForClaim(claim.id)).label }}<template v-if="isCancelRequestPending(cancelRequestForClaim(claim.id))">：{{ cancelRequestRole(cancelRequestForClaim(claim.id)) === 'recipient' ? '待你处理' : '等待对方处理' }}</template>
              </p>
              <p class="mt-0.5 text-xs text-ink-3">接单时间：{{ formatDateTime(claim.created_at) }}</p>
              <p v-if="claim.delivered_at" class="mt-1 text-xs text-ink-3">提交时间：{{ formatDateTime(claim.delivered_at) }}</p>
              <p v-if="claim.delivery_rejection_reason" class="mt-1 whitespace-pre-wrap break-words text-xs leading-5 text-danger">驳回原因：{{ claim.delivery_rejection_reason }}</p>
              <p v-if="claim.status !== 'CLAIMED'" class="mt-1 whitespace-pre-wrap break-words text-xs leading-5 text-ink-2">汇报：{{ claim.delivery_note || '未填写文字汇报' }}</p>
              <div v-if="claim.status !== 'CLAIMED' && claim.delivery_attachments?.length" class="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-4">
                <button v-for="(image, index) in claim.delivery_attachments" :key="image.url" type="button" class="overflow-hidden rounded-tile border border-line-1" @click="openClaimPreview(claim, index)">
                  <SignedImage :raw-url="image.url" :alt="image.name || '交付截图'" class="h-28 w-full object-cover" />
                  <span class="block px-2 py-1 text-xs text-primary">查看原图 {{ index + 1 }}</span>
                </button>
              </div>
              <p v-else-if="claim.status !== 'CLAIMED'" class="mt-2 text-xs text-ink-3">未提交交付截图</p>
            </div>
            <div class="flex shrink-0 items-center gap-3">
              <button v-if="isOwner && claim.booster_id" type="button" class="btn-secondary" :disabled="chatLoading" @click="handleStartConversation(claim.booster_id)">联系{{ claimBoosterName(claim) }}</button>
              <!-- 发单人可直接从接单名单拉黑该打手（只影响后续接单，不追溯本单） -->
              <button
                v-if="claim.booster_id"
                type="button"
                class="btn-secondary !min-h-[36px] !px-3"
                :disabled="blacklistStore.isBlocked(claim.booster_id)"
                @click.stop="openBlacklistConfirm(claim)"
              >
                {{ blacklistStore.isBlocked(claim.booster_id) ? '已拉黑' : '拉黑' }}
              </button>
              <div class="text-right">
                <span :class="claimRowStatusMeta(claim).tagClass">
                  {{ claimRowStatusMeta(claim).label }}
                </span>
                <!-- 名额维度的取消协商状态徽标（待处理时主徽标已是「申请取消中」，不再重复） -->
                <span
                  v-if="cancelRequestForClaim(claim.id) && !isCancelRequestPending(cancelRequestForClaim(claim.id))"
                  :class="[cancelRequestStatusMeta(cancelRequestForClaim(claim.id)).tagClass, 'ml-1']"
                >
                  取消协商·{{ cancelRequestStatusMeta(cancelRequestForClaim(claim.id)).label }}
                </span>
                <p v-if="claim.approved_at && claim.settlement_due_at" class="mt-1 text-xs text-ink-3">
                  {{ formatDateTime(claim.settlement_due_at) }} 入账
                  <span v-if="claim.settle_hours_snapshot != null">（{{ formatSettlementDelay(claim.settle_hours_snapshot) }}）</span>
                </p>
              </div>
              <div v-if="canManageFunds && claim.status === 'DELIVERED' && !claim.approved_at" class="flex shrink-0 gap-2">
                <button type="button" class="btn-secondary !min-h-[36px] !px-3" @click="openRejectionModal(claim)">驳回重传</button>
                <button type="button" class="btn-primary !min-h-[36px] !px-4" @click="openPayoutModal(claim)">通过审核</button>
              </div>
            </div>
          </div>
        </div>
      </section>

      <!-- 订单画廊：缩略图网格，点击进灯箱（管理/打手皆可查看） -->
      <section v-if="orderAttachments.length" class="surface-card p-6 sm:p-8">
        <h2 class="text-lg font-semibold text-ink-1">订单画廊</h2>
        <div class="mt-4 grid grid-cols-3 gap-3 sm:grid-cols-5">
          <button
            v-for="(att, idx) in orderAttachments"
            :key="attachmentUrl(att) + idx"
            type="button"
            class="group relative overflow-hidden rounded-tile border border-line-1 bg-surface-2"
            @click="openOrderLightbox(idx)"
          >
            <SignedImage :raw-url="attachmentUrl(att)" :alt="attachmentName(att) || '订单图片'" class="h-24 w-full object-cover transition group-hover:opacity-90" />
          </button>
        </div>
      </section>

      <p v-if="!isOwner && myClaim?.status === 'CLAIMED' && myClaim.delivery_rejection_reason" class="message-warning text-sm leading-6">
        交付已被驳回：{{ myClaim.delivery_rejection_reason }}。请重新上传正确的交付截图后再提交。
      </p>

      <section v-if="isClaimDelivered && (deliveryNoteText || deliveryAttachments.length)" class="surface-card p-6 sm:p-8">
        <h2 class="text-lg font-semibold text-ink-1">结束汇报</h2>
        <p v-if="deliveryNoteText" class="mt-3 break-words text-sm leading-6 text-ink-2">{{ deliveryNoteText }}</p>
        <p v-else class="mt-3 text-sm text-ink-3">未填写文字汇报</p>
        <div v-if="deliveryAttachments.length" class="mt-4 grid grid-cols-3 gap-3 sm:grid-cols-5">
          <button
            v-for="(att, idx) in deliveryAttachments"
            :key="att.url + idx"
            type="button"
            class="group relative overflow-hidden rounded-tile border border-line-1 bg-surface-2"
            @click="openDeliveryLightbox(idx)"
          >
            <SignedImage :raw-url="att.url" :alt="att.name || '结束汇报截图'" class="h-24 w-full object-cover transition group-hover:opacity-90" />
          </button>
        </div>
        <p v-if="myClaim?.status === 'DELIVERED' && !isOwner" class="message-info mt-4 text-xs leading-6">
          <template v-if="myClaim.approved_at">
            订单发布人已审核通过。<span v-if="myClaim.settlement_due_at">预计 {{ formatDateTime(myClaim.settlement_due_at) }} 自动入账<span v-if="myClaim.settle_hours_snapshot === 0">（立即）</span>。</span>
          </template>
          <template v-else>
            已提交结束汇报，等待订单发布人通过审核，通过后报酬会计入余额。
          </template>
        </p>
        <p v-if="isDelivered && isOwner" class="message-warning mt-4 text-xs leading-6">
          打手已提交结单，请核实汇报与结果。如有问题可申请平台介入。
        </p>
      </section>

      <div class="grid gap-6 xl:grid-cols-[1.02fr_0.98fr] xl:items-start">
        <section class="space-y-6">
          <article class="surface-card p-6 sm:p-8">
            <details>
            <summary class="cursor-pointer text-lg font-semibold text-ink-1">服务与售后说明</summary>
            <p v-if="isLocked && isBoostOrder && isOwner" class="message-warning mt-4 text-xs leading-6">
              打手正在进行你的订单，请耐心等待，有疑问可随时联系打手。
            </p>
            <p class="mt-4 text-sm leading-6 text-ink-2">如有疑问可联系对方沟通，或对进行中/待确认订单申请平台介入。</p>
            </details>
            <button
              v-if="canStartChat"
              class="btn-secondary mt-4 w-full py-2.5"
              :disabled="chatLoading"
              @click="handleStartConversation"
            >
              {{ chatLoading ? '打开中...' : (isOwner ? '联系打手' : '联系老板') }}
            </button>
            <p v-if="chatError" class="message-error mt-2 text-xs">{{ chatError }}</p>
          </article>
        </section>

        <aside class="od-ops surface-card p-6 sm:p-8 xl:sticky xl:top-28">
          <div class="od-ops__head flex items-center justify-between gap-4">
            <h2 class="text-lg font-semibold text-ink-1">操作</h2>
            <span class="chat-status-pill shrink-0">{{ statusMeta.label }}</span>
          </div>

          <!-- 桌面竖排；<xl 压缩为单行操作栏：返回列表 | 联系 | 主操作 -->
          <div class="od-ops__body mt-6 flex flex-col gap-3">
            <!-- 被发单人拉黑：订单仍可查看，但接单入口不可用（服务端 403 兜底） -->
            <p
              v-if="isBooster && !isOwner && acceptBlocked"
              class="message-warning od-ops__notice text-xs leading-6"
            >
              {{ acceptBlockedReason }}
              <span class="mt-1 block font-normal text-ink-2">订单仍可查看，已接订单不受影响。</span>
            </p>

            <button v-if="isBooster && order.status === 'PENDING' && Number(order.designated_booster_id) === Number(currentUser?.id) && Number(order.claimed_count || 0) === 0" type="button" class="btn-secondary w-full" :disabled="rejectingDesignation" @click="rejectDesignation">{{ rejectingDesignation ? '正在拒单…' : '拒绝此指定单' }}</button>
            <p v-if="order.order_source === 'SERVICE' && order.status === 'PENDING'" class="message-info text-sm">等待指定达人确认接单，30分钟内未确认会自动退款。</p>
            <!-- 抢单等待状态仅影响展示，按钮禁用条件仍由剩余秒数和服务端共同决定。
                 pending（等待时间未计算）不能被当成「无需等待」。 -->
            <div
              v-if="isBooster && canAccept && canAcceptOrder"
              :class="[acceptWaitState === 'waiting' ? 'message-warning' : 'message-info', 'od-ops__notice', 'text-xs leading-6']"
            >
              <template v-if="acceptWaitState === 'waiting'">
                接单等待中：<template v-if="acceptRequiredWait > 0">配置等待 {{ acceptRequiredWait }} 秒，</template>当前还剩 {{ acceptWaitSeconds }} 秒，倒计时结束后即可接单。
              </template>
              <template v-else-if="acceptWaitState === 'ready'">
                接单等待已结束：配置等待 {{ acceptRequiredWait }} 秒，当前可立即接单。
              </template>
              <template v-else-if="acceptWaitState === 'pending'">
                正在获取接单等待时间…
              </template>
              <template v-else>
                接单无需等待：当前可立即接单。
              </template>
            </div>

            <!-- 接单权限未开通：不展示可点的接单按钮，后端 403 仍是最终兜底 -->
            <p
              v-if="isBooster && !canAccept && (canAcceptOrder || (order.status === 'PENDING' && !isOwner && hasClaimed))"
              class="message-warning od-ops__notice text-xs leading-6"
            >
              接单权限未开通，请联系管理员开通后刷新页面。
            </p>

            <button
              v-if="isBooster && canAccept && (canAcceptOrder || (order.status === 'PENDING' && !isOwner && hasClaimed))"
              class="od-ops__primary btn-primary w-full py-3"
              :disabled="actionLoading || claimPreflightLoading || hasClaimed || acceptWaitSeconds > 0 || acceptWindowPending || detailLoading || acceptBlocked"
              @click="openClaimModal"
            >
              {{ claimButtonLabel }}
            </button>

            <button
              v-if="isBooster && order.status === 'LOCKED' && hasClaimed && !isAssignedBooster && !myClaim"
              type="button"
              class="od-ops__chip btn-secondary w-full py-3"
              disabled
            >
              已接手订单 · 排队中
            </button>

            <button
              v-if="canDeliver"
              class="od-ops__primary btn-success w-full py-3"
              :disabled="actionLoading"
              @click="openDeliverModal"
            >
              提交结单
            </button>

            <button
              v-if="myClaim?.status === 'DELIVERED'"
              type="button"
              class="od-ops__chip btn-secondary w-full py-3"
              disabled
            >
              {{ getClaimSettlementMeta(myClaim, now).label }}
            </button>

            <button
              v-if="!myClaim && isAssignedBooster && order.status === 'DELIVERED'"
              type="button"
              class="od-ops__chip btn-secondary w-full py-3"
              disabled
            >
              已结束 · 待老板确认
            </button>

            <button
              v-if="canManageFunds && isOwner && order.status === 'DELIVERED'"
              class="od-ops__primary btn-success w-full py-3"
              :class="{ 'btn-confirm-success': confirmSuccess }"
              :disabled="actionLoading"
              @click="handleConfirm"
            >
              确认完成
            </button>

            <!-- 申请取消（原协商取消）：双方直接谈，无管理员介入；名额/我方名额在弹窗里选 -->
            <button
              v-if="canInitiateCancelRequest"
              class="od-ops__chip btn-danger w-full py-3"
              :disabled="actionLoading"
              @click="openCancelRequestModal"
            >
              申请取消
            </button>

            <!-- 申请平台介入：原「发起争议」，老板 2026-10-05 要求改中性样式与名称 -->
            <button
              v-if="disputeClaims.length && ['LOCKED', 'DELIVERED'].includes(order.status)"
              class="od-ops__chip btn-secondary w-full py-3"
              :disabled="actionLoading"
              @click="handleDispute"
            >
              申请平台介入
            </button>

            <!-- 售后兜底：暂时联系不上发单人时，打开售后弹窗（同意退款 / 联系平台协助）。
                 文案不带「联系平台协助」：点击后是开面板而非直接起会话，避免误导 -->
            <button
              v-if="showAfterSaleAssist"
              type="button"
              class="od-ops__chip btn-secondary w-full py-3"
              @click="showAfterSaleModal = true"
            >
              售后处理中·查看详情
            </button>

            <!-- 有待处理的取消协同时，提示进详情区处理（同意/拒绝） -->
            <span
              v-if="myPendingCancelRequest"
              class="tag !bg-warning-soft !text-warning"
            >
              取消协商{{ cancelRequestRole(myPendingCancelRequest) === 'recipient' ? '待你处理' : '进行中' }}
            </span>

            <button
              v-if="isOwner && order.status === 'PENDING'"
              class="od-ops__primary btn-danger w-full py-3"
              :disabled="actionLoading"
              @click="handleCancel"
            >
              取消订单
            </button>

            <button v-if="isOwner && ['COMPLETED', 'CANCELLED'].includes(order.status)" type="button" class="od-ops__chip btn-secondary" @click="showAfterSaleStatusModal = true">查看售后记录</button>
            <button v-if="isOwner && order.status === 'COMPLETED'" type="button" class="od-ops__chip btn-secondary" @click="buyAgain">再来一单</button>
            <!-- 售后（原「我的派单」列表卡片迁入，老板 2026-10-18 要求放到「重建订单」
                 上方）：老板对已完成或已取消单可发起；进行中售后改开状态弹窗（可查看案情
                 并撤回），此时保持可点、只降不透明度——禁用就没法撤诉了；
                 已裁定通过（一单一裁）时禁用，避免填完表单才被后端 400 拒。 -->
            <button
              v-if="isOwner && (order.status === 'COMPLETED' || order.status === 'CANCELLED')"
              type="button"
              class="od-ops__chip btn-danger w-full py-3"
              :class="order.after_sale_pending ? 'opacity-60' : ''"
              :disabled="afterSaleApproved"
              @click="order.after_sale_pending ? (showAfterSaleStatusModal = true) : goToAfterSaleApply(order.id)"
            >
              {{ afterSaleApproved ? '售后已处理' : (order.after_sale_pending ? '售后处理中' : '售后') }}
            </button>

            <button v-if="isOwner && order.after_sale_pending && otherAfterSaleEligible" type="button" class="od-ops__chip btn-secondary" @click="goToAfterSaleApply(order.id)">为其他打手申请售后</button>

            <!-- 重建 / 续单：老板要求所有订单都可操作（不限状态，打手交全部单/
                 进行中单争议无回应时先派再谈），带原单进创建页预填 -->
            <button
              v-if="isOwner && canPublish"
              class="od-ops__chip btn-secondary w-full py-3"
              @click="rebuildOrder(order.id)"
            >
              重建订单
            </button>

            <button
              v-if="isOwner && canPublish"
              class="od-ops__chip btn-secondary w-full py-3"
              @click="repeatOrder(order.id)"
            >
              续单
            </button>

            <!-- 无发单权限：隐藏重建/续单，改为申请引导，不留下跳 /orders/create 的入口 -->
            <router-link
              v-if="isOwner && !canPublish && publishApplyEnabled"
              :to="{ name: 'publish-permission' }"
              class="od-ops__chip btn-secondary w-full py-3 text-center"
            >
              申请发单权限
            </router-link>
            <p
              v-else-if="isOwner && !canPublish"
              class="message-warning od-ops__notice text-xs leading-6"
            >
              发单权限未开通，请联系管理员开通。
            </p>

            <!-- 争议状态：管理员跳转派单台，争议双方联系管理员 -->
            <template v-if="order.status === 'DISPUTED'">
              <p v-if="isAdmin" class="message-warning text-xs leading-6">
                该订单有争议，请前往派单台处理。
              </p>
              <button
                v-if="isAdmin"
                type="button"
                class="od-ops__primary btn-primary w-full py-3"
                @click="router.push({ name: 'admin-dispatch-detail', params: { id: order.id } })"
              >
                前往派单台处理
              </button>
              <button
                v-else-if="isOwner || isAssignedBooster"
                type="button"
                class="btn-secondary w-full py-3"
                :disabled="chatLoading"
                @click="handleContactAdmin()"
              >
                {{ chatLoading ? '打开中...' : '联系管理员' }}
              </button>
            </template>

            <button class="od-ops__back btn-secondary w-full py-3" @click="returnToOrderList">返回列表</button>
          </div>
        </aside>
      </div>

      <OrderTipsPanel v-if="currentUser" :order="order" :user="currentUser" />
      <OrderReviewsPanel v-if="order.status === 'COMPLETED' || reviewTargets.length" v-model:form="reviewForm" :reviews="reviews" :targets="remainingReviewTargets" :user-id="currentUser?.id" :is-owner="isOwner" :is-booster="isAssignedBooster" :editing="editingReview" @edit="startEditReview" @submit="submitReview" @cancel="resetReviewForm" />
    </template>

    <!-- 拉取 403/404：该订单对本用户已不可见（被其他打手接走/下架/名额满）。
         必须丢掉陈旧快照，明确引导回大厅，而不是留一个点了必失败的接手按钮。 -->
    <section v-else-if="detailGone" class="empty-state">
      <div class="empty-state__icon" aria-hidden="true"><Clock :size="22" class="text-ink-3" /></div>
      <h2 class="empty-state__title">该单已被接走或已下架</h2>
      <p class="empty-state__copy">这条订单刚刚被其他打手接走或已停止接单，看看大厅里的其他订单吧。</p>
      <button type="button" class="btn-secondary mt-4 !px-5 !py-2.5" @click="returnToOrderList">
        返回大厅
      </button>
    </section>

    <!-- 拉取失败（多为跨境链路抖动）不能笼统说「订单不存在」：订单还在，
         只是没拿到。给出真实原因和重试入口，避免老板以为订单被删了。 -->
    <section v-else-if="detailError" class="empty-state">
      <div class="empty-state__icon" aria-hidden="true"><AlertTriangle :size="22" class="text-warning" /></div>
      <h2 class="empty-state__title">订单加载失败</h2>
      <p class="empty-state__copy">{{ detailError }}</p>
      <button type="button" class="btn-secondary mt-4 !px-5 !py-2.5" @click="loadDetail(props.id)">
        重新加载
      </button>
    </section>

    <section v-else class="empty-state">
      <div class="empty-state__icon" aria-hidden="true"><Search :size="22" class="text-ink-3" /></div>
      <h2 class="empty-state__title">订单不存在</h2>
      <p class="empty-state__copy">这条订单可能已被删除，或没有访问权限。</p>
    </section>

    <!-- 弹窗/灯箱挂在页面根节点：loading 骨架屏切换会卸载子组件并丢弃其关闭事件 -->
    <template v-if="order">
      <BlacklistConfirmModal
        v-model="showBlacklistConfirm"
        :user-id="blacklistTarget?.userId"
        :username="blacklistTarget?.username || ''"
        @blocked="onBlacklistBlocked"
      />

      <OrderDeliverModal
        v-model="showDeliverModal"
        :order-id="order.id"
        :require-delivery-image="!!order?.require_delivery_image"
        :attached-count="myClaimAttachmentsCount"
        :existing-attachments="myClaim?.delivery_attachments || []"
        @success="onDeliverSuccess"
        @delete-existing="handleDeleteDeliveryAttachment"
      />

      <!-- 两步确认：详情页先弹「接手订单」，确认后订单进入进行中 -->
      <teleport to="body">
        <div v-if="showClaimModal" class="modal-scrim" @click.self="closeClaimModal">
          <div class="modal-card" role="dialog" aria-modal="true" aria-label="接手订单">
            <h3 class="text-lg font-semibold text-ink-1">接手订单</h3>
            <p class="mt-3 text-sm leading-6 text-ink-2">
              即将接手订单「{{ claimSubject }}」，报酬
              <span class="font-semibold tabular-nums text-price">{{ formatOrderPrice(order) }}</span>
              ，接手后开始进行，完成后点击「提交结单」提交汇报。
            </p>
            <!-- 接单验证码（样式与注册页一致）：点击图片刷新；拉取失败时
                 显示重试文案，确认按钮因缺少 captcha_id 保持禁用。 -->
            <div v-if="claimCaptchaRequired" class="mt-4 min-w-0">
              <label for="claim-captcha" class="label">验证码</label>
              <div class="flex min-w-0 items-stretch gap-3">
                <input
                  id="claim-captcha"
                  v-model="claimCaptchaCode"
                  type="text"
                  class="input min-w-0 flex-1"
                  placeholder="输入图中字符"
                  maxlength="6"
                  autocomplete="one-time-code"
                />
                <button
                  type="button"
                  title="点击刷新"
                  :disabled="claimCaptchaLoading"
                  class="flex h-11 w-28 shrink-0 items-center justify-center overflow-hidden rounded-field border border-line-1 bg-surface-2 text-xs text-ink-2 transition-opacity hover:opacity-80 disabled:opacity-60"
                  @click="handleRefreshCaptchaClick"
                >
                  <img
                    v-if="claimCaptchaImage"
                    :src="claimCaptchaImage"
                    alt="验证码"
                    title="点击刷新"
                    class="h-full w-full object-cover"
                  />
                  <span v-else>{{ claimCaptchaLoading ? '加载中…' : '点击重试' }}</span>
                </button>
              </div>
              <p v-if="claimCaptchaError" class="helper-text !text-danger">
                {{ claimCaptchaError }}
              </p>
            </div>
            <div class="mt-6 flex gap-3">
              <button type="button" class="btn-secondary flex-1" :disabled="actionLoading" @click="closeClaimModal">取消</button>
              <button type="button" class="btn-primary flex-1" :disabled="actionLoading || acceptWaitSeconds > 0 || !claimCaptchaReady" @click="handleConfirmClaim">
                {{ claimConfirmLabel }}
              </button>
            </div>
          </div>
        </div>
      </teleport>

      <!-- 接单失败中央强提醒：复用 modal-scrim/modal-card，顶部 errorMessage 同步保留 -->
      <teleport to="body">
        <div v-if="showClaimFailModal" class="modal-scrim" @click.self="closeClaimFailModal">
          <div class="modal-card" role="alertdialog" aria-modal="true" aria-label="接手失败">
            <h3 class="text-lg font-semibold text-ink-1">接手失败</h3>
            <p class="mt-3 text-sm leading-6 text-ink-2">{{ errorMessage || '接手失败，请稍后重试' }}</p>
            <p v-if="claimFailNeedsRecharge" class="mt-2 text-sm font-semibold leading-6 text-warning">
              【需钱包有 {{ formatPrice(order?.compensation_amount) }} 余额才可接手订单】
            </p>
            <div class="mt-6 flex gap-3">
              <button v-if="claimFailNeedsRecharge" type="button" class="btn-secondary flex-1" @click="closeClaimFailModal">知道了</button>
              <button v-if="claimFailNeedsRecharge" type="button" class="btn-primary flex-1" @click="goRechargeFromFail">去充值</button>
              <button v-else type="button" class="btn-primary flex-1" @click="closeClaimFailModal">知道了</button>
            </div>
          </div>
        </div>
      </teleport>

      <!-- 每日接单量达限：展示当前权益与用量，告知每日 12 点刷新 -->
      <teleport to="body">
        <div v-if="showDailyLimitModal" class="modal-scrim" @click.self="closeDailyLimitModal">
          <div class="modal-card" role="alertdialog" aria-modal="true" aria-label="接单量已达上限">
            <h3 class="text-lg font-semibold text-ink-1">今日接单量已达上限</h3>
            <p class="mt-3 text-sm leading-6 text-ink-2">
              您当前权益等级的每日接单量已用完，每日 0:00 刷新后即可继续接单。
            </p>
            <p class="mt-2 text-sm leading-6 text-ink-2">
              如需提升每日接单量，可前往
              <router-link :to="{ name: 'deposit' }" class="font-medium text-primary underline-offset-4 hover:underline">
                我的 → 保证金权益
              </router-link>
              查看并提升。
            </p>
            <dl class="mt-4 space-y-2 rounded-xl bg-surface-2 p-4 text-sm">
              <div class="flex items-center justify-between gap-3">
                <dt class="text-ink-2">你的权益</dt>
                <dd class="font-semibold text-ink-1">{{ dailyLimitInfo?.benefit }}</dd>
              </div>
              <div class="flex items-center justify-between gap-3">
                <dt class="text-ink-2">你的权益等级</dt>
                <dd class="font-semibold tabular-nums text-ink-1">第 {{ dailyLimitInfo?.level }} 档</dd>
              </div>
              <div class="flex items-center justify-between gap-3">
                <dt class="text-ink-2">你当前接单数</dt>
                <dd class="font-semibold tabular-nums text-ink-1">{{ dailyLimitInfo?.current }} 单</dd>
              </div>
              <div class="flex items-center justify-between gap-3">
                <dt class="text-ink-2">该权益等级最高可接单数</dt>
                <dd class="font-semibold tabular-nums text-ink-1">{{ dailyLimitInfo?.limit }} 单</dd>
              </div>
            </dl>
            <div class="mt-6 flex gap-3">
              <button type="button" class="btn-primary flex-1" @click="closeDailyLimitModal">知道了</button>
            </div>
          </div>
        </div>
      </teleport>

      <!-- 发布人审核通过弹窗（人人可发单模式：交付由发单用户自审） -->
      <teleport to="body">
        <div v-if="showPayoutModal" class="modal-scrim" @click.self="!payoutSubmitting && (showPayoutModal = false)">
          <div class="modal-card" role="dialog" aria-modal="true" aria-label="通过审核">
            <h3 class="text-lg font-semibold text-ink-1">通过审核</h3>
            <!-- 二次确认提醒：打款不可撤销，置顶固定提示，别让用户误点 -->
            <p v-if="payoutForm.loading || payoutForm.error" class="mt-3" role="status">{{ payoutForm.error || '正在核对该名额的结算金额…' }}</p>
            <p v-else class="message-warning mt-3 text-sm font-semibold leading-6">
              {{ payoutForm.delayedHours ? `审核通过后开始计时，预计 ${payoutForm.delayedHours} 小时后结算。` : '审核通过后立即结算到接单人钱包。' }}
            </p>
            <p class="mt-2 text-sm leading-6 text-ink-2">
              订单报酬
              <span class="font-semibold tabular-nums text-price">{{ formatOrderPrice(order) }}</span>
              <template v-if="Number(payoutForm.fee) > 0">
                ，服务费 {{ formatMoneyFixed(payoutForm.fee) }}
              </template>
            </p>
            <!-- 固定结账金额：不可调节（老板 2026-10-12 要求删掉可调字段） -->
            <div class="mt-4 rounded-tile border border-line-1 bg-surface-2 p-4">
              <p class="info-tile__label">固定到账金额</p>
              <p class="mt-1 text-2xl font-semibold tabular-nums text-price">
                {{ payoutForm.net != null ? formatMoneyFixed(payoutForm.net) : '—' }}
              </p>
              <p class="mt-2 text-xs leading-5 text-ink-2">
                最终入账金额以该名额结算流水为准。
              </p>
            </div>
            <div class="mt-6 flex gap-3">
              <button type="button" class="btn-secondary flex-1" :disabled="payoutSubmitting" @click="showPayoutModal = false">取消</button>
              <button type="button" class="btn-primary flex-1" :disabled="payoutSubmitting || payoutForm.net == null" @click="submitPayout">
                {{ payoutSubmitting ? '提交中…' : '确认通过审核' }}
              </button>
            </div>
          </div>
        </div>
      </teleport>

      <Lightbox :images="orderAttachments" :visible="orderLightboxVisible" :start-index="orderLightboxIndex" @close="orderLightboxVisible = false" />
      <Lightbox :images="claimPreview" :visible="claimPreviewVisible" :start-index="claimPreviewIndex" @close="claimPreviewVisible = false" />
      <Lightbox :images="deliveryAttachments" :visible="deliveryLightboxVisible" :start-index="deliveryLightboxIndex" @close="deliveryLightboxVisible = false" />
    </template>

    <teleport to="body">
      <div v-if="showRejectionModal" class="modal-scrim" @click.self="!rejectionSubmitting && (showRejectionModal = false)">
        <div class="modal-card" role="dialog" aria-modal="true" aria-label="驳回交付">
          <h3 class="text-lg font-semibold text-ink-1">驳回交付并要求重传</h3>
          <p class="mt-3 text-sm leading-6 text-ink-2">驳回后，本次交付截图会清除，打手可以重新上传并提交。请说明需要修改的内容。</p>
          <div class="mt-4">
            <label class="label" for="delivery-rejection-reason">驳回原因</label>
            <textarea id="delivery-rejection-reason" v-model="rejectionForm.reason" rows="3" maxlength="500" class="input resize-none" :disabled="rejectionSubmitting" placeholder="请填写至少 3 个字符"></textarea>
            <p class="mt-1 text-xs text-ink-3">{{ rejectionForm.reason.length }}/500</p>
            <p v-if="rejectionError" class="mt-2 text-sm text-danger">{{ rejectionError }}</p>
          </div>
          <div class="mt-6 flex gap-3">
            <button type="button" class="btn-secondary flex-1" :disabled="rejectionSubmitting" @click="showRejectionModal = false">取消</button>
            <button type="button" class="btn-danger flex-1" :disabled="rejectionSubmitting" @click="submitRejection">
              {{ rejectionSubmitting ? '提交中…' : '确认驳回并重传' }}
            </button>
          </div>
        </div>
      </div>
    </teleport>

    <!-- 争议 / 申请取消弹窗挂在 loading 分支之外：store 的全局 loading
     （disputeOrder 等）翻转时骨架屏不会卸载弹窗、丢掉关闭事件与错误状态。
     内容通过 Teleport 挂到 body，模板位置不影响视觉。 -->
    <teleport to="body">
      <div v-if="showDisputeModal" class="modal-scrim" @click.self="!actionLoading && (showDisputeModal = false)">
        <div class="modal-card" role="dialog" aria-modal="true" aria-label="申请平台介入">
          <h3 class="text-lg font-semibold text-ink-1">申请平台介入</h3>
          <p class="mt-3 text-sm leading-6 text-ink-2">
            提交后平台将介入处理，请简要说明情况（原因可选，最多 500 字）。
          </p>
          <div class="mt-4">
            <label v-if="isOwner" class="label">争议名额
              <select v-model.number="disputeForm.claim_id" class="input">
                <option v-for="claim in disputeClaims" :key="claim.id" :value="claim.id">{{ claimBoosterName(claim) }}</option>
              </select>
            </label>
            <label class="label" for="dispute-reason">争议原因（可选）</label>
            <textarea
              id="dispute-reason"
              v-model="disputeForm.reason"
              rows="3"
              maxlength="500"
              class="input resize-none"
              placeholder="例如：打手未按约定完成，沟通无果"
            ></textarea>
            <p class="mt-1 text-xs text-ink-3">{{ disputeForm.reason.length }}/500</p>
          </div>
          <div class="mt-6 flex gap-3">
            <button type="button" class="btn-secondary flex-1" :disabled="actionLoading" @click="showDisputeModal = false">取消</button>
            <button type="button" class="btn-danger flex-1" :disabled="actionLoading" @click="submitDispute">
              {{ actionLoading ? '提交中…' : '确认发起' }}
            </button>
          </div>
        </div>
      </div>
    </teleport>

    <!-- 取消协商发起弹窗：发单员选名额 / 打手用自己的名额，填原因 + 金额（默认 0） -->
    <teleport to="body">
      <div v-if="cancelRequestModalOpen" class="modal-scrim" @click.self="!cancelRequestSubmitting && (cancelRequestModalOpen = false)">
        <div class="modal-card" role="dialog" aria-modal="true" aria-label="申请取消">
          <h3 class="text-lg font-semibold text-ink-1">申请取消</h3>
          <p class="mt-3 text-sm leading-6 text-ink-2">
            双方直接协商，无需管理员介入：{{ isOwner ? '选择一位打手的名额' : '使用你自己的接单名额' }}，对方同意后仅该名额结束；{{ isOwner ? '约定金额从该打手处扣除（按冻结赔付→可用余额→保证金顺序），等额补偿到你的可用余额' : '约定金额从你处扣除（按冻结赔付→可用余额→保证金顺序），等额补偿给发单员' }}。拒绝后订单与名额状态不变，你可以修改后重提。
          </p>
          <div class="mt-4 space-y-4">
            <div v-if="isOwner">
              <label class="label" for="cancel-request-claim">接单名额</label>
              <select id="cancel-request-claim" v-model="cancelRequestForm.claim_id" class="input">
                <option v-for="claim in requestableClaims" :key="claim.id" :value="claim.id">
                  {{ claimBoosterName(claim) }}<template v-if="claim.booster_compensation_available != null">（可扣 {{ formatPrice(claim.booster_compensation_available) }}）</template>
                </option>
              </select>
              <p class="mt-1 text-xs text-ink-3">只列出可协商的名额（进行中且没有待处理的协商）；已在谈的名额要等对方处理，其他打手的名额不受影响。</p>
            </div>
            <div v-else>
              <label class="label">接单名额</label>
              <p class="input !bg-surface-2">你的名额 · {{ claimBoosterName(myNegotiableClaim) }}</p>
            </div>
            <div>
              <label class="label" for="cancel-request-reason">取消原因</label>
              <textarea
                id="cancel-request-reason"
                v-model="cancelRequestForm.reason"
                rows="3"
                maxlength="500"
                class="input resize-none"
                placeholder="请说明取消原因（至少 3 个字）"
              ></textarea>
              <p class="mt-1 text-xs text-ink-3">{{ cancelRequestForm.reason.length }}/500</p>
            </div>
            <div>
              <label class="label" for="cancel-request-amount">
                {{ isOwner ? '从该打手扣除赔偿' : '愿意赔偿发单员' }}（默认 0 = 不扣）
              </label>
              <input
                id="cancel-request-amount"
                v-model="cancelRequestForm.compensation_amount"
                type="number"
                min="0"
                step="0.01"
                :max="cancelRequestMaxAmount ?? undefined"
                class="input"
                placeholder="0"
              />
              <p class="mt-2 text-xs leading-5 text-ink-2">
                <template v-if="cancelRequestMaxAmount != null">
                  该打手当前可扣款项 {{ formatPrice(cancelRequestMaxAmount) }}（冻结赔付+可用余额+保证金），最高可扣该金额；等额补偿到发单员可用余额。
                </template>
                <template v-else>金额按冻结赔付→可用余额→保证金顺序从该打手处扣除，不足时对方会看到提示。</template>
              </p>
            </div>
            <p v-if="cancelRequestError" class="text-sm text-danger">{{ cancelRequestError }}</p>
          </div>
          <div class="mt-6 flex gap-3">
            <button type="button" class="btn-secondary flex-1" :disabled="cancelRequestSubmitting" @click="cancelRequestModalOpen = false">再想想</button>
            <button type="button" class="btn-primary flex-1" :disabled="cancelRequestSubmitting" @click="submitCancelRequest">
              {{ cancelRequestSubmitting ? '提交中…' : '发起协商' }}
            </button>
          </div>
        </div>
      </div>
    </teleport>

    <!-- 售后弹窗必须放在 v-if="order" 保护范围内：它们直接读 order.id，
         order 为 null（未加载完 / 拉取失败 / 订单不存在）时求值会抛
         「Cannot read properties of null (reading 'id')」，把整个模板的渲染
         打断 —— 表现为整页白屏，连「订单加载失败 / 重新加载」的兜底分支都
         显示不出来（老板 2026-10-18 报的线上白屏就是这个）。 -->
    <template v-if="order">
      <!-- 售后处理中（打手侧）：查看案情 / 同意退款（两步确认）/ 联系平台协助 -->
      <AfterSaleStatusModal
        v-model="showAfterSaleModal"
        :order-id="order.id"
        :viewer-role="'booster'"
        @accepted="onAfterSaleAccepted"
      />

      <!-- 售后处理中（老板侧，详情页操作卡「售后处理中」打开）：查看案情 / 撤回售后。
           与打手侧实例并存但互斥（owner 与 booster 不会同时成立），默认 viewerRole='boss'。 -->
      <AfterSaleStatusModal
        v-model="showAfterSaleStatusModal"
        :order-id="order.id"
        @withdrawn="onAfterSaleWithdrawn"
      />
    </template>

    <!-- 订单悬浮聊天窗：桌面为右侧非模态浮卡，手机为底部抽屉；关闭即卸载 ChatPanel。 -->
    <ChatFloatingWindow
      v-if="order"
      :open="chatFloatingOpen"
      :conversation-id="chatFloatingConversationId"
      :title="isOwner ? '联系打手' : '联系老板'"
      @close="closeChatFloating"
      @expand="expandChatFloating"
    />

    <!-- 订单悬浮入口：只对当前订单有明确聊天对象的人显示，避免把 409 暴露给所有人。 -->
    <!-- Teleport 到 body：页面根节点在路由切换时有 translateY 过渡，祖先的
         transform 会把 position: fixed 变成相对页面定位，按钮会跟着内容滚动。 -->
    <Teleport to="body">
      <button
        v-if="order && canStartChat && !chatFloatingOpen"
        type="button"
        class="order-chat-fab"
        :class="{ 'order-chat-fab--loading': chatLoading }"
        :disabled="chatLoading"
        :aria-label="isOwner ? '联系打手' : '联系老板'"
        @click="handleStartConversation"
      >
        <svg viewBox="0 0 24 24" class="h-6 w-6 shrink-0" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true">
          <path stroke-linecap="round" stroke-linejoin="round" d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z" />
        </svg>
        <span class="order-chat-fab__label">{{ isOwner ? '联系打手' : '联系老板' }}</span>
        <span v-if="orderChatUnread > 0" class="order-chat-fab__badge">
          {{ orderChatUnread > 99 ? '99+' : orderChatUnread }}
        </span>
      </button>
    </Teleport>
  </div>
</template>

<style scoped>
.order-chat-fab {
  position: fixed;
  right: 20px;
  bottom: 28px;
  z-index: 35;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 52px;
  height: 52px;
  border: 1px solid rgba(255, 255, 255, 0.18);
  border-radius: 999px;
  background: var(--primary);
  color: var(--on-primary);
  box-shadow: 0 12px 28px rgba(var(--brand-rgb), 0.28);
  transition: transform 0.16s ease, box-shadow 0.16s ease, opacity 0.16s ease;
}

.order-chat-fab:hover {
  /* 不位移：这是贴着屏幕边缘的常驻入口，悬停时挪 1px 会让鼠标命中点抖动。 */
  box-shadow: 0 16px 32px rgba(var(--brand-rgb), 0.34);
  filter: brightness(1.05);
}

.order-chat-fab:active {
  transform: scale(0.98);
}

.order-chat-fab:focus-visible {
  outline: 2px solid var(--primary);
  outline-offset: 3px;
}

.order-chat-fab--loading {
  opacity: 0.7;
  pointer-events: none;
}

.order-chat-fab__badge {
  position: absolute;
  top: -4px;
  right: -4px;
  min-width: 19px;
  height: 19px;
  padding: 0 5px;
  border: 1px solid var(--surface);
  border-radius: 999px;
  background: var(--danger);
  color: #fff;
  font-size: 10px;
  font-weight: 700;
  line-height: 17px;
  text-align: center;
  font-variant-numeric: tabular-nums;
}

.order-chat-fab__label {
  display: none;
}

/* 768–1279 有固定订单操作栏（约 64px）；<768 再叠 56px TabBar。 */
@media (max-width: 1279px) {
  .order-chat-fab {
    bottom: calc(88px + env(safe-area-inset-bottom));
  }
}

@media (max-width: 767px) {
  .order-chat-fab {
    right: 16px;
    bottom: calc(160px + env(safe-area-inset-bottom));
  }
}

/* 桌面端：视口右下角固定胶囊入口（与常见桌面聊天组件一致）。
   左右栏在 1280–1599px 时没有足够侧边留白，按钮会轻压在右侧卡片边缘；
   1600px 以上则完全落在内容栏外的右侧留白里。带文字后比移动端圆形
   按钮更大、更容易发现。 */
@media (min-width: 1280px) {
  .order-chat-fab {
    right: 24px;
    bottom: 32px;
    width: auto;
    min-width: 56px;
    height: 56px;
    padding: 0 20px;
    gap: 8px;
    font-size: 14px;
    font-weight: 600;
    letter-spacing: 0.01em;
    white-space: nowrap;
  }

  .order-chat-fab__label {
    display: inline;
  }

  .order-chat-fab__badge {
    top: -5px;
    right: -5px;
  }
}
</style>
