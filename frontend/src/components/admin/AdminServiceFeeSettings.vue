<script setup>
import { computed, onMounted, reactive, ref } from 'vue'

import { formatFeeRate, formatMoneyFixed, serviceFeeBreakdown } from '@/utils/display'
import { useServiceFeeStore } from '@/stores/serviceFee'

const store = useServiceFeeStore()
const form = reactive({
  service_fee_rate: '0',
  individual_service_fee_enabled: false,
  // 打手分成档位：开启后按全局费率收费的订单按打手档位费率结算
  tiers_enabled: false,
  tier_window_days: 30,
})
const tiers = ref([])

function addTier() {
  const last = tiers.value[tiers.value.length - 1]
  tiers.value.push({
    name: '',
    min_settled_orders: last ? Number(last.min_settled_orders) + 20 : 0,
    require_ace: false,
    fee_rate: last ? Math.max(Number(last.fee_rate) - 1, 0) : Number(form.service_fee_rate) || 0,
    is_active: true,
  })
}

function removeTier(index) {
  tiers.value.splice(index, 1)
}
const notice = ref({ type: '', text: '' })
const saving = ref(false)

const currentRate = ref(0)
const previewPrice = ref(150)

function sync(data) {
  const settings = data || store.settings || {}
  currentRate.value = Number(settings.service_fee_rate ?? 0)
  form.service_fee_rate = String(settings.service_fee_rate ?? '0')
  form.individual_service_fee_enabled = Boolean(settings.individual_service_fee_enabled)
  form.tiers_enabled = Boolean(settings.tiers_enabled)
  form.tier_window_days = Number(settings.tier_window_days ?? 30)
  tiers.value = (settings.tiers || []).map((tier) => ({ ...tier, fee_rate: Number(tier.fee_rate) }))
}

// 以示例金额预览三段拆分，让老板保存前对“抽多少”有直观概念。
// 预览始终按全局费率：总开关关闭时新订单就是按全局收，开启时留空也按全局收。
const preview = computed(() => {
  const rate = Number(form.service_fee_rate)
  const breakdown = serviceFeeBreakdown(previewPrice.value, Number.isFinite(rate) ? rate : 0)
  return {
    rate: formatFeeRate(breakdown.ratePercent),
    fee: formatMoneyFixed(breakdown.fee),
    net: formatMoneyFixed(breakdown.net),
  }
})

async function save() {
  notice.value = { type: '', text: '' }
  const rate = Number(form.service_fee_rate)
  if (!Number.isFinite(rate) || rate < 0 || rate > 100) {
    notice.value = { type: 'error', text: '服务费费率需为 0-100 之间的数值' }
    return
  }
  const windowDays = Number(form.tier_window_days)
  if (!Number.isInteger(windowDays) || windowDays < 0 || windowDays > 3650) {
    notice.value = { type: 'error', text: '统计窗口需为 0-3650 的整数天（0 = 累计）' }
    return
  }
  for (const tier of tiers.value) {
    const tierRate = Number(tier.fee_rate)
    if (!String(tier.name || '').trim()) {
      notice.value = { type: 'error', text: '每个档位都要填写名称' }
      return
    }
    if (!Number.isInteger(Number(tier.min_settled_orders)) || Number(tier.min_settled_orders) < 0) {
      notice.value = { type: 'error', text: `档位「${tier.name}」的单数门槛需为不小于 0 的整数` }
      return
    }
    if (!Number.isFinite(tierRate) || tierRate < 0 || tierRate > 100) {
      notice.value = { type: 'error', text: `档位「${tier.name}」的费率需为 0-100` }
      return
    }
  }
  saving.value = true
  const result = await store.updateSettings({
    service_fee_rate: rate,
    individual_service_fee_enabled: form.individual_service_fee_enabled,
    tiers_enabled: form.tiers_enabled,
    tier_window_days: windowDays,
    tiers: tiers.value.map((tier) => ({
      name: String(tier.name).trim(),
      min_settled_orders: Number(tier.min_settled_orders),
      require_ace: Boolean(tier.require_ace),
      fee_rate: Number(tier.fee_rate),
      is_active: tier.is_active !== false,
    })),
  })
  saving.value = false
  if (result.success) {
    notice.value = { type: 'success', text: '服务费设置已保存' }
    sync(result.data)
  } else {
    notice.value = { type: 'error', text: result.error || '保存失败' }
  }
}

onMounted(async () => {
  const result = await store.fetchSettings(true)
  if (result.success) {
    sync(result.data)
  } else {
    notice.value = { type: 'error', text: result.error || '加载服务费设置失败' }
  }
})
</script>

