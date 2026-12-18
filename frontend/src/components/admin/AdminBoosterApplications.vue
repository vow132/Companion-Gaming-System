<script setup>
import SignedImage from '@/components/SignedImage.vue'
/**
 * 管理端 · 入驻审核与打手管理（老板端，2026-11-29）。
 * - 审核老板提交的入驻申请：通过即升级为打手（BOOSTER），驳回需填写原因
 * - 打手管理：设置普通 / 王牌等级，或降级回老板
 */
import { onMounted, reactive, ref } from 'vue'

import { LEVEL_LABEL, WORK_STATUS_LABEL, adminCatalogApi, bossApi, errorText } from '@/api/boss'
import api from '@/utils/api'
import { confirmDialog, promptDialog } from '@/utils/dialog'

const STATUS_OPTIONS = [
  { value: 'PENDING', label: '待审核' },
  { value: 'APPROVED', label: '已通过' },
  { value: 'REJECTED', label: '已驳回' },
  { value: 'SUPERSEDED', label: '已替换' },
  { value: '', label: '全部' },
]

const status = ref('PENDING')
const applications = ref([])
const boosters = ref([])
const loading = ref(false)
const notice = reactive({ type: '', text: '' })
const boosterQuery = ref('')
const applicationPage = ref(1)
const applicationTotal = ref(0)
const applicationUserId = ref(null)
const reviewing = ref(new Set())
let applicationSequence = 0

function flash(type, text) {
  notice.type = type
  notice.text = text
  setTimeout(() => { if (notice.text === text) notice.text = '' }, 3000)
}

async function loadApplications(next = 1) {
  const sequence = ++applicationSequence
  loading.value = true
  try {
    const { data } = await api.get('/admin/moderation/applications', { params: { status: status.value, user_id: applicationUserId.value || undefined, page: next, page_size: 20 } })
    if (sequence !== applicationSequence) return
    applications.value = data.items || []
    applicationTotal.value = data.total || 0
    applicationPage.value = next
  } catch (e) {
    if (sequence === applicationSequence) flash('error', errorText(e))
  } finally {
    if (sequence === applicationSequence) loading.value = false
  }
}

async function loadBoosters() {
  const data = await bossApi.boosters({ q: boosterQuery.value || undefined, page_size: 50 })
  boosters.value = data.items
}

async function review(item, approve) {
  if (reviewing.value.has(item.id) || loading.value) return
  let note = ''
  if (!approve) {
    const reason = await promptDialog({
      title: '驳回入驻申请',
      message: `驳回 ${item.username} 的入驻申请，请填写原因：`,
      placeholder: '填写驳回原因',
      confirmText: '确认驳回',
      tone: 'danger',
      required: true,
      maxLength: 200,
    })
    if (reason === null) return
    note = reason
  }
  reviewing.value.add(item.id)
  try {
    await api.post(`/admin/moderation/applications/${item.id}/review`, { approve, version: item.version, review_note: note || undefined })
    flash('success', approve ? `已通过，${item.username} 现在是打手` : '已驳回')
    await Promise.all([loadApplications(), loadBoosters()])
  } catch (e) {
    flash('error', errorText(e))
  } finally { reviewing.value.delete(item.id) }
}

function showHistory(item) { applicationUserId.value = item.user_id; status.value = ''; loadApplications() }
function clearHistory() { applicationUserId.value = null; loadApplications() }

async function setLevel(booster, level) {
  try {
    const res = await adminCatalogApi.updateBooster(booster.id, { booster_level: level })
    flash('success', res.message)
    await loadBoosters()
  } catch (e) {
    flash('error', errorText(e))
  }
}

async function demote(booster) {
  if (!await confirmDialog({
    title: '降级为老板',
    message: `把 ${booster.username} 降级为老板？TA 将不能再看大厅和接单（已接的订单不受影响）。`,
    confirmText: '确认降级',
    tone: 'danger',
  })) return
  try {
    const res = await adminCatalogApi.updateBooster(booster.id, { role: 'USER' })
    flash('success', res.message)
    await loadBoosters()
  } catch (e) {
    flash('error', errorText(e))
  }
}

onMounted(() => {
  loadApplications()
  loadBoosters()
})
</script>

