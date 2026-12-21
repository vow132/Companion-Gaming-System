<script setup>
/** 达人主页：资料、可接的平台商品、个人服务卡（可直接下单）、评价。 */
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import api from '@/utils/api'
import BoosterPublicDetails from '@/components/booster/BoosterPublicDetails.vue'
import BossShell from '@/components/boss/BossShell.vue'
import BottomSheet from '@/components/boss/BottomSheet.vue'
import CouponPicker from '@/components/boss/CouponPicker.vue'
import BxIcon from '@/components/boss/BxIcon.vue'
import EmptyState from '@/components/boss/EmptyState.vue'
import { LEVEL_LABEL, WORK_STATUS_LABEL, bossApi, errorText, formatMoney } from '@/api/boss'
import { completePurchase, serviceAmount, usePurchaseIntent } from '@/utils/purchaseIntent'
import { useAuthStore } from '@/stores/auth'

const route = useRoute()
const router = useRouter()
const authStore = useAuthStore()

const booster = ref(null)
const reputation = ref(null)
const reputationError = ref(false)
async function loadReputation() {
  reputationError.value = false
  try { reputation.value = (await api.get(`/users/${route.params.id}/profile`)).data }
  catch { reputationError.value = true }
}
const failedAvatar = ref(null)
const loading = ref(true)
const error = ref('')
const activeService = ref(null)
const submitting = ref(false)
const orderError = ref('')
const serviceForm = reactive({ estimated_hours: 1, server: '', notes: '' })
const serviceCoupon = ref(null)
const couponReady = ref(false)
const couponRevision = ref(0)

const products = computed(() => booster.value?.services.filter((s) => s.kind === 'PRODUCT') || [])
const cards = computed(() => booster.value?.services.filter((s) => s.kind === 'SERVICE') || [])
const favorited = ref(false)
const favoriteBusy = ref(false)
async function loadFavorite() {
  if (!authStore.isAuthenticated || authStore.isAdmin) return
  try { const data = (await api.get('/users/me/favorite-boosters')).data; favorited.value = (data.items || []).some(item => Number(item.id) === Number(route.params.id)) }
  catch { /* A failed fetch leaves the follow action available for explicit retry. */ }
}
async function toggleFavorite() {
  if (!authStore.isAuthenticated) { router.push({ name:'login',query:{redirect:route.fullPath} }); return }
  favoriteBusy.value = true
  try { const path = `/users/me/favorite-boosters/${booster.value.id}`; const data = favorited.value ? (await api.delete(path)).data : (await api.put(path)).data; favorited.value = data.favorited }
  catch (e) { orderError.value = errorText(e, '关注更新失败，请重试') }
  finally { favoriteBusy.value = false }
}
const isSelf = computed(() => authStore.user?.id === booster.value?.id)
const isAce = computed(() => booster.value?.booster_level === 'ACE')
const resting = computed(() => booster.value?.work_status === 'RESTING')
const servicePrice = computed(() => {
  const s = activeService.value
  if (!s) return 0
  return serviceAmount(s.price, serviceForm.estimated_hours || 1, s.price_unit)
})

const validHours = computed(() => activeService.value?.price_unit !== 'HOUR' || (
  Number.isInteger(serviceForm.estimated_hours * 2) && serviceForm.estimated_hours >= 1 && serviceForm.estimated_hours <= 100
))
const wallet = ref(null)
const servicePayable = computed(() => authStore.isAdmin ? servicePrice.value : Math.max(0, Math.round((servicePrice.value - Number(serviceCoupon.value?.discount || 0)) * 100) / 100))
const serviceShortfall = computed(() => authStore.isAdmin ? 0 : Math.max(0, Math.round(servicePayable.value * 100) - Math.round(Number(wallet.value?.available_balance || 0) * 100)) / 100)

let serviceRequest = 0
function closeService() {
  serviceRequest += 1
  activeService.value = null
  submitting.value = false
  wallet.value = null
  serviceCoupon.value = null
  couponReady.value = false
  orderError.value = ''
  Object.assign(serviceForm, { estimated_hours: 1, server: '', notes: '' })
}

watch(() => authStore.user?.id, closeService)
onBeforeUnmount(closeService)

async function openService(service) {
  if (!authStore.isAuthenticated) {
    router.push({ name: 'login', query: { redirect: route.fullPath } })
    return
  }
  closeService()
  const request = serviceRequest
  activeService.value = service
  if (authStore.isAdmin) { couponReady.value = true; return }
  try {
    const balance = await bossApi.wallet()
    if (request === serviceRequest) wallet.value = balance
  } catch (e) {
    if (request === serviceRequest) orderError.value = errorText(e, '读取余额失败')
  }
}

