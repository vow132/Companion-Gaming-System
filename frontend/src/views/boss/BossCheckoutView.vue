<script setup>
/**
 * 确认下单：规格 / 数量 / 指定达人（可选）/ 联系方式与游戏信息 / 余额支付。
 * 余额不足时引导去钱包充值；下单成功跳订单详情。
 */
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useAuthStore } from '@/stores/auth'
import { usePurchaseIntent, completePurchase } from '@/utils/purchaseIntent'
import { checkoutDraft, saveCheckoutDraft, clearCheckoutDraft } from '@/utils/checkoutDraft'
import { applyOrderMemory, readOrderMemory, saveOrderMemory } from '@/utils/orderMemory'
import OrderMemoryControls from '@/components/order/OrderMemoryControls.vue'
import api from '@/utils/api'
import { useRoute, useRouter } from 'vue-router'

import BossShell from '@/components/boss/BossShell.vue'
import BottomSheet from '@/components/boss/BottomSheet.vue'
import CouponPicker from '@/components/boss/CouponPicker.vue'
import BxIcon from '@/components/boss/BxIcon.vue'
import { LEVEL_LABEL, WORK_STATUS_LABEL, bossApi, errorText, formatMoney } from '@/api/boss'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()

const product = ref(null)
const wallet = ref(null)
const candidates = ref([])
const productLoading = ref(true)
const productError = ref('')
const walletState = ref('loading')
const boosterState = ref('loading')
const submitting = ref(false)
const error = ref('')
const pickerOpen = ref(false)
const couponRevision = ref(0)
const sourceOrderId = ref(null)
const sourceLoading = ref(false)
const sourceError = ref('')
const memoryEnabled = ref(readOrderMemory(auth.user?.id).enabled)
const memoryFilled = ref(false)

const form = reactive({
  sku_id: route.query.sku ? Number(route.query.sku) : null,
  quantity: 1,
  designated_booster_id: route.query.booster ? Number(route.query.booster) : null,
  boss_contact: '',
  server: '',
  game_account: '',
  game_password: '',
  notes: '',
})

const sku = computed(() => product.value?.skus.find((item) => item.id === form.sku_id) || null)
// 每日限购按件数计：数量上限 = min(99, 今日剩余可购件数)
const maxQuantity = computed(() => {
  const p = product.value
  const remaining = p?.daily_limit ? p.daily_limit - Number(p.today_ordered || 0) : 99
  const cents = Math.round(Number(sku.value?.price || 0) * 100)
  const maxByPrice = cents > 0 ? Math.floor(10000000 / cents) : 99
  return Math.max(0, Math.min(99, remaining, maxByPrice))
})
const total = computed(() => (sku.value ? Number(sku.value.price) * form.quantity : 0))
// 优惠券：平台补贴优惠部分，老板只付差价
const coupon = ref(null)
const couponReady = ref(false)
const discount = computed(() => Math.min(Number(coupon.value?.discount || 0), total.value))
const payable = computed(() => Math.max(0, Math.round((total.value - discount.value) * 100) / 100))
const balance = computed(() => wallet.value ? Number(wallet.value.available_balance) : null)
const shortfall = computed(() => balance.value === null ? null : Math.max(0, Math.round((payable.value - balance.value) * 100) / 100))
const eligible = computed(() =>
  candidates.value.filter((b) => b.work_status !== 'RESTING' && (sku.value?.required_level !== 'ACE' || b.booster_level === 'ACE')),
)
const designated = computed(() => candidates.value.find((b) => b.id === form.designated_booster_id) || null)
const paymentIssue = computed(() => {
  if (sourceLoading.value) return { text: '正在核对原订单', target: 'checkout-product' }
  if (sourceError.value) return { text: sourceError.value, target: 'checkout-product' }
  if (productLoading.value || !product.value) return { text: '等待读取商品', target: 'checkout-product' }
  if (!sku.value) return { text: '暂无可购买的规格', target: 'checkout-product' }
  if (!maxQuantity.value) return { text: '今日已达限购', target: 'checkout-quantity' }
  if (form.quantity > maxQuantity.value) {
    return { text: `此规格最多 ${maxQuantity.value} 件，请减少数量`, target: 'checkout-quantity' }
  }
  if (!Number.isInteger(form.quantity) || form.quantity < 1) {
    return { text: '请选择购买数量', target: 'checkout-quantity' }
  }
  if (walletState.value === 'error') return { text: '请重新读取余额', target: 'checkout-wallet-retry' }
  if (form.designated_booster_id) {
    if (boosterState.value === 'loading') return { text: '正在核对指定达人', target: 'checkout-booster' }
    if (boosterState.value === 'error') return { text: '请重试或取消指定达人', target: 'checkout-booster' }
    if (!eligible.value.some((b) => b.id === form.designated_booster_id)) {
      return { text: '请更换或取消指定达人', target: 'checkout-booster' }
    }
  }
  if (!form.boss_contact.trim()) return { text: '请填写联系方式', target: 'checkout-contact' }
  if (!couponReady.value) return { text: '请核对优惠券', target: 'checkout-coupon' }
  if (balance.value === null) return { text: '正在读取余额', target: 'checkout-wallet' }
  if (shortfall.value > 0) return { text: `余额还差 ¥${formatMoney(shortfall.value)}，去充值`, target: 'checkout-recharge' }
  return null
})
const canSubmit = computed(() => !submitting.value && !paymentIssue.value)

