<script setup>
/**
 * 后台「营销管理」：优惠券模板（满减 / 新人首单立减 / 邀请返利）、手动发券、概览。
 * 接口：/admin/marketing/templates（GET/POST/PUT）、/templates/{id}/grant、/overview。
 *
 * 优惠由平台补贴：老板只付差价，打手按原价结算；订单退款时按比例收回补贴。
 */
import { computed, onMounted, reactive, ref } from 'vue'

import api from '@/utils/api'
import { formatPrice } from '@/utils/display'

const SCOPE_LABEL = { ALL: '全部订单', PRODUCT: '平台商品', CUSTOM: '自定义发单', SERVICE: '达人服务卡' }
const AUTO_LABEL = {
  NONE: '领券中心 / 手动发放',
  NEW_USER: '注册自动发放（新人券）',
  INVITE_INVITER: '邀请返利（发给邀请人）',
  INVITE_INVITEE: '邀请注册（发给被邀请人）',
}

const templates = ref([])
const overview = ref(null)
const loading = ref(true)
const notice = ref({ type: '', text: '' })

const editing = ref(null) // null = 关闭；{} = 新建；{id} = 编辑
const saving = ref(false)
const form = reactive({})

const riskSettings = reactive({ invite_min_paid: '20', block_shared_device: true, block_shared_ip: false })
const riskRewards = ref([])
const riskPage = ref(1)
const riskSaving = ref(false)
async function loadRisks(page = 1) {
  try { const [settings, rewards] = await Promise.all([api.get('/admin/marketing/settings'), api.get('/admin/marketing/invite-rewards', { params: { page, page_size: 20 } })]); Object.assign(riskSettings, settings.data); riskRewards.value = Array.isArray(rewards.data) ? rewards.data : rewards.data.items || []; riskPage.value = page }
  catch (e) { notice.value = { type: 'error', text: e.message || '反刷设置加载失败' } }
}
async function saveRisks() {
  riskSaving.value = true
  try { await api.put('/admin/marketing/settings', { ...riskSettings, invite_min_paid: String(riskSettings.invite_min_paid) }); notice.value = { type: 'success', text: '返利门槛已保存' } }
  catch (e) { notice.value = { type: 'error', text: e.message || '保存失败' } }
  finally { riskSaving.value = false }
}
const grantTarget = ref(null)
const grantInput = ref('')
const granting = ref(false)

const PRESETS = [
  { label: '新人首单立减', values: { name: '新人首单立减', discount_amount: 10, min_order_amount: 0, valid_days: 7, scope: 'ALL', auto_issue: 'NEW_USER', first_order_only: true, claimable: false } },
  { label: '满减券', values: { name: '满100减10', discount_amount: 10, min_order_amount: 100, valid_days: 7, scope: 'ALL', auto_issue: 'NONE', claimable: true } },
  { label: '邀请返利', values: { name: '邀请奖励', discount_amount: 10, min_order_amount: 0, valid_days: 30, scope: 'ALL', auto_issue: 'INVITE_INVITER', claimable: false } },
]

function blank() {
  return {
    name: '', discount_amount: 10, min_order_amount: 0, valid_days: 7, scope: 'ALL',
    total_quantity: null, per_user_limit: 1, claimable: true, auto_issue: 'NONE',
    first_order_only: false, is_active: true,
  }
}

function openEditor(template = null) {
  Object.keys(form).forEach((key) => delete form[key])
  Object.assign(form, template ? { ...template, discount_amount: Number(template.discount_amount), min_order_amount: Number(template.min_order_amount) } : blank())
  editing.value = template ? { id: template.id } : {}
}

function applyPreset(preset) {
  Object.assign(form, preset.values)
}

const ruleText = (t) => (Number(t.min_order_amount) > 0
  ? `满 ${formatPrice(t.min_order_amount)} 减 ${formatPrice(t.discount_amount)}`
  : `立减 ${formatPrice(t.discount_amount)}`)

