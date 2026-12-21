<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Layers } from 'lucide-vue-next'
import { useRoute, useRouter } from 'vue-router'
import api from '@/utils/api'
import { navigateSafelyBack } from '@/utils/safeBackNavigation'
import OrderMemoryControls from '@/components/order/OrderMemoryControls.vue'
import CouponPicker from '@/components/boss/CouponPicker.vue'
import { applyOrderMemory, readOrderMemory, saveOrderMemory } from '@/utils/orderMemory'

import { useAuthStore } from '@/stores/auth'
import { useGamesStore } from '@/stores/games'
import { useServicesStore } from '@/stores/services'
import { completePurchase, serviceAmount, usePurchaseIntent } from '@/utils/purchaseIntent'
import { formatPrice } from '@/utils/display'
import {
  buildGameSurfaceStyle,
  getGamePlatformLabel,
  getGameServiceTypes,
} from '@/utils/gameCatalog'

const props = defineProps({
  id: {
    type: [String, Number],
    required: true,
  },
})

const router = useRouter()
const route = useRoute()
const authStore = useAuthStore()
const gamesStore = useGamesStore()
const servicesStore = useServicesStore()

const submitMessage = ref('')
const submitError = ref('')
const sourceOrderId = ref(null)
const sourceLoading = ref(Boolean(route.query.source_order_id))
const sourceError = ref('')
const memoryEnabled = ref(readOrderMemory(authStore.user?.id).enabled)
const orderForm = ref({
  description_raw: '',
  estimated_hours: '1',
  current_rank: '',
  target_rank: '',
  server: '',
  notes: '',
  game_account: '',
  game_password: '',
})

const loading = computed(() => servicesStore.loading)
const submitting = computed(() => servicesStore.submitting)
const service = computed(() => Number(servicesStore.currentService?.id) === Number(props.id) ? servicesStore.currentService : null)
const total = computed(() => serviceAmount(service.value?.price_per_hour, orderForm.value.estimated_hours, service.value?.price_unit))
const coupon = ref(null)
const couponReady = ref(false)
const couponRevision = ref(0)
const payable = computed(() => Math.max(0, Math.round((total.value - Number(coupon.value?.discount || 0)) * 100) / 100))
const validHours = computed(() => service.value?.price_unit === 'ORDER' || (
  Number(orderForm.value.estimated_hours) >= 1 && Number(orderForm.value.estimated_hours) <= 1000 && Number.isInteger(Number(orderForm.value.estimated_hours) * 2)
))
const game = computed(() => {
  if (!service.value?.game_id) {
    return null
  }
  return gamesStore.getGameById(service.value.game_id) || null
})
const isOwner = computed(() => service.value && authStore.user?.id === service.value.booster_id)
const canOrder = computed(() => authStore.isAuthenticated && !authStore.isAdmin && !isOwner.value)
const serviceTypes = computed(() => getGameServiceTypes(game.value))
const editing = ref(false)
const editForm = ref({ title: '', description: '', price_per_hour: '', service_type: '' })

function goBack() { navigateSafelyBack(router, route, window.history.state) }

function startEdit() {
  editForm.value = {
    title: service.value.title || '',
    description: service.value.description || '',
    price_per_hour: String(service.value.price_per_hour || ''),
    service_type: service.value.service_type || '',
  }
  editing.value = true
}

async function handleSaveEdit() {
  submitError.value = ''
  submitMessage.value = ''

  const payload = {
    ...editForm.value,
    price_per_hour: Number(editForm.value.price_per_hour),
  }

  const result = await servicesStore.updateService(props.id, payload)
  if (!result.success) {
    submitError.value = result.error
    return
  }

  editing.value = false
  submitMessage.value = '服务信息已更新'
}

async function handleOrder() {
  if (!service.value || submitting.value || !validHours.value || !couponReady.value || !canOrder.value || sourceLoading.value || sourceError.value) return
  submitError.value = ''
  submitMessage.value = ''

  const payload = {
    ...orderForm.value,
    source_order_id: sourceOrderId.value,
    coupon_id: coupon.value?.id || undefined,
    estimated_hours: service.value.price_unit === 'ORDER' ? undefined : Number(orderForm.value.estimated_hours),
    checkout: usePurchaseIntent(authStore.user.id, 'service', props.id, service.value.price_per_hour, payable.value),
  }

  const buyerId = authStore.user.id
  const session = authStore.getSessionContext()
  const result = await servicesStore.orderFromService(props.id, payload)
  if (!activePage || !authStore.isCurrentSession(session, { requireSameToken: false })) return
  if (!result.success) {
    submitError.value = result.error
    if (result.detail?.code === 'quote_changed') { couponRevision.value += 1; await servicesStore.fetchService(props.id) }
    if (result.detail?.code !== 'checkout_changed' || !result.detail.order_id) return
  }
  completePurchase(authStore.user.id, 'service', props.id)
  saveOrderMemory(buyerId, orderForm.value)
  router.push({ name: 'order-detail', params: { id: result.data?.id || result.detail.order_id } })
}

