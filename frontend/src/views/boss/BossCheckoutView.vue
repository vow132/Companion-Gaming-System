<script setup>
/**
 * 确认下单：规格 / 数量 / 指定达人（可选）/ 联系方式与游戏信息 / 余额支付。
 * 余额不足时引导去钱包充值；下单成功跳订单详情。
 */
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { useAuthStore } from '@/stores/auth'
import { usePurchaseIntent, completePurchase } from '@/utils/purchaseIntent'
import { checkoutDraft, saveCheckoutDraft, clearCheckoutDraft } from '@/utils/checkoutDraft'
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
const loading = ref(true)
const submitting = ref(false)
const error = ref('')
const pickerOpen = ref(false)
const couponRevision = ref(0)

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
const balance = computed(() => Number(wallet.value?.available_balance ?? 0))
const shortfall = computed(() => Math.max(0, Math.round((payable.value - balance.value) * 100) / 100))
const eligible = computed(() =>
  candidates.value.filter((b) => b.work_status !== 'RESTING' && (sku.value?.required_level !== 'ACE' || b.booster_level === 'ACE')),
)
const designated = computed(() => candidates.value.find((b) => b.id === form.designated_booster_id) || null)
const canSubmit = computed(() =>
  !loading.value && couponReady.value && wallet.value && !!sku.value && form.boss_contact.trim() && shortfall.value === 0
  && Number.isInteger(form.quantity) && form.quantity > 0 && form.quantity <= maxQuantity.value
  && (!form.designated_booster_id || eligible.value.some((b) => b.id === form.designated_booster_id))
  && !submitting.value,
)

function goRecharge() {
  saveCheckoutDraft(auth.user.id, product.value.id, form, coupon.value?.id)
  router.push({ name: 'wallet', query: { recharge: '1', amount: Math.ceil(shortfall.value), checkout: String(product.value.id) } })
}