const formError = computed(() => {
  if (!String(form.name || '').trim()) return '请填写名称'
  const discount = Number(form.discount_amount)
  const threshold = Number(form.min_order_amount || 0)
  if (!(discount > 0)) return '优惠金额需大于 0'
  if (threshold > 0 && discount > threshold) return '优惠金额不能大于使用门槛'
  if (!(Number(form.valid_days) >= 1)) return '有效天数至少 1 天'
  return ''
})

async function load() {
  loading.value = true
  try {
    const [t, o] = await Promise.all([api.get('/admin/marketing/templates'), api.get('/admin/marketing/overview')])
    templates.value = t.data
    overview.value = o.data
  } catch (err) {
    notice.value = { type: 'error', text: err.message || '加载失败' }
  } finally {
    loading.value = false
  }
}

async function save() {
  if (formError.value) return
  saving.value = true
  const payload = {
    name: String(form.name).trim(),
    discount_amount: Number(form.discount_amount),
    min_order_amount: Number(form.min_order_amount || 0),
    valid_days: Number(form.valid_days),
    scope: form.scope,
    total_quantity: form.total_quantity ? Number(form.total_quantity) : null,
    per_user_limit: Number(form.per_user_limit || 1),
    claimable: Boolean(form.claimable),
    auto_issue: form.auto_issue,
    first_order_only: Boolean(form.first_order_only),
    is_active: form.is_active !== false,
  }
  try {
    if (editing.value?.id) await api.put(`/admin/marketing/templates/${editing.value.id}`, payload)
    else await api.post('/admin/marketing/templates', payload)
    notice.value = { type: 'success', text: '已保存' }
    editing.value = null
    await load()
  } catch (err) {
    notice.value = { type: 'error', text: err.message || '保存失败' }
  } finally {
    saving.value = false
  }
}

async function toggleActive(template) {
  try {
    await api.put(`/admin/marketing/templates/${template.id}`, { ...template, is_active: !template.is_active, used_count: undefined, issued_count: undefined, id: undefined, created_at: undefined })
    await load()
  } catch (err) {
    notice.value = { type: 'error', text: err.message || '操作失败' }
  }
}

async function grant() {
  const value = grantInput.value.trim()
  if (!value || !grantTarget.value) return
  granting.value = true
  try {
    const body = /^\d+$/.test(value) ? { user_id: Number(value) } : { email: value }
    await api.post(`/admin/marketing/templates/${grantTarget.value.id}/grant`, body)
    notice.value = { type: 'success', text: `已发放「${grantTarget.value.name}」` }
    grantTarget.value = null
    grantInput.value = ''
    await load()
  } catch (err) {
    notice.value = { type: 'error', text: err.message || '发放失败' }
  } finally {
    granting.value = false
  }
}

onMounted(() => { load(); loadRisks() })
</script>