function showPaymentIssue() {
  const id = paymentIssue.value?.target
  if (id === 'checkout-recharge') { goRecharge(); return }
  const target = document.getElementById(id)
  if (target) {
    target.focus({ preventScroll: true })
    target.scrollIntoView({ block: 'center' })
  }
}

function goRecharge() {
  saveCheckoutDraft(auth.user.id, product.value.id, form, coupon.value?.id, sourceOrderId.value)
  router.push({ name: 'wallet', query: { recharge: '1', amount: Math.ceil(shortfall.value), checkout: String(product.value.id) } })
}

async function submit() {
  if (!canSubmit.value) return
  submitting.value = true
  error.value = ''
  const buyerId = auth.user.id
  const session = auth.getSessionContext()
  try {
    const order = await bossApi.orderProduct(product.value.id, {
      checkout: usePurchaseIntent(auth.user.id, 'product', product.value.id, sku.value.price, payable.value),
      source_order_id: sourceOrderId.value,
      sku_id: form.sku_id,
      quantity: form.quantity,
      designated_booster_id: form.designated_booster_id || undefined,
      boss_contact: form.boss_contact.trim(),
      server: form.server || undefined,
      game_account: form.game_account || undefined,
      game_password: form.game_password || undefined,
      notes: form.notes || undefined,
      coupon_id: coupon.value?.id || undefined,
    })
    if (!activePage || !auth.isCurrentSession(session, { requireSameToken: false })) return
    saveOrderMemory(buyerId, form)
    completePurchase(auth.user.id, 'product', product.value.id)
    clearCheckoutDraft()
    router.replace({ name: 'order-detail', params: { id: order.id }, query: { created: 1 } })
  } catch (e) {
    if (!activePage || !auth.isCurrentSession(session, { requireSameToken: false })) return
    const detail = e.original?.response?.data?.detail
    if (detail?.code === 'checkout_changed' && detail.order_id) {
      completePurchase(auth.user.id, 'product', product.value.id)
      router.replace({ name: 'order-detail', params: { id: detail.order_id } })
      return
    }
    error.value = errorText(e, '下单失败，请稍后重试')
    if (detail?.code === 'quote_changed') {
      couponRevision.value += 1
      await loadProduct()
    }
  } finally {
    submitting.value = false
  }
}

let activePage = true
onBeforeUnmount(() => { activePage = false })

async function loadProduct() {
  productLoading.value = true
  productError.value = ''
  try {
    const p = await bossApi.product(route.params.id)
    if (!activePage) return
    product.value = p
    if (!p.skus.some((s) => s.id === form.sku_id) && p.skus.length) form.sku_id = p.skus[0].id
  } catch (e) {
    product.value = null
    productError.value = errorText(e, '暂时无法读取商品')
  } finally {
    productLoading.value = false
  }
}