async function submitService() {
  if (!authStore.isAuthenticated || !activeService.value || !validHours.value || !couponReady.value || (!authStore.isAdmin && (!wallet.value || serviceShortfall.value)) || submitting.value) return
  const request = serviceRequest
  submitting.value = true
  orderError.value = ''
  try {
    const service = activeService.value
    const order = await bossApi.orderService(service.id, {
      checkout: usePurchaseIntent(authStore.user.id, 'service', service.id, service.price, servicePayable.value),
      coupon_id: authStore.isAdmin ? undefined : serviceCoupon.value?.id || undefined,
      estimated_hours: activeService.value.price_unit === 'HOUR' ? Number(serviceForm.estimated_hours) : undefined,
      server: serviceForm.server || undefined,
      notes: serviceForm.notes || undefined,
    })
    if (request !== serviceRequest) return
    completePurchase(authStore.user.id, 'service', service.id)
    router.push({ name: 'order-detail', params: { id: order.id }, query: { created: 1 } })
  } catch (e) {
    if (request !== serviceRequest) return
    const detail = e.original?.response?.data?.detail
    if (detail?.code === 'checkout_changed' && detail.order_id) {
      completePurchase(authStore.user.id, 'service', activeService.value.id)
      router.push({ name: 'order-detail', params: { id: detail.order_id } })
      return
    }
    orderError.value = errorText(e, '下单失败')
    if (detail?.code === 'quote_changed') {
      couponRevision.value += 1
      try {
        const serviceId = activeService.value.id
        booster.value = await bossApi.booster(booster.value.id)
        activeService.value = cards.value.find((item) => item.id === serviceId) || null
      } catch { orderError.value = '报价已变更，请刷新页面查看最新金额。' }
    }
  } finally {
    if (request === serviceRequest) submitting.value = false
  }
}

onMounted(async () => {
  loadReputation()
  loadFavorite()
  try {
    booster.value = await bossApi.booster(route.params.id)
  } catch (e) {
    error.value = errorText(e, '达人不存在')
  } finally {
    loading.value = false
  }
})
</script>