<template>
  <section class="surface-card p-4 sm:p-6">
    <h2 class="text-2xl font-semibold text-ink-1">服务费设置</h2>
    <p class="mt-2 text-sm text-ink-2">
      全局服务费费率作用于所有新发布订单（发布瞬间固定到订单上）；下方开关控制是否允许发单时单独设置。
    </p>
    <p class="mt-1.5 text-xs leading-5 text-ink-3">
      关闭「允许单独设置」时，所有新订单统一按全局费率收取，发单页不可单独调整。开启后，发单页面可逐单关闭服务费或自定义费率，留空时使用全局费率。已发布订单费率固定，不受后续设置变化影响。
    </p>

    <div v-if="notice.text" class="mt-4" :class="notice.type === 'success' ? 'message-success' : 'message-error'">{{ notice.text }}</div>

    <form class="mt-6 grid max-w-2xl gap-5" @submit.prevent="save">
      <div>
        <label class="label" for="global-service-fee-rate">全局服务费费率（%）</label>
        <div class="flex flex-wrap items-center gap-2">
          <input
            id="global-service-fee-rate"
            v-model="form.service_fee_rate"
            type="number"
            min="0"
            max="100"
            step="0.1"
            class="input max-w-[160px] min-h-[44px]"
            placeholder="例如：8"
          />
          <button
            v-for="shortcut in ['5', '8', '10']"
            :key="shortcut"
            type="button"
            class="filter-pill"
            @click="form.service_fee_rate = shortcut"
          >
            {{ shortcut }}%
          </button>
        </div>
        <p class="mt-1.5 text-xs text-ink-3">填 0 表示不收取。打手实际到账 = 订单金额 × (1 - 费率)。</p>
      </div>

      <div class="rounded-tile border border-line-1 p-4">
        <div class="flex flex-wrap items-center justify-between gap-3">
          <div>
            <p class="text-sm font-semibold text-ink-1">允许单独设置订单服务费</p>
            <p class="mt-1 text-xs leading-5 text-ink-3">
              {{ form.individual_service_fee_enabled ? '发单时可单独关闭服务费或自定义费率；留空时使用全局费率。' : '关闭后所有新订单统一按全局费率收取，不可单独设置。' }}
            </p>
          </div>
          <button
            type="button"
            role="switch"
            :aria-checked="form.individual_service_fee_enabled"
            :class="form.individual_service_fee_enabled ? 'filter-pill-active' : 'filter-pill'"
            @click="form.individual_service_fee_enabled = !form.individual_service_fee_enabled"
          >
            {{ form.individual_service_fee_enabled ? '已开启' : '已关闭' }}
          </button>
        </div>
      </div>

      <!-- 打手分成档位 -->
      <div class="rounded-tile border border-line-1 p-4" data-testid="commission-tiers">
        <div class="flex flex-wrap items-center justify-between gap-3">
          <div>
            <p class="text-sm font-semibold text-ink-1">打手分成档位</p>
            <p class="mt-1 text-xs leading-5 text-ink-3">
              按打手统计窗口内结算的单数（可要求王牌）给更低的服务费，留住好打手。只影响按全局费率收费的订单，
              发单人单独设置了服务费的订单不变；结算时判定档位。
            </p>
          </div>
          <button
            type="button"
            role="switch"
            :aria-checked="form.tiers_enabled"
            :class="form.tiers_enabled ? 'filter-pill-active' : 'filter-pill'"
            @click="form.tiers_enabled = !form.tiers_enabled"
          >
            {{ form.tiers_enabled ? '已开启' : '已关闭' }}
          </button>
        </div>
        <div class="mt-4 flex flex-wrap items-center gap-2 text-sm text-ink-2">
          <label for="tier-window-days">统计最近</label>
          <input id="tier-window-days" v-model.number="form.tier_window_days" type="number" min="0" max="3650" step="1" class="input max-w-[96px]" />
          <span>天结算的单数（0 = 累计全部）</span>
        </div>
        <div class="mt-4 space-y-2">
          <div v-for="(tier, index) in tiers" :key="index" class="grid grid-cols-2 items-center gap-2 rounded-tile bg-surface-2 p-3 sm:grid-cols-[1.2fr_1fr_1fr_auto_auto]">
            <input v-model="tier.name" type="text" maxlength="50" class="input col-span-2 sm:col-span-1" :aria-label="`档位 ${index + 1} 名称`" placeholder="名称，如：金牌" />
            <label class="flex items-center gap-1 whitespace-nowrap text-xs text-ink-2">满<input v-model.number="tier.min_settled_orders" type="number" min="0" step="1" class="input" :aria-label="`档位 ${index + 1} 单数门槛`" />单</label>
            <label class="flex items-center gap-1 whitespace-nowrap text-xs text-ink-2">费率<input v-model.number="tier.fee_rate" type="number" min="0" max="100" step="0.1" class="input" :aria-label="`档位 ${index + 1} 费率`" />%</label>
            <label class="flex items-center gap-1 whitespace-nowrap text-xs text-ink-2"><input v-model="tier.require_ace" type="checkbox" class="h-4 w-4" />仅王牌</label>
            <button type="button" class="text-xs text-danger" @click="removeTier(index)">删除</button>
          </div>
          <p v-if="!tiers.length" class="text-xs text-ink-3">还没有档位。没有命中任何档位的打手按全局费率结算。</p>
          <button type="button" class="filter-pill" @click="addTier">+ 添加档位</button>
        </div>
      </div>

      <div class="rounded-tile border border-line-1 p-4">
        <p class="text-sm font-semibold text-ink-1">效果预览（以 ¥{{ previewPrice }} 订单为例）</p>
        <p class="mt-2 text-sm tabular-nums text-ink-2">
          订单金额 ¥{{ previewPrice }} · 服务费 {{ preview.rate }} -{{ preview.fee }} · 打手实际到账
          <span class="font-semibold text-price">{{ preview.net }}</span>
        </p>
      </div>

      <div class="flex flex-wrap items-center gap-3">
        <button class="btn-primary min-h-[44px] !px-5" :disabled="store.loading || saving">
          {{ saving ? '保存中...' : '保存设置' }}
        </button>
        <span v-if="currentRate > 0" class="text-sm text-ink-2">当前全局服务费：<span class="font-semibold text-price">{{ currentRate }}%</span></span>
        <span v-else class="text-sm text-ink-3">当前未设置全局服务费（不收取）</span>
      </div>
    </form>
  </section>
</template>