async function submit() {
  if (!canSubmit.value) return
  submitting.value = true
  error.value = ''
  try {
    const order = await bossApi.orderProduct(product.value.id, {
      checkout: usePurchaseIntent(auth.user.id, 'product', product.value.id, sku.value.price, payable.value),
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
    if (!activePage) return
    completePurchase(auth.user.id, 'product', product.value.id)
    clearCheckoutDraft()
    router.replace({ name: 'order-detail', params: { id: order.id }, query: { created: 1 } })
  } catch (e) {
    if (!activePage) return
    const detail = e.original?.response?.data?.detail
    if (detail?.code === 'checkout_changed' && detail.order_id) {
      completePurchase(auth.user.id, 'product', product.value.id)
      router.replace({ name: 'order-detail', params: { id: detail.order_id } })
      return
    }
    error.value = errorText(e, '下单失败，请稍后重试')
    if (detail?.code === 'quote_changed') {
      couponRevision.value += 1
      try { product.value = await bossApi.product(product.value.id) }
      catch { error.value = '报价已变更，请刷新页面查看最新金额。' }
    }
  } finally {
    submitting.value = false
  }
}

let activePage = true
onBeforeUnmount(() => { activePage = false })
onMounted(async () => {
  try {
    const draft = checkoutDraft(auth.user?.id)
    const restore = route.query.resume === '1' && draft?.productId === Number(route.params.id)
    if (restore) {
      Object.assign(form, draft.form)
      if (draft.couponId) coupon.value = { id: draft.couponId }
    }
    const [p, w, list] = await Promise.all([
      bossApi.product(route.params.id),
      bossApi.wallet(),
      bossApi.boosters({ product_id: route.params.id, page_size: 50 }),
    ])
    product.value = p
    wallet.value = w
    candidates.value = list.items
    if (!p.skus.some((s) => s.id === form.sku_id) && p.skus.length) form.sku_id = p.skus[0].id
    if (form.designated_booster_id && !designated.value) {
      const profile = await bossApi.booster(form.designated_booster_id).catch(() => null)
      if (profile?.services.some((s) => s.kind === 'PRODUCT' && s.id === p.id)) candidates.value.push(profile)
    }
  } catch (e) {
    error.value = errorText(e, '服务不存在或已下架')
  } finally {
    loading.value = false
  }
})
</script>

<template>
  <BossShell title="确认下单" hide-tabbar>
    <div class="bx-container max-w-3xl pb-36 pt-4 md:pb-16 md:pt-12">
      <h1 class="bx-display hidden text-5xl md:block">确认下单</h1>

      <div v-if="loading" class="mt-6 space-y-3">
        <div v-for="n in 3" :key="n" class="bx-skeleton h-28" />
      </div>

      <template v-else-if="product">
        <!-- 商品 -->
        <section class="block mt-0 md:mt-8">
          <p class="bx-eyebrow">服务</p>
          <p class="mt-2 text-[17px] font-semibold leading-snug">{{ product.title }}</p>
          <div class="mt-4 grid grid-cols-2 gap-2">
            <button
              v-for="item in product.skus"
              :key="item.id"
              type="button"
              class="opt"
              :class="{ 'opt--active': form.sku_id === item.id }"
              @click="form.sku_id = item.id"
            >
              <span class="text-sm font-semibold">{{ item.name }}</span>
              <span class="bx-num text-sm" style="color: var(--bx-accent)">¥{{ formatMoney(item.price) }}</span>
            </button>
          </div>
          <div class="mt-4 flex items-center justify-between">
            <span class="text-sm bx-muted">数量</span>
            <div class="stepper">
              <button type="button" :disabled="form.quantity <= 1" aria-label="减少" @click="form.quantity -= 1">−</button>
              <span class="bx-num w-8 text-center">{{ form.quantity }}</span>
              <button type="button" :disabled="form.quantity >= maxQuantity" aria-label="增加" @click="form.quantity += 1">+</button>
            </div>
          </div>
        </section>

        <!-- 指定达人 -->
        <section class="block">
          <div class="flex items-center justify-between">
            <div>
              <p class="bx-eyebrow">达人</p>
              <p class="mt-2 text-sm bx-muted">不指定时订单进入大厅，由符合条件的达人抢单</p>
            </div>
            <button type="button" class="bx-btn bx-btn-ghost bx-btn-sm" @click="pickerOpen = true">
              {{ designated ? '更换' : '指定达人' }}
            </button>
          </div>
          <p v-if="form.designated_booster_id && !eligible.some((b) => b.id === form.designated_booster_id)" class="mt-3 text-sm" role="alert">
            该达人当前无法接此规格，请更换达人或
            <button type="button" class="underline" @click="form.designated_booster_id = null">取消指定</button>。
          </p>
          <div v-if="designated" class="picked mt-4">
            <span class="picked__avatar">{{ designated.username.slice(0, 1) }}</span>
            <div class="min-w-0 flex-1">
              <p class="truncate font-semibold">{{ designated.username }}</p>
              <p class="mt-0.5 text-xs bx-muted">{{ LEVEL_LABEL[designated.booster_level] }} · {{ WORK_STATUS_LABEL[designated.work_status] }}</p>
            </div>
            <button type="button" class="text-xs bx-muted underline" @click="form.designated_booster_id = null">不指定</button>
          </div>
        </section>

        <!-- 信息 -->
        <section class="block space-y-4">
          <p class="bx-eyebrow">游戏信息</p>
          <label class="block">
            <span class="bx-field-label">联系方式 <span style="color: var(--bx-accent)">*</span></span>
            <input v-model="form.boss_contact" class="bx-input" maxlength="64" placeholder="游戏 ID / 微信，方便达人联系你" />
          </label>
          <label class="block">
            <span class="bx-field-label">区服</span>
            <input v-model="form.server" class="bx-input" maxlength="50" placeholder="例如：QQ 区 / 微信区" />
          </label>
          <div class="grid gap-4 md:grid-cols-2">
            <label class="block">
              <span class="bx-field-label">游戏账号（代打时填写）</span>
              <input v-model="form.game_account" class="bx-input" maxlength="255" autocomplete="off" />
            </label>
            <label class="block">
              <span class="bx-field-label">游戏密码（加密保存，仅接单达人可见）</span>
              <input v-model="form.game_password" type="password" class="bx-input" maxlength="100" autocomplete="new-password" />
            </label>
          </div>
          <p v-if="route.query.resume === '1'" class="text-xs bx-muted">游戏账号和密码需重新填写。</p>
          <label class="block">
            <span class="bx-field-label">备注</span>
            <textarea v-model="form.notes" class="bx-input min-h-[96px] resize-none" maxlength="1000" placeholder="想打的地图、时间安排等" />
          </label>
        </section>

        <!-- 支付 -->
        <section class="block">
          <p class="bx-eyebrow">支付</p>
          <div class="mt-4 flex items-center justify-between text-sm">
            <span class="bx-muted">账户余额</span>
            <span class="bx-num">¥{{ formatMoney(balance) }}</span>
          </div>
          <div class="mt-2 flex items-center justify-between text-sm">
            <span class="bx-muted">订单金额</span>
            <span class="bx-num">¥{{ formatMoney(total) }}</span>
          </div>
          <div class="mt-2">
            <CouponPicker :key="couponRevision" v-model="coupon" scope="PRODUCT" :total="total" @ready="couponReady = $event" />
          </div>
          <div class="mt-2 flex items-center justify-between text-sm">
            <span class="bx-muted">本单实付（托管）</span>
            <span class="bx-num font-semibold">¥{{ formatMoney(payable) }}</span>
          </div>
          <div v-if="shortfall > 0" class="warn mt-4">
            <span>余额还差 ¥{{ formatMoney(shortfall) }}，充值后即可下单</span>
            <button type="button" class="bx-btn bx-btn-accent bx-btn-sm" @click="goRecharge">去充值</button>
          </div>
        </section>

        <p v-if="error" class="mt-4 rounded-xl px-4 py-3 text-sm" style="color: var(--bx-danger); background: var(--bx-accent-soft)" role="alert">{{ error }}</p>

        <div class="pay-bar">
          <div class="bx-container flex max-w-3xl items-center gap-4 md:px-0">
            <div class="flex-1">
              <p class="text-xs bx-faint">实付<template v-if="discount > 0"> · 已优惠 ¥{{ formatMoney(discount) }}</template></p>
              <p class="flex items-baseline gap-0.5"><span class="bx-price text-lg">¥</span><span class="bx-price text-4xl">{{ formatMoney(payable) }}</span></p>
            </div>
            <button type="button" class="bx-btn bx-btn-primary min-w-[150px]" :disabled="!canSubmit" @click="submit">
              {{ maxQuantity === 0 ? '今日已达限购' : submitting ? '提交中…' : '确认支付' }}
            </button>
          </div>
        </div>
      </template>

      <p v-else class="py-20 text-center bx-muted">{{ error }}</p>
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
.block {
  margin-top: 12px;
  padding: 20px;
  border-radius: 22px;
  background: var(--bx-surface);
  border: 1px solid var(--bx-line);
}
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
