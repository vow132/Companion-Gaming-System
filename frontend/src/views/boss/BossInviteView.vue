<script setup>
/** 邀请好友：专属邀请码与链接；好友完成首单后邀请人获得返利券（GET /marketing/invite）。 */
import { computed, onMounted, ref } from 'vue'

import BossShell from '@/components/boss/BossShell.vue'
import api from '@/utils/api'

const info = ref(null)
const error = ref('')
const copied = ref('')
const recoveryDue = ref(0)
const repaying = ref(false)
async function repay() {
  repaying.value = true
  error.value = ''
  try { recoveryDue.value = Number((await api.post('/marketing/invite/recovery', { amount: recoveryDue.value })).data.recovery_due || 0) }
  catch (e) { error.value = e.message || '偿还失败，请检查可用余额' }
  finally { repaying.value = false }
}

const link = computed(() => (info.value ? `${window.location.origin}/register?invite=${info.value.code}` : ''))

async function copy(text, kind) {
  try {
    await navigator.clipboard.writeText(text)
    copied.value = kind
    setTimeout(() => { copied.value = '' }, 1500)
  } catch {
    copied.value = ''
  }
}

onMounted(async () => {
  try {
    const [invite, recovery] = await Promise.all([api.get('/marketing/invite'), api.get('/marketing/invite/recovery')])
    info.value = invite.data
    recoveryDue.value = Number(recovery.data.recovery_due || 0)
  } catch (err) {
    error.value = err.message || '加载失败'
  }
})
</script>

<template>
  <BossShell title="邀请好友">
    <div class="bx-container max-w-3xl pb-10 pt-4 md:pt-10">
      <h1 class="bx-display hidden text-5xl md:block">邀请好友</h1>
      <p v-if="error" class="mt-4 text-sm" style="color: var(--bx-danger)">{{ error }}</p>
      <section v-if="recoveryDue > 0" class="card mt-4 space-y-3" role="status"><h2 class="font-semibold">返利需追回 ¥{{ recoveryDue.toFixed(2) }}</h2><p class="text-sm bx-muted">好友首单已全额退款，对应已使用返利需退还。可用余额将保留这部分金额，偿还后解除保留。</p><button type="button" class="bx-btn bx-btn-primary" :disabled="repaying" @click="repay">{{ repaying ? '处理中…' : '用余额偿还返利' }}</button></section>
      <template v-if="info">
        <section class="card mt-4 md:mt-8">
          <p class="bx-eyebrow">我的邀请码</p>
          <p class="mt-3 bx-display text-5xl tracking-[0.2em]" data-testid="invite-code">{{ info.code }}</p>
          <div class="mt-5 flex flex-wrap gap-2">
            <button type="button" class="bx-btn bx-btn-primary bx-btn-sm" @click="copy(link, 'link')">{{ copied === 'link' ? '已复制' : '复制邀请链接' }}</button>
            <button type="button" class="bx-btn bx-btn-ghost bx-btn-sm" @click="copy(info.code, 'code')">{{ copied === 'code' ? '已复制' : '复制邀请码' }}</button>
          </div>
          <p class="mt-3 break-all text-xs bx-faint">{{ link }}</p>
        </section>

        <section class="card mt-3">
          <p class="bx-eyebrow">奖励规则</p>
          <ul class="mt-3 space-y-2 text-sm">
            <li v-if="info.invitee_rewards.length">好友通过你的链接注册，额外获得：{{ info.invitee_rewards.join('、') }}</li>
            <li>首单需达到平台最低实付门槛且通过关联账号检查，全额退款将撤回返利。</li>
            <li v-if="info.inviter_rewards.length">好友完成第一单后，你获得：{{ info.inviter_rewards.join('、') }}</li>
            <li v-if="!info.inviter_rewards.length && !info.invitee_rewards.length" class="bx-muted">平台暂未开放邀请奖励，邀请的好友仍会记在你名下。</li>
          </ul>
        </section>

        <section class="card mt-3 grid grid-cols-2 text-center">
          <div>
            <p class="bx-display text-4xl bx-num">{{ info.invited }}</p>
            <p class="mt-1 text-xs bx-muted">已邀请注册</p>
          </div>
          <div>
            <p class="bx-display text-4xl bx-num">{{ info.rewarded }}</p>
            <p class="mt-1 text-xs bx-muted">已完成首单（已返利）</p>
          </div>
        </section>
      </template>
    </div>
  </BossShell>
</template>

<style scoped>
.card { padding: 20px; border-radius: 22px; background: var(--bx-surface); border: 1px solid var(--bx-line); }
</style>