<template>
  <BossShell title="达人主页">
    <div v-if="loading" class="bx-container pt-8"><div class="bx-skeleton h-60" /></div>
    <EmptyState v-else-if="error" :title="error">
      <router-link :to="{ name: 'boss-boosters' }" class="bx-btn bx-btn-primary">看看其他达人</router-link>
    </EmptyState>

    <div v-else-if="booster" class="bx-container pt-6 md:pt-12">
      <!-- 资料头 -->
      <section class="hero" :class="{ 'hero--ace': isAce }">
        <div class="hero__glow" aria-hidden="true" />
        <div class="relative flex flex-col gap-6 md:flex-row md:items-end md:justify-between">
          <div class="flex min-w-0 items-center gap-4 md:gap-5">
            <span class="hero__avatar" aria-hidden="true">
              <img v-if="booster.avatar_url && failedAvatar !== booster.avatar_url" :src="booster.avatar_url" alt="" @error="failedAvatar = booster.avatar_url" />
              <template v-else>{{ Array.from(booster.username)[0] }}</template>
            </span>
            <div class="min-w-0">
              <p class="hero__level"><BxIcon v-if="isAce" name="crown" :size="16" />{{ LEVEL_LABEL[booster.booster_level] }}</p>
              <h1 class="bx-display mt-1 break-words text-4xl md:text-6xl">{{ booster.username }}</h1>
              <div class="mt-3 flex flex-wrap items-center gap-2">
                <span class="bx-status" :class="`bx-status-${booster.work_status}`">{{ WORK_STATUS_LABEL[booster.work_status] }}</span>
                <button v-if="!isSelf && !authStore.isAdmin" type="button" class="bx-chip" :disabled="favoriteBusy" :aria-pressed="favorited" @click="toggleFavorite">{{ favorited ? '已关注' : '关注达人' }}</button>
                <span v-if="booster.gender" class="bx-tag bx-tag-quiet">{{ booster.gender === 'FEMALE' ? '女' : '男' }}</span>
              </div>
            </div>
          </div>
          <dl class="grid grid-cols-3 gap-6 md:gap-10">
            <div><dt class="text-xs bx-muted">完成订单</dt><dd class="bx-display mt-1 text-3xl bx-num">{{ booster.completed_orders }}</dd></div>
            <div><dt class="text-xs bx-muted">评分</dt><dd class="bx-display mt-1 text-3xl bx-num">{{ booster.rating_avg ?? '—' }}</dd></div>
            <div><dt class="text-xs bx-muted">评价</dt><dd class="bx-display mt-1 text-3xl bx-num">{{ booster.rating_count }}</dd></div>
          </dl>
        </div>
        <p v-if="booster.bio" class="relative mt-6 max-w-2xl text-[15px] leading-relaxed bx-muted">{{ booster.bio }}</p>
        <p v-if="orderError && !activeService" role="alert" class="relative mt-3 text-sm text-danger">{{ orderError }}</p>
        <p v-if="resting" class="relative mt-4 text-sm" style="color: var(--bx-busy)">该达人正在休息，暂不接新单</p>
      </section>

      <BoosterPublicDetails :profile="booster" />
      <dl v-if="reputation" class="mt-4 grid grid-cols-2 gap-4 rounded-2xl border bx-hairline p-5 md:grid-cols-4"><div><dt class="text-xs bx-muted">信誉分</dt><dd class="mt-1 text-lg bx-num">{{ reputation.credit_score }}</dd></div><div><dt class="text-xs bx-muted">完成率</dt><dd class="mt-1 text-lg bx-num">{{ reputation.completion_rate }}%</dd></div><div><dt class="text-xs bx-muted">平均响应</dt><dd class="mt-1 text-lg bx-num">{{ reputation.avg_response_minutes > 0 ? `${reputation.avg_response_minutes} 分钟` : '—' }}</dd></div><div><dt class="text-xs bx-muted">争议次数</dt><dd class="mt-1 text-lg bx-num">{{ reputation.total_disputed }}</dd></div></dl>
      <p v-else-if="reputationError" role="status" class="mt-4 text-sm bx-muted">信誉数据暂时无法读取 <button type="button" class="underline" @click="loadReputation">重试</button></p>
      <!-- 平台商品 -->
      <section v-if="products.length" class="mt-12">
        <h2 class="bx-display text-3xl md:text-4xl">可接服务</h2>
        <ul class="mt-5 grid gap-3 md:grid-cols-2">
          <li v-for="service in products" :key="service.id">
            <router-link
              :to="{ name: 'boss-product', params: { id: service.id }, query: { booster: booster.id } }"
              class="row"
            >
              <div class="min-w-0 flex-1">
                <p class="truncate font-semibold">{{ service.title }}</p>
                <p class="mt-1 text-xs bx-faint bx-num">平台商品 · 已售 {{ service.sold_count }}</p>
              </div>
              <span class="bx-price text-2xl">¥{{ formatMoney(service.price) }}</span>
              <BxIcon name="chevron" :size="18" class="bx-faint" />
            </router-link>
          </li>
        </ul>
      </section>

      <!-- 个人服务卡 -->
      <section v-if="cards.length" class="mt-12">
        <h2 class="bx-display text-3xl md:text-4xl">个人定制</h2>
        <p class="mt-2 text-sm bx-muted">下单后等待达人确认，30分钟未接将自动退款。</p>
        <ul class="mt-5 grid gap-3 md:grid-cols-2">
          <li v-for="service in cards" :id="`service-${service.id}`" :key="service.id" class="row">
            <div class="min-w-0 flex-1">
              <p class="truncate font-semibold">{{ service.title }}</p>
              <p class="mt-1 text-xs bx-faint bx-num">{{ service.price_unit === 'HOUR' ? '按小时计费' : '按单计费' }} · 已接 {{ service.sold_count }}</p>
            </div>
            <span class="bx-price text-2xl">¥{{ formatMoney(service.price) }}<small class="ml-0.5 text-xs bx-faint">/{{ service.price_unit === 'HOUR' ? '时' : '单' }}</small></span>
            <button v-if="!isSelf" type="button" class="bx-btn bx-btn-primary bx-btn-sm" :disabled="resting" @click="openService(service)">下单</button>
          </li>
        </ul>
      </section>

      <EmptyState v-if="!products.length && !cards.length" title="TA 还没有上架服务" />

      <!-- 评价 -->
      <section class="mt-12">
        <h2 class="bx-display text-3xl md:text-4xl">老板评价</h2>
        <p v-if="!booster.reviews.length" class="mt-4 text-sm bx-muted">还没有评价</p>
        <ul v-else class="mt-5 space-y-3">
          <li v-for="review in booster.reviews" :key="review.id" class="bx-card-flat p-4">
            <div class="flex items-center justify-between">
              <span class="text-sm font-semibold">{{ review.reviewer_name }}</span>
              <span class="flex gap-0.5" style="color: var(--bx-accent)" :aria-label="`${review.rating} 星`">
                <BxIcon v-for="n in review.rating" :key="n" name="star" :size="13" />
              </span>
            </div>
            <p v-if="review.content" class="mt-2 text-sm leading-relaxed bx-muted">{{ review.content }}</p>
          </li>
        </ul>
      </section>
    </div>

    <BottomSheet :open="!!activeService" :title="activeService?.title || ''" @close="!submitting && closeService()">
      <div v-if="activeService" class="space-y-4">
        <label v-if="activeService.price_unit === 'HOUR'" class="block">
          <span class="bx-field-label">预估时长（小时）</span>
          <input v-model.number="serviceForm.estimated_hours" type="number" min="1" max="100" step="0.5" class="bx-input" />
        </label>
        <label class="block">
          <span class="bx-field-label">区服</span>
          <input v-model="serviceForm.server" class="bx-input" maxlength="100" />
        </label>
        <label class="block">
          <span class="bx-field-label">需求备注（建议写上游戏 ID / 微信）</span>
          <textarea v-model="serviceForm.notes" class="bx-input min-h-[88px] resize-none" maxlength="1000" />
        </label>
        <p v-if="wallet" class="text-sm bx-muted">账户余额 ¥{{ formatMoney(wallet.available_balance) }}
          <router-link v-if="serviceShortfall" :to="{ name: 'wallet', query: { recharge: '1', amount: Math.ceil(serviceShortfall) } }" class="underline">去充值（还差 ¥{{ formatMoney(serviceShortfall) }}）</router-link>
        </p>
        <CouponPicker v-if="!authStore.isAdmin" :key="`${authStore.user?.id}-${activeService.id}-${couponRevision}`" v-model="serviceCoupon" scope="SERVICE" :total="servicePrice" @ready="couponReady = $event" />
        <p v-else class="text-sm bx-muted">管理员按完整报价创建服务单，不冻结余额。</p>
        <p v-if="orderError" class="text-sm" style="color: var(--bx-danger)" role="alert">{{ orderError }}</p>
      </div>
      <template #footer>
        <button type="button" class="bx-btn bx-btn-primary bx-btn-block" :disabled="submitting || !validHours || !couponReady || (!authStore.isAdmin && (!wallet || serviceShortfall > 0))" @click="submitService">
          {{ submitting ? '提交中…' : `${authStore.isAdmin ? '确认创建' : '确认支付'} ¥${formatMoney(servicePayable)}` }}
        </button>
      </template>
    </BottomSheet>
  </BossShell>
