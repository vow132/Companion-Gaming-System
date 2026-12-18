<script setup>
import { toRef } from 'vue'
import { useOrderTips } from '@/composables/orderDetail/useOrderTips'
import { formatDateTime, formatMoneyFixed } from '@/utils/display'
import { useWalletStore } from '@/stores/wallet'
const props = defineProps({ order: { type: Object, required: true }, user: { type: Object, required: true } })
const wallet = useWalletStore()
const { gate, history, total, page, loading, loadError, error, success, open, confirming, submitting,
  recipientId, amount, snapshot, uncertain, conflict, isOwner, visible, canReview, load, start, review, edit, cancel, submit } = useOrderTips(toRef(props, 'order'), toRef(props, 'user'))
async function confirmTip() { if (await submit()) wallet.fetchWallet() }
</script>
<template>
  <section v-if="visible" class="surface-card space-y-4 p-6 sm:p-8" aria-label="订单打赏" :aria-busy="loading">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div><h3 class="text-xl font-semibold text-ink-1">感谢这次服务</h3><p class="mt-1 text-sm text-ink-2">余额打赏直达达人，服务费 ¥0.00。</p></div>
      <button v-if="isOwner && gate?.can_tip" type="button" class="btn-primary min-h-11" :disabled="loading || submitting" @click="start">余额打赏</button>
    </div>
    <p v-if="isOwner && gate && !gate.can_tip" class="text-sm text-ink-3">{{ gate.reason }}</p>
    <p v-if="success" class="message-success" role="status">{{ success }}</p>
    <p v-if="error && !open" class="message-error" role="alert">{{ error }}</p>
    <div v-if="loadError" class="message-error" role="alert">{{ loadError }} <button class="underline" type="button" @click="load()">重试</button></div>
    <div class="border-t border-line-1 pt-4">
      <h4 class="text-sm font-medium text-ink-1">打赏记录 <span class="text-ink-3">{{ total }} 笔</span></h4>
      <p v-if="loading && !history.length" class="mt-3 text-sm text-ink-3">正在加载打赏记录…</p>
      <p v-else-if="!history.length && !loadError" class="mt-3 text-sm text-ink-3">暂无打赏记录。</p>
      <ul v-else class="mt-3 divide-y divide-line-1"><li v-for="tip in history" :key="tip.id" class="flex flex-wrap items-start justify-between gap-2 py-3 text-sm">
        <div class="min-w-0"><p class="break-words text-ink-1">{{ tip.sender_name }} 打赏 {{ tip.recipient_name }}</p><p class="mt-1 text-xs text-ink-3">{{ formatDateTime(tip.created_at) }} · 打赏 #{{ tip.id }}</p></div>
        <div class="text-right"><p class="font-semibold tabular-nums text-price">¥{{ formatMoneyFixed(tip.amount) }}</p><p class="mt-1 text-xs text-ink-3">达人到账 ¥{{ formatMoneyFixed(tip.received_amount) }}</p></div>
      </li></ul>
      <div v-if="total > 20" class="mt-3 flex items-center justify-between gap-2"><button class="btn-secondary min-h-11" :disabled="page <= 1 || loading" @click="load(page - 1)">上一页</button><span class="text-sm text-ink-3">第 {{ page }} 页</span><button class="btn-secondary min-h-11" :disabled="page * 20 >= total || loading" @click="load(page + 1)">下一页</button></div>
    </div>
    <Teleport to="body"><div v-if="open" class="modal-scrim" @click.self="cancel" @keydown.esc="cancel">
      <div class="modal-card max-h-[90dvh] overflow-y-auto" role="dialog" aria-modal="true" aria-labelledby="tip-dialog-title">
        <h3 id="tip-dialog-title" class="text-xl font-semibold text-ink-1">{{ confirming ? '确认余额打赏' : '余额打赏' }}</h3>
        <div v-if="!confirming" class="mt-5 space-y-4">
          <label class="label" for="tip-recipient">打赏达人</label><select id="tip-recipient" v-model="recipientId" class="input"><option v-for="recipient in gate?.recipients || []" :key="recipient.id" :value="String(recipient.id)">{{ recipient.name }}</option></select>
          <label class="label" for="tip-amount">打赏金额（元）</label><input id="tip-amount" v-model="amount" type="text" inputmode="decimal" class="input" maxlength="8" autocomplete="off" placeholder="0.01–500.00" />
          <div class="flex flex-wrap gap-2"><button v-for="value in ['5.00', '10.00', '20.00', '50.00']" :key="value" type="button" class="btn-secondary min-h-11" :aria-pressed="amount === value" @click="amount = value">¥{{ value }}</button></div>
          <p class="text-xs text-ink-3">单次 0.01–500 元，不使用优惠券。</p>
        </div>
        <div v-else-if="snapshot" class="mt-5 space-y-4">
          <p class="text-sm text-ink-2">打赏给 <strong class="text-ink-1">{{ snapshot.name }}</strong></p>
          <dl class="info-tile space-y-3 text-sm"><div class="flex justify-between gap-4"><dt>实付金额</dt><dd class="font-semibold text-price">¥{{ snapshot.payload.amount }}</dd></div><div class="flex justify-between gap-4"><dt>服务费</dt><dd>¥0.00</dd></div><div class="flex justify-between gap-4"><dt>达人到账金额</dt><dd class="font-semibold">¥{{ snapshot.payload.amount }}</dd></div></dl>
          <p class="text-sm leading-6 text-ink-2">确认后立即从可用余额扣款并转入达人钱包。打赏独立于原订单退款，原订单退款不会自动退回打赏；不使用优惠券。</p>
        </div>
        <p v-if="error" class="message-error mt-4" role="alert">{{ error }}</p>
        <div class="mt-6 flex flex-wrap gap-3"><button v-if="confirming" type="button" class="btn-primary min-h-11 flex-1" :disabled="submitting || conflict" @click="confirmTip">{{ submitting ? '打赏中…' : uncertain ? '重试同一笔打赏' : '确认打赏' }}</button><button v-else type="button" class="btn-primary min-h-11 flex-1" :disabled="!canReview" @click="review">核对打赏</button><button v-if="confirming && !uncertain" type="button" class="btn-secondary min-h-11" :disabled="submitting" @click="edit">{{ conflict ? '重置打赏请求' : '修改' }}</button><button type="button" class="btn-secondary min-h-11" :disabled="submitting" @click="cancel">{{ uncertain ? '稍后查看' : '取消' }}</button></div>
      </div>
    </div></Teleport>
  </section>
</template>