let activePage = true
onBeforeUnmount(() => { activePage = false })
async function loadCurrentService() {
  const id = props.id
  const session = authStore.getSessionContext()
  const [, result] = await Promise.all([gamesStore.ensureCatalog(), servicesStore.fetchService(id)])
  if (!activePage || Number(props.id) !== Number(id) || !authStore.isCurrentSession(session, { requireSameToken: false })) return
  if (result.success && result.data?.game_id && !gamesStore.getGameById(result.data.game_id)) {
    await gamesStore.fetchGame(result.data.game_id)
  }
}
watch([() => authStore.user?.id, () => props.id], () => {
  orderForm.value = { description_raw: '', estimated_hours: '1', current_rank: '', target_rank: '', server: '', notes: '', game_account: '', game_password: '' }
  sourceOrderId.value = null
  coupon.value = null
  couponReady.value = false
  sourceLoading.value = false
  submitError.value = ''
  submitMessage.value = ''
  editing.value = false
  memoryEnabled.value = readOrderMemory(authStore.user?.id).enabled
  if (route.query.source_order_id) sourceError.value = '账号或服务已切换，请从自己的订单重新进入续单'
  else applyOrderMemory(authStore.user?.id, orderForm.value)
  void loadCurrentService()
})
onMounted(async () => {
  const sessionAtMount = authStore.getSessionContext()
  applyOrderMemory(authStore.user?.id, orderForm.value)
  await loadCurrentService()
  if (!activePage || !authStore.isCurrentSession(sessionAtMount, { requireSameToken: false })) return
  if (route.query.source_order_id) {
    const session = authStore.getSessionContext()
    try {
      const id = Number(route.query.source_order_id)
      if (!Number.isSafeInteger(id) || id <= 0) throw Error('原订单编号无效')
      const { data } = await api.get(`/orders/${id}`)
      if (!activePage || !authStore.isCurrentSession(session, { requireSameToken: false })) return
      if (Number(data.user_id) !== Number(authStore.user?.id) || Number(data.service_id) !== Number(props.id)) throw Error('原订单与当前服务不匹配')
      sourceOrderId.value = data.id
      for (const field of ['server', 'notes', 'description_raw']) orderForm.value[field] = data[field] || ''
    } catch (e) { if (activePage && authStore.isCurrentSession(session, { requireSameToken: false })) sourceError.value = e.message || '原订单读取失败' }
    finally { sourceLoading.value = false }
  }
})
</script>

