<script setup>
/** 我的优惠券 + 领券中心（GET /marketing/coupons、/marketing/coupon-center，POST 领取）。 */
import { computed, onMounted, ref } from 'vue'

import BossShell from '@/components/boss/BossShell.vue'
import EmptyState from '@/components/boss/EmptyState.vue'
import api from '@/utils/api'
import { formatDateTime } from '@/utils/display'

const TABS = [
  { key: 'UNUSED', label: '可用' },
  { key: 'USED', label: '已使用' },
  { key: 'EXPIRED', label: '已过期' },
]
const SCOPE_TEXT = { ALL: '全部订单可用', PRODUCT: '平台商品可用', CUSTOM: '自定义发单可用', SERVICE: '达人服务卡可用' }

const tab = ref('UNUSED')
const coupons = ref([])
const center = ref([])
const loading = ref(true)
const claiming = ref(null)
const message = ref({ type: '', text: '' })

const visible = computed(() => coupons.value.filter((c) => c.status === tab.value))
const counts = computed(() => Object.fromEntries(TABS.map((t) => [t.key, coupons.value.filter((c) => c.status === t.key).length])))

function yuan(value) {
  const n = Number(value || 0)
  return Number.isInteger(n) ? String(n) : n.toFixed(2)
}
function rule(item) {
  return Number(item.min_order_amount) > 0 ? `满 ${yuan(item.min_order_amount)} 可用` : '无门槛'
}
function canClaim(item) {
  return item.claimed < item.per_user_limit && (item.remaining == null || item.remaining > 0)
}

async function load() {
  loading.value = true
  try {
    const [mine, list] = await Promise.all([api.get('/marketing/coupons'), api.get('/marketing/coupon-center')])
    coupons.value = mine.data
    center.value = list.data
  } catch (err) {
    message.value = { type: 'error', text: err.message || '加载失败' }
  } finally {
    loading.value = false
  }
}

async function claim(item) {
  claiming.value = item.template_id
  message.value = { type: '', text: '' }
  try {
    await api.post(`/marketing/coupon-center/${item.template_id}/claim`)
    message.value = { type: 'success', text: `已领取「${item.name}」` }
    tab.value = 'UNUSED'
    await load()
  } catch (err) {
    message.value = { type: 'error', text: err.message || '领取失败' }
  } finally {
    claiming.value = null
  }
}

onMounted(load)
</script>

<template>
  <BossShell title="我的优惠券">
    <div class="bx-container max-w-3xl pb-10 pt-4 md:pt-10">
      <h1 class="bx-display hidden text-5xl md:block">我的优惠券</h1>
      <p v-if="message.text" class="msg mt-4" :class="message.type === 'success' ? 'msg--ok' : 'msg--err'" role="status">{{ message.text }}</p>

      <section v-if="center.length" class="mt-4 md:mt-8">
        <p class="bx-eyebrow">领券中心</p>
        <ul class="mt-3 grid gap-3 sm:grid-cols-2">
          <li v-for="item in center" :key="item.template_id" class="coupon">
            <div class="coupon__amount bx-num"><span class="text-base">¥</span>{{ yuan(item.discount_amount) }}</div>
            <div class="min-w-0 flex-1">
              <p class="truncate font-semibold">{{ item.name }}</p>
              <p class="mt-0.5 text-xs bx-muted">{{ rule(item) }} · {{ SCOPE_TEXT[item.scope] }}<template v-if="item.first_order_only"> · 仅限首单</template></p>
              <p class="mt-0.5 text-xs bx-faint">领取后 {{ item.valid_days }} 天有效<template v-if="item.remaining != null"> · 剩 {{ item.remaining }} 张</template></p>
            </div>
            <button
              type="button"
              class="bx-btn bx-btn-sm"
              :class="canClaim(item) ? 'bx-btn-primary' : 'bx-btn-ghost'"
              :disabled="!canClaim(item) || claiming === item.template_id"
              @click="claim(item)"
            >{{ item.claimed >= item.per_user_limit ? '已领取' : (item.remaining === 0 ? '已领完' : '领取') }}</button>
          </li>
        </ul>
      </section>

      <section class="mt-6">
        <div class="flex gap-2" role="tablist">
          <button
            v-for="t in TABS"
            :key="t.key"
            type="button"
            role="tab"
            class="bx-chip"
            :class="{ 'bx-chip-active': tab === t.key }"
            :aria-selected="tab === t.key"
            @click="tab = t.key"
          >{{ t.label }}<span class="bx-num">{{ counts[t.key] }}</span></button>
        </div>
        <div v-if="loading" class="mt-4 space-y-3"><div v-for="n in 2" :key="n" class="bx-skeleton h-24" /></div>
        <EmptyState v-else-if="!visible.length" class="mt-6" :title="tab === 'UNUSED' ? '暂无可用优惠券' : '这里还没有券'" hint="下单时可在费用里选择可用的优惠券" />
        <ul v-else class="mt-4 space-y-3">
          <li v-for="c in visible" :key="c.id" class="coupon" :class="{ 'coupon--off': c.status !== 'UNUSED' }">
            <div class="coupon__amount bx-num"><span class="text-base">¥</span>{{ yuan(c.discount_amount) }}</div>
            <div class="min-w-0 flex-1">
              <p class="truncate font-semibold">{{ c.name }}</p>
              <p class="mt-0.5 text-xs bx-muted">{{ rule(c) }} · {{ SCOPE_TEXT[c.scope] }}<template v-if="c.first_order_only"> · 仅限首单</template></p>
              <p class="mt-0.5 text-xs bx-faint">
                <template v-if="c.status === 'USED'">
                  已用于订单
                  <router-link
                    v-if="c.order_id"
                    :to="{ name: 'order-detail', params: { id: c.order_id } }"
                    class="bx-num underline decoration-dotted underline-offset-2 transition-colors hover:text-[color:var(--bx-accent)]"
                  >#{{ c.order_id }}</router-link>
                  <span v-else>#—</span>
                </template>
                <template v-else>有效期至 {{ formatDateTime(c.expires_at) }}</template>
              </p>
            </div>
            <router-link v-if="c.status === 'UNUSED'" :to="c.scope === 'CUSTOM' ? { name: 'order-create' } : c.scope === 'SERVICE' ? { name: 'boss-boosters' } : { name: 'boss-category' }" class="bx-btn bx-btn-ghost bx-btn-sm">去使用</router-link>
          </li>
        </ul>
      </section>
    </div>
  </BossShell>
</template>

<style scoped>
.coupon {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 16px;
  border-radius: 18px;
  background: var(--bx-surface);
  border: 1px solid var(--bx-line);
  transition: transform 0.16s ease, border-color 0.16s ease;
}
.coupon:not(.coupon--off):hover {
  border-color: var(--bx-line-strong);
  transform: translateY(-1px);
}
.coupon--off { opacity: 0.62; }
.coupon__amount {
  min-width: 78px;
  padding-right: 14px;
  border-right: 1px dashed var(--bx-line-strong);
  text-align: center;
  font-family: var(--bx-font-display);
  font-size: 34px;
  line-height: 1;
  color: var(--bx-accent);
}
.msg { padding: 10px 14px; border-radius: 14px; font-size: 13px; }
.msg--ok { color: var(--bx-ok); background: var(--bx-ok-soft); }
.msg--err { color: var(--bx-danger); background: var(--bx-accent-soft); }
</style>
