<script setup>
import { onMounted, ref, watch } from 'vue'
import { useAuthStore } from '@/stores/auth'
import { errorText, formatMoney } from '@/api/boss'
import api from '@/utils/api'
const props = defineProps({ total: { type: [Number, String], default: 0 } })
const auth = useAuthStore()
const available = ref([])
const claimable = ref([])
const error = ref('')
const claiming = ref(null)
let sequence = 0
async function load() {
  if (!auth.isAuthenticated || auth.isAdmin) return
  const request = ++sequence
  error.value = ''
  try {
    const [mine, center] = await Promise.all([api.get('/marketing/checkout-coupons', { params: { scope: 'PRODUCT', total: Number(props.total || 0) } }), api.get('/marketing/coupon-center')])
    if (request !== sequence) return
    available.value = (Array.isArray(mine.data) ? mine.data : []).filter(coupon => coupon.usable).slice(0, 3)
    claimable.value = (Array.isArray(center.data) ? center.data : []).filter(coupon => ['ALL', 'PRODUCT'].includes(coupon.scope) && coupon.claimed < coupon.per_user_limit && (coupon.remaining == null || coupon.remaining > 0)).slice(0, 3)
  } catch (e) { if (request === sequence) error.value = errorText(e, '优惠券加载失败') }
}
async function claim(coupon) {
  claiming.value = coupon.template_id
  error.value = ''
  try { await api.post(`/marketing/coupon-center/${coupon.template_id}/claim`); await load() }
  catch (e) { error.value = errorText(e, '领取失败，请重试') }
  finally { claiming.value = null }
}
watch(() => props.total, load)
onMounted(load)
</script>
<template>
  <section v-if="!auth.isAdmin" class="mt-5 space-y-2" aria-label="优惠券">
    <div class="flex items-center justify-between"><h2 class="text-sm font-medium">优惠券</h2><router-link :to="{name:'boss-coupons'}" class="inline-flex min-h-11 items-center text-xs underline bx-muted">查看全部</router-link></div>
    <p v-if="!auth.isAuthenticated" class="text-xs bx-muted">登录后查看可领与可用优惠券</p>
    <p v-if="error" class="text-xs bx-muted" role="alert">{{ error }} <button type="button" class="underline" @click="load">重试</button></p>
    <p v-for="coupon in available" :key="coupon.id" class="rounded-lg p-3 text-sm" style="background:var(--bx-accent-soft)">可用：{{ coupon.name }} · 预计省 ¥{{ formatMoney(coupon.discount) }}</p>
    <div v-for="coupon in claimable" :key="coupon.template_id" class="flex items-center justify-between gap-3 rounded-lg border bx-hairline p-3"><span class="text-sm">{{ coupon.name }} · 减 ¥{{ formatMoney(coupon.discount_amount) }}<span class="mt-1 block text-xs bx-faint">{{ Number(coupon.min_order_amount) ? `满 ¥${formatMoney(coupon.min_order_amount)} 可用` : '无金额门槛' }}{{ coupon.first_order_only ? ' · 新客首单' : '' }}</span></span><button type="button" class="bx-btn bx-btn-ghost bx-btn-sm" :disabled="claiming != null" @click="claim(coupon)">{{ claiming === coupon.template_id ? '领取中…' : '领取' }}</button></div>
    <p v-if="auth.isAuthenticated && !error && !available.length && !claimable.length" class="text-xs bx-faint">暂无可用或可领取的券</p>
  </section>
</template>