<template>
  <section class="surface-card p-4 sm:p-6">
    <header>
      <h2 class="text-2xl font-semibold text-ink-1">入驻审核与打手管理</h2>
      <p class="mt-1 text-sm text-ink-2">注册用户默认是老板。审核通过的入驻申请会把账号升级为打手；也可以在「用户管理」里直接把角色改成打手。</p>
    </header>

    <div v-if="notice.text" class="mt-4" :class="notice.type === 'error' ? 'message-error' : 'message-success'">{{ notice.text }}</div>

    <!-- 入驻申请 -->
    <div class="mt-6 flex flex-wrap items-center gap-2">
      <h3 class="mr-2 font-semibold text-ink-1">入驻申请</h3>
      <button
        v-for="option in STATUS_OPTIONS"
        :key="option.value"
        type="button"
        :class="status === option.value ? 'filter-pill-active' : 'filter-pill'"
        @click="status = option.value; loadApplications()"
      >{{ option.label }}</button>
      <button v-if="applicationUserId" type="button" class="filter-pill" @click="clearHistory">查看全部申请</button>
    </div>
    <p v-if="applicationUserId" class="mt-2 text-sm text-ink-2">正在查看用户 #{{ applicationUserId }} 的历次申请</p>
    <div v-if="loading" class="mt-4 space-y-3"><div v-for="n in 2" :key="n" class="skeleton h-24 !rounded-card" /></div>
    <p v-else-if="!applications.length" class="mt-4 text-sm text-ink-3">暂无申请</p>
    <div v-else class="mt-4 space-y-3">
      <article v-for="item in applications" :key="item.id" class="catalog-card flex flex-wrap items-start gap-4">
        <a v-if="item.proof_url" :href="item.proof_url" target="_blank" rel="noopener" class="block h-20 w-20 shrink-0 overflow-hidden rounded-tile border border-line-1">
          <SignedImage :raw-url="item.proof_url" alt="证明截图" class="h-full w-full object-cover" />
        </a>
        <div class="min-w-0 flex-1">
          <p class="font-semibold text-ink-1">{{ item.username }} <span class="text-xs font-normal text-ink-3">#{{ item.user_id }} · {{ item.email }}</span></p>
          <p class="mt-1 text-sm text-ink-2">{{ item.game_name }} · 当前 {{ item.current_rank }} · 最高 {{ item.target_rank }}</p>
          <p class="mt-1 text-xs text-ink-3">{{ item.version > 0 ? `第 ${item.version} 次申请` : '历史申请' }} · 提交于 {{ item.created_at }}</p>
          <p v-if="item.heroes?.length" class="mt-1 text-sm text-ink-2">擅长英雄：{{ item.heroes.join('、') }}</p>
          <p v-if="item.rank_tags?.length" class="mt-1 text-sm text-ink-2">段位标签：{{ item.rank_tags.join('、') }}</p>
          <p v-if="item.note" class="mt-1 text-sm text-ink-2">{{ item.note }}</p>
          <audio v-if="item.trial_voice_url" :src="item.trial_voice_url" controls preload="none" class="mt-3 w-full max-w-md" :aria-label="`${item.username} 第 ${item.version} 次申请试音`" />
          <p v-else class="mt-2 text-xs text-ink-3">历史申请未提供试音</p>
          <p v-if="item.reviewed_at" class="mt-1 text-xs text-ink-3">审核人 #{{ item.reviewed_by_admin_id }} · {{ item.reviewed_at }}</p>
          <p v-if="item.review_note" class="mt-1 text-xs text-ink-3">审核原因：{{ item.review_note }}</p>
          <button type="button" class="mt-2 text-sm underline" @click="showHistory(item)">查看历次申请</button>
        </div>
        <div v-if="item.status === 'PENDING'" class="flex gap-2">
          <button type="button" class="btn-primary min-h-[40px] !px-4" :disabled="reviewing.has(item.id)" @click="review(item, true)">通过</button>
          <button type="button" class="btn-secondary min-h-[40px] !px-4" :disabled="reviewing.has(item.id)" @click="review(item, false)">驳回</button>
        </div>
        <span v-else class="tag">{{ {APPROVED:'已通过',REJECTED:'已驳回',SUPERSEDED:'已替换'}[item.status] }}</span>
      </article>
    </div>
    <div v-if="applicationTotal > 20" class="mt-4 flex items-center justify-between"><button class="btn-secondary" type="button" :disabled="loading || applicationPage <= 1" @click="loadApplications(applicationPage - 1)">上一页</button><span>{{ applicationPage }} / {{ Math.ceil(applicationTotal / 20) }}</span><button class="btn-secondary" type="button" :disabled="loading || applicationPage * 20 >= applicationTotal" @click="loadApplications(applicationPage + 1)">下一页</button></div>

    <!-- 打手 -->
    <div class="mt-10 flex flex-wrap items-center gap-3">
      <h3 class="font-semibold text-ink-1">打手</h3>
      <input v-model="boosterQuery" type="search" class="input min-h-[40px] max-w-xs" placeholder="昵称 / ID" @keyup.enter="loadBoosters" />
      <button type="button" class="btn-secondary min-h-[40px] !px-4" @click="loadBoosters">搜索</button>
    </div>
    <div class="mt-4 overflow-x-auto">
      <table class="w-full min-w-[640px] text-sm">
        <thead class="text-left text-ink-3">
          <tr class="border-b border-line-1">
            <th class="py-2 pr-3">打手</th>
            <th class="py-2 pr-3">等级</th>
            <th class="py-2 pr-3">状态</th>
            <th class="py-2 pr-3">可接服务</th>
            <th class="py-2 text-right">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="booster in boosters" :key="booster.id" class="border-b border-line-1">
            <td class="py-3 pr-3"><span class="font-medium text-ink-1">{{ booster.username }}</span> <span class="text-xs text-ink-3">#{{ booster.id }}</span></td>
            <td class="py-3 pr-3">
              <select :value="booster.booster_level" class="input min-h-[36px] !w-auto" @change="setLevel(booster, $event.target.value)">
                <option value="NORMAL">{{ LEVEL_LABEL.NORMAL }}</option>
                <option value="ACE">{{ LEVEL_LABEL.ACE }}</option>
              </select>
            </td>
            <td class="py-3 pr-3 text-ink-2">{{ WORK_STATUS_LABEL[booster.work_status] }}</td>
            <td class="py-3 pr-3 text-ink-2">{{ booster.service_count }} 项</td>
            <td class="py-3 text-right">
              <a :href="`/boosters/${booster.id}`" target="_blank" rel="noopener" class="btn-ghost !px-3 text-sm">主页</a>
              <button type="button" class="btn-ghost !px-3 text-sm text-danger" @click="demote(booster)">降为老板</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>