async function loadWallet() {
  walletState.value = 'loading'
  try {
    const result = await bossApi.wallet()
    if (result?.available_balance == null || !Number.isFinite(Number(result.available_balance))) {
      walletState.value = 'error'
      return
    }
    wallet.value = result
    walletState.value = 'ready'
  } catch {
    walletState.value = 'error'
  }
}

async function loadBoosters() {
  boosterState.value = 'loading'
  const productId = Number(route.params.id)
  try {
    const list = await bossApi.boosters({ product_id: productId, page_size: 50 })
    if (!activePage) return
    candidates.value = list.items
    if (form.designated_booster_id && !designated.value) {
      // 从达人主页进入时，已指定的人可能不在第一页。
      try {
        const profile = await bossApi.booster(form.designated_booster_id)
        if (profile.services?.some((s) => s.kind === 'PRODUCT' && s.id === productId)) candidates.value.push(profile)
      } catch (e) {
        if (e?.status !== 404 && form.designated_booster_id) throw e
      }
    }
    boosterState.value = 'ready'
  } catch {
    boosterState.value = 'error'
  }
}

onMounted(() => {
  const draft = checkoutDraft(auth.user?.id)
  let pendingSource = route.query.source_order_id
  if (route.query.resume === '1' && draft?.productId === Number(route.params.id)) {
    Object.assign(form, draft.form)
    if (draft.couponId) coupon.value = { id: draft.couponId }
    pendingSource ||= draft.sourceOrderId
  } else {
    memoryFilled.value = applyOrderMemory(auth.user?.id, form)
  }
  if (pendingSource) loadSourceOrder(pendingSource)
  loadProduct()
  loadWallet()
  loadBoosters()
})

async function loadSourceOrder(pendingSource) {
  sourceLoading.value = true
  sourceError.value = ''
  const session = auth.getSessionContext()
  try {
    const id = Number(pendingSource)
    if (!Number.isSafeInteger(id) || id <= 0) throw Error('原订单编号无效')
    const { data } = await api.get(`/orders/${id}`)
    if (!activePage || !auth.isCurrentSession(session, { requireSameToken: false })) return
    if (Number(data.user_id) !== Number(auth.user?.id) || Number(data.product_id) !== Number(route.params.id)) throw Error('原订单与当前商品不匹配')
    sourceOrderId.value = data.id
    if (route.query.resume !== '1') {
      if (!form.boss_contact || memoryFilled.value) form.boss_contact = data.boss_contact || form.boss_contact
      if (!form.server || memoryFilled.value) form.server = data.server || form.server
      if (!form.notes) form.notes = data.notes || ''
    }
    memoryFilled.value = false
  } catch (e) { if (activePage && auth.isCurrentSession(session, { requireSameToken: false })) sourceError.value = e.message || '无法读取原订单' }
  finally { sourceLoading.value = false }
}

function clearRememberedFields() {
  if (memoryFilled.value) { form.boss_contact = ''; form.server = '' }
  memoryFilled.value = false
}
watch(() => auth.user?.id, () => {
  form.boss_contact = ''; form.server = ''; form.game_account = ''; form.game_password = ''; form.notes = ''
  sourceOrderId.value = null
  memoryEnabled.value = readOrderMemory(auth.user?.id).enabled
})
</script>