</template>

<style scoped>
.hero {
  position: relative;
  overflow: hidden;
  padding: 24px;
  border-radius: 28px;
  background: var(--bx-surface);
  border: 1px solid var(--bx-line);
}
@media (min-width: 768px) { .hero { padding: 40px; } }
.hero__glow {
  position: absolute;
  right: -10%;
  top: -60%;
  width: 60%;
  aspect-ratio: 1;
  border-radius: 999px;
  background: radial-gradient(circle, rgb(var(--bx-accent-rgb) / 0.22), transparent 65%);
}
.hero__avatar {
  display: inline-flex;
  height: 80px;
  width: 80px;
  flex-shrink: 0;
  align-items: center;
  justify-content: center;
  overflow: hidden;
  border-radius: 24px;
  font-family: var(--bx-font-display);
  font-size: 40px;
  background: linear-gradient(140deg, var(--bx-accent-soft), var(--bx-surface-2));
  box-shadow: inset 0 0 0 1px var(--bx-line-strong);
}
.hero__avatar img { width: 100%; height: 100%; object-fit: cover; }
.hero__level {
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--bx-ink-2);
  font-size: 13px;
  font-weight: 600;
}
.hero--ace {
  background: var(--bx-ace-surface);
  border-color: var(--bx-ace-line);
  box-shadow: 0 0 24px -6px var(--bx-ace-aura);
}
.hero--ace .hero__glow { background: radial-gradient(circle, var(--bx-ace-aura), transparent 68%); }
.hero--ace .hero__level, .hero--ace h1 { color: var(--bx-ace-ink); }
.hero--ace .hero__avatar {
  color: var(--bx-ace-ink);
  background: var(--bx-ace-aura);
  border: 1px solid var(--bx-ace-line);
  box-shadow: none;
}
@media (min-width: 768px) { .hero__avatar { height: 112px; width: 112px; font-size: 56px; } }
.row {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 16px 18px;
  border-radius: 18px;
  background: var(--bx-surface);
  border: 1px solid var(--bx-line);
  transition: border-color 0.2s;
}
.row:hover { border-color: var(--bx-line-strong); }
</style>