<template>
  <div class="page-shell space-y-8">
    <button class="btn-ghost self-start !px-0 text-sm" @click="goBack">返回服务列表</button>
    <p v-if="sourceOrderId" class="text-sm text-ink-2">续单来自订单 #{{ sourceOrderId }}，请核对当前服务价格后确认下单。</p>
    <p v-if="sourceError" role="alert" class="text-sm text-danger">{{ sourceError }}</p>
    <OrderMemoryControls v-if="authStore.isAuthenticated" v-model="memoryEnabled" :user-id="authStore.user?.id || 0" />

    <div v-if="loading" class="space-y-8" aria-busy="true">
      <div class="skeleton h-56 !rounded-panel"></div>
      <div class="grid gap-6 xl:grid-cols-[0.98fr_1.02fr]">
        <div class="skeleton h-96 !rounded-card"></div>
        <div class="skeleton h-96 !rounded-card"></div>
      </div>
    </div>

    <template v-else-if="service">
      <section class="hero-panel p-6 sm:p-8 lg:p-10" :style="buildGameSurfaceStyle(game)">
        <div class="relative z-10 grid gap-8 lg:grid-cols-[1.08fr_0.92fr] lg:items-end">
          <div class="space-y-3">
            <div class="flex flex-wrap items-center gap-3">
              <span class="eyebrow">{{ game?.name || `游戏 #${service.game_id}` }}</span>
              <span class="tag">{{ service.service_type }}</span>
              <span class="tag">{{ getGamePlatformLabel(game?.platform) }}</span>
            </div>
            <h1 class="section-title">{{ service.title }}</h1>
            <p class="section-copy max-w-3xl">
              {{ service.description || '这张卡片可以直接下单。' }}
            </p>

            <div class="flex flex-wrap gap-2">
              <span
                v-for="tag in (service.tags || serviceTypes).slice(0, 5)"
                :key="tag"
                class="tag"
              >
                {{ tag }}
              </span>
            </div>
          </div>

          <div class="grid gap-4 sm:grid-cols-3">
            <article class="stat-card">
              <p class="text-[13px] text-ink-2">{{ service.price_unit === 'ORDER' ? '每单价格' : '每小时价格' }}</p>
              <p class="stat-value mt-1.5 text-price">{{ formatPrice(service.price_per_hour) }}</p>
            </article>
            <article class="stat-card">
              <p class="text-[13px] text-ink-2">已完成订单</p>
              <p class="stat-value mt-1.5 text-ink-1">{{ service.order_count }}</p>
            </article>
            <article class="stat-card">
              <p class="text-[13px] text-ink-2">当前状态</p>
              <p class="stat-value mt-1.5 text-ink-1">{{ service.is_available ? '可下单' : '已下架' }}</p>
            </article>
          </div>
        </div>
      </section>

      <div class="grid gap-6 xl:grid-cols-[0.98fr_1.02fr]">
        <section class="surface-card p-6 sm:p-8">
          <h2 class="text-2xl font-semibold text-ink-1">服务信息</h2>

          <div class="mt-6 grid gap-4 sm:grid-cols-2">
            <div class="info-tile">
              <p class="info-tile__label">服务编号</p>
              <p class="info-tile__value">#{{ service.id }}</p>
            </div>
            <div class="info-tile">
              <p class="info-tile__label">所属游戏</p>
              <p class="info-tile__value">{{ game?.name || `游戏 #${service.game_id}` }}</p>
            </div>
            <div class="info-tile">
              <p class="info-tile__label">发布者</p>
              <p class="info-tile__value">代练 #{{ service.booster_id }}</p>
            </div>
            <div class="info-tile">
              <p class="info-tile__label">平台</p>
              <p class="info-tile__value">{{ getGamePlatformLabel(game?.platform) }}</p>
            </div>
          </div>

          <div class="info-tile mt-6">
            <p class="text-sm font-medium text-primary">服务描述</p>
            <p class="mt-3 text-sm leading-7 text-ink-2">
              {{ service.description || '服务发布者暂时没有补充更多说明。' }}
            </p>
          </div>

          <div class="info-tile mt-6">
            <p class="text-sm font-medium text-primary">标签</p>
            <div class="mt-3 flex flex-wrap gap-2">
              <span
                v-for="tag in (service.tags || serviceTypes)"
                :key="tag"
                class="tag"
              >
                {{ tag }}
              </span>
            </div>
          </div>
        </section>

        <aside class="surface-card p-6 sm:p-8">
          <template v-if="!authStore.isAuthenticated">
            <h2 class="text-2xl font-semibold text-ink-1">先登录再下单</h2>
            <p class="mt-3 text-sm leading-7 text-ink-2">
              服务详情可以先看，但发起订单前需要先登录账号。
            </p>
            <router-link class="btn-primary mt-6" :to="{ name: 'login', query: { redirect: `/services/${service.id}` } }">
              去登录
            </router-link>
          </template>

          <template v-else-if="isOwner">
            <h2 class="text-2xl font-semibold text-ink-1">管理你的服务</h2>

            <div v-if="submitError" class="message-error mt-4">{{ submitError }}</div>
            <div v-if="submitMessage" class="message-success mt-4">{{ submitMessage }}</div>

            <template v-if="editing">
              <div class="mt-6 grid gap-4">
                <div>
                  <label class="label">服务标题</label>
                  <input v-model="editForm.title" type="text" class="input" />
                </div>
                <div>
                  <label class="label">服务类型</label>
                  <select v-model="editForm.service_type" class="input">
                    <option v-for="st in serviceTypes" :key="st" :value="st">{{ st }}</option>
                  </select>
                </div>
                <div>
                  <label class="label">{{ service.price_unit === 'ORDER' ? '每单价格' : '每小时价格' }}</label>
                  <input v-model="editForm.price_per_hour" type="number" min="1" step="0.01" class="input" />
                </div>
                <div>
                  <label class="label">描述</label>
                  <textarea v-model="editForm.description" rows="4" class="input resize-none"></textarea>
                </div>
              </div>
              <div class="mt-4 flex gap-3">
                <button class="btn-primary !px-4 !py-2" :disabled="submitting" @click="handleSaveEdit">
                  {{ submitting ? '保存中...' : '保存修改' }}
                </button>
                <button class="btn-ghost !px-4 !py-2" @click="editing = false">取消</button>
              </div>
            </template>

            <template v-else>
              <p class="mt-3 text-sm leading-7 text-ink-2">这张服务卡片属于你，可以编辑信息。</p>
              <div class="mt-4 flex gap-3">
                <button class="btn-primary !px-4 !py-2" @click="startEdit">编辑服务</button>
                <router-link class="btn-secondary !px-4 !py-2" :to="{ name: 'services' }">返回列表</router-link>
              </div>
            </template>
          </template>

          <template v-else-if="!canOrder">
            <h2 class="text-2xl font-semibold text-ink-1">当前无需下单</h2>
            <p class="mt-3 text-sm leading-7 text-ink-2">
              当前账号身份不适合直接从服务卡片下单。
            </p>
            <router-link class="btn-secondary mt-6" :to="{ name: 'services' }">
              返回服务列表
            </router-link>
          </template>

          <template v-else>
            <h2 class="text-2xl font-semibold text-ink-1">从服务卡片直接下单</h2>
            <p class="mt-3 text-sm leading-7 text-ink-2">
              下单后会直接开聊天。
            </p>

            <div v-if="submitError" class="message-error mt-4">{{ submitError }}</div>
            <div v-if="submitMessage" class="message-success mt-4">{{ submitMessage }}</div>

            <div class="mt-6 grid gap-4">
              <div>
                <label class="label" for="service-order-desc">需求描述</label>
                <textarea id="service-order-desc" v-model="orderForm.description_raw" rows="4" class="input resize-none" placeholder="描述你这次的目标、时间要求和偏好。"></textarea>
              </div>

              <div class="grid gap-4 sm:grid-cols-2">
                <div v-if="service.price_unit !== 'ORDER'">
                  <label class="label" for="service-order-hours">预估时长</label>
                  <input id="service-order-hours" v-model="orderForm.estimated_hours" type="number" min="1" step="0.5" class="input" />
                </div>
                <div>
                  <p class="label">确认支付金额</p>
                  <p class="font-semibold">{{ formatPrice(payable) }}</p>
                </div>
              </div>

              <div class="grid gap-4 sm:grid-cols-2">
                <div>
                  <label class="label" for="service-order-current">当前段位</label>
                  <input id="service-order-current" v-model="orderForm.current_rank" type="text" class="input" placeholder="例如：星耀三" />
                </div>
                <div>
                  <label class="label" for="service-order-target">目标段位</label>
                  <input id="service-order-target" v-model="orderForm.target_rank" type="text" class="input" placeholder="例如：王者" />
                </div>
              </div>

              <div>
                <label class="label" for="service-order-server">区服</label>
                <input id="service-order-server" v-model="orderForm.server" type="text" class="input" placeholder="例如：微信区 / 艾欧尼亚" />
              </div>

              <div>
                <label class="label" for="service-order-notes">补充说明</label>
                <textarea id="service-order-notes" v-model="orderForm.notes" rows="3" class="input resize-none" placeholder="例如：晚上 8 点后开打，希望全程语音沟通。"></textarea>
              </div>
            </div>

            <CouponPicker :key="`${authStore.user?.id}-${service.id}-${couponRevision}`" v-model="coupon" scope="SERVICE" :total="total" @ready="couponReady = $event" />
            <button class="btn-primary mt-6" :disabled="submitting || !validHours || !couponReady || sourceLoading || Boolean(sourceError)" @click="handleOrder">
              {{ submitting ? '正在创建订单...' : '确认从服务卡片下单' }}
            </button>
          </template>
        </aside>
      </div>
    </template>

    <section v-else class="empty-state">
      <div class="empty-state__icon" aria-hidden="true"><Layers :size="22" class="text-ink-3" /></div>
      <h2 class="empty-state__title">服务不存在或暂时不可见</h2>
      <p class="empty-state__copy">这张服务卡片可能已被下架，或者你暂时没有权限查看。</p>
    </section>
  </div>
</template>