<template>
  <BossShell title="确认下单" hide-tabbar>
    <div class="bx-container max-w-3xl pb-36 pt-4 md:pb-16 md:pt-12">
      <h1 class="bx-display hidden text-5xl md:block">确认下单</h1>

      <div v-if="productLoading" class="mt-6 space-y-3" aria-busy="true" aria-label="正在读取商品">
        <div v-for="n in 3" :key="n" class="bx-skeleton h-28" />
      </div>

      <template v-else-if="product">
        <!-- 商品 -->
        <section id="checkout-product" class="checkout-section mt-0 md:mt-8" tabindex="-1">
          <p v-if="sourceOrderId" class="mb-3 text-xs bx-muted">续单来自订单 #{{ sourceOrderId }}，本次按当前商品价格和优惠重新计算。</p>
          <p class="bx-eyebrow">服务</p>
          <p class="mt-2 text-[17px] font-semibold leading-snug">{{ product.title }}</p>
          <div class="mt-4 grid grid-cols-2 gap-2">
            <button
              v-for="item in product.skus"
              :key="item.id"
              type="button"
              class="opt"
              :class="{ 'opt--active': form.sku_id === item.id }"
              :aria-pressed="form.sku_id === item.id"
              @click="form.sku_id = item.id"
            >
              <span class="text-sm font-semibold">{{ item.name }}</span>
              <span class="bx-num text-sm" style="color: var(--bx-accent)">¥{{ formatMoney(item.price) }}</span>
            </button>
          </div>
          <div id="checkout-quantity" class="mt-4 flex items-center justify-between" tabindex="-1">
            <span class="text-sm bx-muted">数量</span>
            <div class="stepper">
              <button type="button" :disabled="form.quantity <= 1" aria-label="减少" @click="form.quantity -= 1">−</button>
              <span class="bx-num w-8 text-center">{{ form.quantity }}</span>
              <button type="button" :disabled="form.quantity >= maxQuantity" aria-label="增加" @click="form.quantity += 1">+</button>
            </div>
          </div>
        </section>

        <!-- 指定达人 -->
        <section id="checkout-booster" class="checkout-section" tabindex="-1">
          <div class="flex items-center justify-between">
            <div>
              <p class="bx-eyebrow">达人</p>
              <p class="mt-2 text-sm bx-muted">不指定时订单进入大厅，由符合条件的达人抢单</p>
            </div>
            <button v-if="boosterState === 'ready'" type="button" class="bx-btn bx-btn-ghost bx-btn-sm" @click="pickerOpen = true">
              {{ designated ? '更换' : '指定达人' }}
            </button>
          </div>
          <div v-if="boosterState !== 'ready'" class="mt-3 text-sm bx-muted" role="status">
            <p>{{ boosterState === 'loading' ? '正在读取可选达人…' : '暂时无法选择达人' }}</p>
            <button v-if="boosterState === 'error'" type="button" class="retry-link" @click="loadBoosters">重试达人列表</button>
            <button v-if="form.designated_booster_id" type="button" class="retry-link" @click="form.designated_booster_id = null">取消指定，交给大厅</button>
          </div>
          <p v-else-if="form.designated_booster_id && !eligible.some((b) => b.id === form.designated_booster_id)" class="mt-3 text-sm" role="alert">
            该达人当前无法接此规格，请更换达人或
            <button type="button" class="underline" @click="form.designated_booster_id = null">取消指定</button>。
          </p>
          <div v-if="boosterState === 'ready' && designated" class="picked mt-4">
            <span class="picked__avatar">{{ designated.username.slice(0, 1) }}</span>
            <div class="min-w-0 flex-1">
              <p class="truncate font-semibold">{{ designated.username }}</p>
              <p class="mt-0.5 text-xs bx-muted">{{ LEVEL_LABEL[designated.booster_level] }} · {{ WORK_STATUS_LABEL[designated.work_status] }}</p>
            </div>
            <button type="button" class="text-xs bx-muted underline" @click="form.designated_booster_id = null">不指定</button>
          </div>
        </section>

        <!-- 信息 -->
        <section class="checkout-section space-y-4">
          <p class="bx-eyebrow">游戏信息</p>
          <label class="block">
            <span class="bx-field-label">联系方式 <span style="color: var(--bx-accent)">*</span></span>
            <input id="checkout-contact" v-model="form.boss_contact" class="bx-input" required maxlength="64" placeholder="游戏 ID / 微信，方便达人联系你" />
          </label>
          <label class="block">
            <span class="bx-field-label">区服</span>
            <input v-model="form.server" class="bx-input" maxlength="50" placeholder="例如：QQ 区 / 微信区" />
          </label>
          <details>
            <summary class="cursor-pointer text-sm bx-muted">代打账号资料（选填）</summary>
            <div class="mt-3 grid gap-4 md:grid-cols-2">
              <label class="block">
                <span class="bx-field-label">游戏账号</span>
                <input v-model="form.game_account" class="bx-input" maxlength="255" autocomplete="off" />
              </label>
              <label class="block">
                <span class="bx-field-label">游戏密码（加密保存，仅接单达人可见）</span>
                <input v-model="form.game_password" type="password" class="bx-input" maxlength="100" autocomplete="new-password" />
              </label>
            </div>
          </details>
          <p v-if="route.query.resume === '1'" class="text-xs bx-muted">如需代打，请展开账号资料重新填写账号和密码。</p>
          <label class="block">
            <span class="bx-field-label">备注</span>
            <textarea v-model="form.notes" class="bx-input min-h-[96px] resize-none" maxlength="1000" placeholder="想打的地图、时间安排等" />
          </label>
          <OrderMemoryControls v-model="memoryEnabled" :user-id="auth.user?.id || 0" @cleared="clearRememberedFields" />
        </section>

        <!-- 支付 -->
        <section class="checkout-section">
          <p class="bx-eyebrow">支付</p>
          <div id="checkout-wallet" class="mt-4 flex items-center justify-between gap-3 text-sm" tabindex="-1">
            <span class="bx-muted">账户余额</span>
            <span v-if="walletState === 'ready'" class="bx-num">¥{{ formatMoney(balance) }}</span>
            <span v-else-if="walletState === 'loading'" role="status">正在读取…</span>
            <span v-else role="status">余额暂时无法读取
              <button id="checkout-wallet-retry" type="button" class="retry-link" @click="loadWallet">重试</button>
            </span>
          </div>
          <div class="mt-2 flex items-center justify-between text-sm">
            <span class="bx-muted">订单金额</span>
            <span class="bx-num">¥{{ formatMoney(total) }}</span>
          </div>
          <div id="checkout-coupon" class="mt-2" tabindex="-1">
            <CouponPicker :key="couponRevision" v-model="coupon" scope="PRODUCT" :total="total" @ready="couponReady = $event" />
          </div>
          <div class="mt-2 flex items-center justify-between text-sm">
            <span class="bx-muted">本单实付（托管）</span>
            <span class="bx-num font-semibold">¥{{ formatMoney(payable) }}</span>
          </div>
          <div v-if="couponReady && shortfall > 0" class="warn mt-4">
            <span>余额还差 ¥{{ formatMoney(shortfall) }}，充值后即可下单</span>
            <button id="checkout-recharge" type="button" class="bx-btn bx-btn-accent bx-btn-sm" @click="goRecharge">去充值</button>
          </div>
        </section>

        <p v-if="error" class="mt-4 rounded-xl px-4 py-3 text-sm" style="color: var(--bx-danger); background: var(--bx-accent-soft)" role="alert">{{ error }}</p>

        <div class="pay-bar">
          <div class="bx-container flex max-w-3xl items-center gap-4 md:px-0">
            <div class="flex-1">
              <p class="text-xs bx-faint">实付<template v-if="discount > 0"> · 已优惠 ¥{{ formatMoney(discount) }}</template></p>
              <p class="flex items-baseline gap-0.5"><span class="bx-price text-lg">¥</span><span class="bx-price text-4xl">{{ formatMoney(payable) }}</span></p>
            </div>
            <div class="flex flex-col items-end">
              <button type="button" class="bx-btn bx-btn-primary min-w-[150px]" :disabled="!canSubmit" :aria-describedby="paymentIssue ? 'payment-issue' : undefined" @click="submit">
                {{ submitting ? '提交中…' : '确认支付' }}
              </button>
              <div id="payment-issue" aria-live="polite">
                <button v-if="paymentIssue && !submitting" type="button" class="payment-help" @click="showPaymentIssue">{{ paymentIssue.text }}</button>
              </div>
            </div>
          </div>
        </div>
      </template>

      <div v-else class="py-20 text-center bx-muted" role="status">
        <p>{{ productError }}</p>
        <button type="button" class="retry-link" @click="loadProduct">重新读取商品</button>
      </div>
    </div>

    <BottomSheet :open="pickerOpen" title="指定达人" @close="pickerOpen = false">
      <p v-if="!eligible.length" class="py-10 text-center text-sm bx-muted">暂时没有可接此规格的达人，可以不指定，直接进入大厅</p>
      <ul v-else class="space-y-2">
        <li v-for="booster in eligible" :key="booster.id">
          <button
            type="button"
            class="picked w-full text-left"
            :class="{ 'picked--active': form.designated_booster_id === booster.id }"
            @click="form.designated_booster_id = booster.id; pickerOpen = false"
          >
            <span class="picked__avatar">{{ booster.username.slice(0, 1) }}</span>
            <div class="min-w-0 flex-1">
              <p class="truncate font-semibold">{{ booster.username }}</p>
              <p class="mt-0.5 text-xs bx-muted bx-num">{{ LEVEL_LABEL[booster.booster_level] }} · 完成 {{ booster.completed_orders }} 单</p>
            </div>
            <span class="bx-status" :class="`bx-status-${booster.work_status}`">{{ WORK_STATUS_LABEL[booster.work_status] }}</span>
          </button>
        </li>
      </ul>
      <template #footer>
        <button type="button" class="bx-btn bx-btn-ghost bx-btn-block" @click="form.designated_booster_id = null; pickerOpen = false">
          <BxIcon name="bolt" :size="16" />不指定，交给大厅抢单
        </button>
      </template>
    </BottomSheet>
  </BossShell>
