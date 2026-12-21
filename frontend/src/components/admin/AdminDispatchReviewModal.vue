<script setup>
import { formatMoneyFixed, formatOrderPrice as priceLabel, formatPrice } from '@/utils/display'
import { getClaimSettlementMeta as claimStatusMeta } from '@/utils/order'

defineProps({
  order: { type: Object, required: true },
  canManageFunds: { type: Boolean, default: false },
  orderServiceFeeView: { type: Object, default: null },
  orderCompensationAmount: { type: Number, default: 0 },
  payoutCeiling: { type: Number, default: 0 },
  deductionError: { type: String, default: '' },
})
defineEmits(['close', 'approve', 'reject', 'preview'])
const reviewModal = defineModel('review', { type: Object })
function claimBoosterName(claim) { return claim?.booster_nickname || (claim?.booster_id != null ? `打手 #${claim.booster_id}` : '打手') }
function claimAttachments(claim) {
  return (Array.isArray(claim?.delivery_attachments) ? claim.delivery_attachments : []).map(item => typeof item === 'string' ? { url: item, name: '' } : item).filter(item => item?.url)
}
</script>

<template>
    <!-- 审核弹窗：查看汇报 + 选择打款金额 -->
    <div v-if="reviewModal" class="modal-scrim modal-scrim--sheet" @click.self="$emit('close')">
      <div class="modal-card modal-sheet dispatch-review-modal" role="dialog" aria-modal="true" aria-label="通过审核">
        <div class="relative z-10 dispatch-review-body">
          <div class="flex items-start justify-between gap-3">
            <div class="min-w-0">
              <h3 class="text-2xl font-semibold text-ink-1">通过审核 · {{ claimBoosterName(reviewModal.claim) }}</h3>
              <p class="mt-2 text-sm text-ink-2">
                单号 #{{ reviewModal.claim.id }} · 报酬 <span class="font-semibold tabular-nums text-price">{{ priceLabel(order) }}</span>
                <template v-if="reviewModal.claim.status === 'SETTLED'"> · 已结算</template>
                <template v-if="reviewModal.claim.approved_at && reviewModal.claim.status !== 'SETTLED'"> · {{ claimStatusMeta(reviewModal.claim).label }}</template>
              </p>
            </div>
            <button type="button" class="btn-ghost shrink-0 !px-4 !py-2" @click="$emit('close')">关闭</button>
          </div>

          <!-- 二次确认提醒：打款不可撤销，置顶固定提示，别让用户误点 -->
          <p class="message-warning mt-3 text-sm font-semibold leading-6">
            请核对交付结果与到账金额，审核通过后按订单约定结算。
          </p>

          <div class="mt-5">
            <p class="info-tile__label">汇报说明</p>
            <p class="mt-2 break-words text-sm leading-6 text-ink-2">{{ reviewModal.claim.delivery_note || '打手未填写文字汇报' }}</p>
          </div>

          <div v-if="claimAttachments(reviewModal.claim).length" class="mt-4">
            <p class="info-tile__label">汇报图片（点击放大）</p>
            <div class="mt-2 grid grid-cols-3 gap-3 sm:grid-cols-5">
              <button
                v-for="(image, index) in claimAttachments(reviewModal.claim)"
                :key="image.url + index"
                type="button"
                class="group relative overflow-hidden rounded-tile border border-line-1 bg-surface-2"
                @click="$emit('preview', claimAttachments(reviewModal.claim), index)"
              >
                <img :src="image.url" :alt="image.name || '汇报截图'" class="h-24 w-full object-cover transition group-hover:opacity-90" loading="lazy" />
              </button>
            </div>
          </div>

          <!-- 服务费拆分：设了费率时展示，避免“全额到账”误解（入账的是净额） -->
          <div v-if="orderServiceFeeView" class="mt-5 rounded-tile border border-line-1 p-4">
            <p class="text-sm font-semibold text-ink-1">服务费拆分</p>
            <p class="mt-1 text-xs leading-5 text-ink-2">
              订单金额 {{ priceLabel(order) }} · 服务费 {{ orderServiceFeeView.rate }} -{{ formatMoneyFixed(orderServiceFeeView.fee) }} · 打手实际到账 <span class="font-semibold tabular-nums text-price">{{ formatMoneyFixed(orderServiceFeeView.net) }}</span>
            </p>
          </div>

          <!-- 打款区：仅待审核时显示 -->
          <div v-if="canManageFunds && reviewModal.claim.status === 'DELIVERED' && !reviewModal.claim.approved_at && !reviewModal.claim.dispute_pending" class="mt-5 space-y-3">
            <label class="flex cursor-pointer items-start gap-3 rounded-tile border border-line-1 p-4" :class="reviewModal.payout.mode === 'full' ? 'border-primary bg-primary-soft' : ''">
              <input v-model="reviewModal.payout.mode" type="radio" value="full" class="mt-1" />
              <div>
                <p class="text-sm font-semibold text-ink-1">审核通过 · 全额到账</p>
                <p class="mt-1 text-sm tabular-nums text-price">
                  <template v-if="orderServiceFeeView">{{ formatMoneyFixed(orderServiceFeeView.net) }} 计入打手余额（已扣除服务费 {{ orderServiceFeeView.rate }} -{{ formatMoneyFixed(orderServiceFeeView.fee) }}）</template>
                  <template v-else>{{ priceLabel(order) }} 全部计入打手余额</template>
                </p>
              </div>
            </label>
            <label class="flex cursor-pointer items-start gap-3 rounded-tile border border-line-1 p-4" :class="reviewModal.payout.mode === 'partial' ? 'border-primary bg-primary-soft' : ''">
              <input v-model="reviewModal.payout.mode" type="radio" value="partial" class="mt-1" />
              <div class="flex-1">
                <p class="text-sm font-semibold text-ink-1">部分金额到账</p>
                <p class="mt-1 text-sm text-ink-3">手动编辑具体到账金额，剩余部分不予结算</p>
                <div v-if="reviewModal.payout.mode === 'partial'" class="mt-3">
                  <label class="label" for="payout-amount">到账金额</label>
                  <input id="payout-amount" v-model="reviewModal.payout.amount" type="number" min="0.01" step="0.01" class="input" :placeholder="`最多 ${payoutCeiling}`" :disabled="reviewModal.submitting" />
                </div>
              </div>
            </label>
            <!-- 炸单赔偿金扣除：该单设置了赔偿金时显示（0 ≤ 扣除 ≤ 赔偿金） -->
            <div v-if="orderCompensationAmount > 0" class="rounded-tile border border-line-1 p-4">
              <div class="flex flex-wrap items-center justify-between gap-2">
                <p class="text-sm font-semibold text-ink-1">扣除炸单赔偿金</p>
                <p class="text-xs tabular-nums text-ink-3">该单赔偿金 {{ formatPrice(orderCompensationAmount) }}</p>
              </div>
              <div class="mt-3">
                <label class="label" for="payout-deduction">扣除金额（0 ~ {{ formatPrice(orderCompensationAmount) }}）</label>
                <input
                  id="payout-deduction"
                  v-model="reviewModal.payout.deduction"
                  type="number"
                  min="0"
                  :max="orderCompensationAmount"
                  step="0.01"
                  class="input"
                  :disabled="reviewModal.submitting"
                />
                <p class="mt-1.5 text-xs leading-5 text-ink-3">打手炸单时填写，从冻结的炸单赔偿金中扣除；默认 0 不扣。</p>
                <p v-if="deductionError" class="mt-1.5 text-xs text-danger">{{ deductionError }}</p>
              </div>
            </div>
            <div>
              <label class="label" for="payout-note">打款备注（可选）</label>
              <input id="payout-note" v-model="reviewModal.payout.note" type="text" class="input" maxlength="500" placeholder="例如：目标未全部达成，按 80% 结算" :disabled="reviewModal.submitting" />
            </div>
          </div>

          <div v-if="canManageFunds && reviewModal.claim.status === 'DELIVERED' && !reviewModal.claim.approved_at && !reviewModal.claim.dispute_pending" class="mt-5">
            <label class="label" for="admin-delivery-rejection-reason">驳回原因（至少 3 个字符）</label>
            <textarea
              id="admin-delivery-rejection-reason"
              v-model="reviewModal.rejectReason"
              rows="3"
              maxlength="500"
              class="input resize-none"
              :disabled="reviewModal.submitting"
              placeholder="说明截图需要修改的内容"
            ></textarea>
            <p class="mt-1 text-xs text-ink-3">{{ reviewModal.rejectReason.length }}/500</p>
          </div>


        </div>
          <div class="dispatch-review-footer flex flex-wrap justify-end gap-3">
            <button type="button" class="btn-secondary !px-5 !py-2" @click="$emit('close')">关闭</button>
            <button
              v-if="canManageFunds && reviewModal.claim.status === 'DELIVERED' && !reviewModal.claim.approved_at && !reviewModal.claim.dispute_pending"
              type="button"
              class="btn-danger !px-5 !py-2"
              :disabled="reviewModal.submitting || reviewModal.rejectReason.trim().length < 3"
              @click="$emit('reject')"
            >
              {{ reviewModal.submitting ? '提交中…' : '驳回并要求重传' }}
            </button>
            <button v-if="canManageFunds && reviewModal.claim.status === 'DELIVERED' && !reviewModal.claim.approved_at && !reviewModal.claim.dispute_pending" type="button" class="btn-success !px-5 !py-2" :disabled="reviewModal.submitting" @click="$emit('approve')">
              {{ reviewModal.submitting ? '确认中…' : (reviewModal.payout.mode === 'full' ? '审核通过（全额到账）' : '确认部分到账') }}
            </button>
          </div>
      </div>
    </div>

</template>

<style scoped>
.dispatch-review-modal { display: flex; flex-direction: column; max-height: calc(100dvh - 24px); overflow: hidden; padding: 0; }
.dispatch-review-body { min-height: 0; overflow-y: auto; padding: 24px; }
.dispatch-review-footer { flex-shrink: 0; padding: 16px 24px calc(16px + env(safe-area-inset-bottom)); border-top: 1px solid var(--line-1); background: var(--elevated); }
@media (max-width: 639px) {
  .dispatch-review-body { padding: 20px 16px; }
  .dispatch-review-footer { padding-inline: 16px; gap: 8px; }
  .dispatch-review-footer > button { flex: 1 1 auto; min-height: 44px; }
}
</style>