<template>
  <section class="surface-card p-4 sm:p-6">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div>
        <h2 class="text-2xl font-semibold text-ink-1">营销管理</h2>
        <p class="mt-2 text-sm text-ink-2">优惠由平台补贴：老板只付差价，打手按原价结算；订单退款时按比例收回补贴，不会变成老板可提现的余额。</p>
      </div>
      <button type="button" class="btn-primary min-h-[40px] !px-4" @click="openEditor()">新建优惠券</button>
    </div>

    <div v-if="notice.text" class="mt-4" :class="notice.type === 'success' ? 'message-success' : 'message-error'">{{ notice.text }}</div>

    <form class="info-tile mt-5 space-y-3" @submit.prevent="saveRisks"><h3 class="font-semibold">邀请返利反刷</h3><label class="block"><span class="label">首单最低实付（元）</span><input v-model="riskSettings.invite_min_paid" type="number" step="0.01" min="0" max="100000" class="input" required /></label><label class="flex min-h-11 items-center gap-2"><input v-model="riskSettings.block_shared_device" type="checkbox" />拦截同设备关联账号</label><label class="flex min-h-11 items-center gap-2"><input v-model="riskSettings.block_shared_ip" type="checkbox" />拦截同IP关联账号（共享网络可能误拦）</label><p class="text-xs text-ink-2">默认同IP仅预警。全额退款会撤销返利，已使用返利形成追缴记录。</p><button type="submit" class="btn-secondary" :disabled="riskSaving">保存反刷设置</button></form>
    <section class="mt-4 space-y-2"><h3 class="font-semibold">邀请返利与同源风险</h3><p v-if="!riskRewards.length" class="text-sm text-ink-2">暂无记录</p><div v-for="reward in riskRewards" :key="reward.id" class="info-tile text-sm">订单 #{{ reward.order_id }} · 邀请人 #{{ reward.inviter_id }} → #{{ reward.invitee_id }}<span v-if="reward.risk_reason" class="ml-2 text-warning">{{ reward.risk_reason }}</span><span v-if="reward.revoked_at" class="ml-2 text-danger">已撤回</span><span v-if="Number(reward.recovery_due)>0" class="ml-2 text-danger">待追缴 {{ formatPrice(reward.recovery_due) }}</span></div><div class="flex gap-3"><button type="button" class="btn-ghost" :disabled="riskPage <= 1" @click="loadRisks(riskPage - 1)">上一页</button><button type="button" class="btn-ghost" :disabled="riskRewards.length < 20" @click="loadRisks(riskPage + 1)">下一页</button></div></section>
    <div v-if="overview" class="mt-5 grid grid-cols-2 gap-3 lg:grid-cols-5">
      <article class="stat-card"><p class="text-xs text-ink-2">已发券</p><p class="mt-2 text-xl font-semibold tabular-nums">{{ overview.issued }}</p></article>
      <article class="stat-card"><p class="text-xs text-ink-2">已使用</p><p class="mt-2 text-xl font-semibold tabular-nums">{{ overview.used }}</p></article>
      <article class="stat-card"><p class="text-xs text-ink-2">平台净补贴</p><p class="mt-2 text-xl font-semibold tabular-nums text-warning">{{ formatPrice(overview.subsidy_total) }}</p></article>
      <article class="stat-card"><p class="text-xs text-ink-2">邀请注册人数</p><p class="mt-2 text-xl font-semibold tabular-nums">{{ overview.invited_users }}</p></article>
      <article class="stat-card"><p class="text-xs text-ink-2">已返利次数</p><p class="mt-2 text-xl font-semibold tabular-nums">{{ overview.invite_rewards }}</p></article>
    </div>

    <div v-if="loading" class="mt-6 skeleton h-32 !rounded-card"></div>
    <div v-else class="mt-6 space-y-3">
      <p v-if="!templates.length" class="py-8 text-center text-sm text-ink-3">还没有优惠券。可以先建一张「新人首单立减」和一张「邀请返利」。</p>
      <article v-for="t in templates" :key="t.id" class="rounded-tile border border-line-1 p-4" :class="{ 'opacity-60': !t.is_active }">
        <div class="flex flex-wrap items-start justify-between gap-3">
          <div class="min-w-0">
            <p class="font-semibold text-ink-1">{{ t.name }} <span class="ml-1 text-sm font-normal text-price">{{ ruleText(t) }}</span></p>
            <p class="mt-1 text-xs leading-5 text-ink-3">
              {{ AUTO_LABEL[t.auto_issue] }} · {{ SCOPE_LABEL[t.scope] }} · 领取后 {{ t.valid_days }} 天有效
              <template v-if="t.first_order_only"> · 仅限首单</template>
              <template v-if="t.claimable"> · 领券中心可领（每人 {{ t.per_user_limit }} 张）</template>
            </p>
            <p class="mt-1 text-xs tabular-nums text-ink-2">已发 {{ t.issued_count }}<template v-if="t.total_quantity"> / {{ t.total_quantity }}</template> · 已用 {{ t.used_count }}</p>
          </div>
          <div class="flex flex-wrap gap-2">
            <button type="button" class="filter-pill" @click="grantTarget = t; grantInput = ''">发给用户</button>
            <button type="button" class="filter-pill" @click="openEditor(t)">编辑</button>
            <button type="button" class="filter-pill" @click="toggleActive(t)">{{ t.is_active ? '停用' : '启用' }}</button>
          </div>
        </div>
        <form v-if="grantTarget?.id === t.id" class="mt-3 flex flex-wrap items-center gap-2" @submit.prevent="grant">
          <input v-model="grantInput" type="text" class="input max-w-[260px]" placeholder="用户 ID 或邮箱" aria-label="发放对象" />
          <button class="btn-primary !px-4" :disabled="granting || !grantInput.trim()">{{ granting ? '发放中...' : '确认发放' }}</button>
          <button type="button" class="btn-ghost !px-3" @click="grantTarget = null">取消</button>
        </form>
      </article>
    </div>

    <div v-if="editing" class="modal-scrim" @click.self="editing = null">
      <section class="modal-card max-w-lg" role="dialog" aria-modal="true" aria-label="编辑优惠券">
        <h3 class="text-lg font-semibold">{{ editing.id ? '编辑优惠券' : '新建优惠券' }}</h3>
        <div v-if="!editing.id" class="mt-3 flex flex-wrap gap-2">
          <button v-for="preset in PRESETS" :key="preset.label" type="button" class="filter-pill !py-1 text-xs" @click="applyPreset(preset)">{{ preset.label }}</button>
        </div>
        <div class="mt-4 grid gap-3 sm:grid-cols-2">
          <label class="sm:col-span-2 text-sm text-ink-2">名称<input v-model="form.name" type="text" maxlength="50" class="input mt-1" /></label>
          <label class="text-sm text-ink-2">优惠金额（元）<input v-model.number="form.discount_amount" type="number" min="0.01" step="0.01" class="input mt-1" /></label>
          <label class="text-sm text-ink-2">使用门槛（元，0 = 无门槛）<input v-model.number="form.min_order_amount" type="number" min="0" step="0.01" class="input mt-1" /></label>
          <label class="text-sm text-ink-2">领取后有效天数<input v-model.number="form.valid_days" type="number" min="1" step="1" class="input mt-1" /></label>
          <label class="text-sm text-ink-2">适用范围
            <select v-model="form.scope" class="input mt-1">
              <option v-for="(label, key) in SCOPE_LABEL" :key="key" :value="key">{{ label }}</option>
            </select>
          </label>
          <label class="sm:col-span-2 text-sm text-ink-2">发放方式
            <select v-model="form.auto_issue" class="input mt-1">
              <option v-for="(label, key) in AUTO_LABEL" :key="key" :value="key">{{ label }}</option>
            </select>
          </label>
          <label class="text-sm text-ink-2">发放总量（留空 = 不限）<input v-model.number="form.total_quantity" type="number" min="1" step="1" class="input mt-1" /></label>
          <label class="text-sm text-ink-2">每人限领（领券中心）<input v-model.number="form.per_user_limit" type="number" min="1" step="1" class="input mt-1" /></label>
          <label class="flex items-center gap-2 text-sm text-ink-1"><input v-model="form.claimable" type="checkbox" class="h-4 w-4" />在领券中心展示</label>
          <label class="flex items-center gap-2 text-sm text-ink-1"><input v-model="form.first_order_only" type="checkbox" class="h-4 w-4" />仅限首单</label>
          <label class="flex items-center gap-2 text-sm text-ink-1"><input v-model="form.is_active" type="checkbox" class="h-4 w-4" />启用</label>
        </div>
        <p v-if="formError" class="mt-3 text-xs text-danger">{{ formError }}</p>
        <p class="mt-3 text-xs text-ink-3">修改模板不影响已经发出去的券。选择「全部订单」或「达人服务卡」可用于达人服务卡下单。</p>
        <div class="mt-5 flex justify-end gap-2">
          <button type="button" class="filter-pill" @click="editing = null">取消</button>
          <button type="button" class="btn-primary" :disabled="saving || !!formError" @click="save">{{ saving ? '保存中...' : '保存' }}</button>
        </div>
      </section>
    </div>
  </section>
</template>