</template>

<style scoped>
.checkout-section {
  margin-top: 12px;
  padding: 20px;
  border-radius: 22px;
  background: var(--bx-surface);
  border: 1px solid var(--bx-line);
}
.retry-link, .payment-help { padding: 6px 4px; text-decoration: underline; text-underline-offset: 3px; }
.payment-help { font-size: 13px; color: var(--bx-ink-2); text-align: end; }
.opt {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-height: 48px;
  padding: 0 14px;
  border-radius: 14px;
  border: 1px solid var(--bx-line-strong);
  transition: all 0.2s;
}
.opt--active { border-color: var(--bx-accent); background: var(--bx-accent-soft); }
.stepper {
  display: inline-flex;
  align-items: center;
  height: 38px;
  border-radius: 999px;
  border: 1px solid var(--bx-line-strong);
}
.stepper button { width: 38px; height: 38px; font-size: 18px; color: var(--bx-ink-2); }
.stepper button:disabled { opacity: 0.35; }
.picked {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px;
  border-radius: 16px;
  border: 1px solid var(--bx-line);
  background: var(--bx-surface-2);
}
.picked--active { border-color: var(--bx-accent); }
.picked__avatar {
  display: inline-flex;
  height: 40px;
  width: 40px;
  flex-shrink: 0;
  align-items: center;
  justify-content: center;
  border-radius: 12px;
  font-family: var(--bx-font-display);
  font-size: 20px;
  background: var(--bx-accent-soft);
}
.warn {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 14px;
  border-radius: 14px;
  font-size: 13px;
  color: var(--bx-accent);
  background: var(--bx-accent-soft);
}
.pay-bar {
  position: fixed;
  left: 0;
  right: 0;
  bottom: 0;
  z-index: 40;
  padding: 12px 0 calc(12px + env(safe-area-inset-bottom));
  background: var(--bx-glass);
  backdrop-filter: blur(18px);
  -webkit-backdrop-filter: blur(18px);
  border-top: 1px solid var(--bx-line);
}
@media (min-width: 768px) {
  .pay-bar { position: static; margin-top: 16px; padding: 20px; border-radius: 22px; border: 1px solid var(--bx-line); background: var(--bx-surface); backdrop-filter: none; }
}
</style>
