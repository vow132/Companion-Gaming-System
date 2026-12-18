<script setup>
/** 达人列表：搜索昵称 / ID，按服务和结构化资料筛选。 */
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import BossShell from '@/components/boss/BossShell.vue'
import BoosterCard from '@/components/boss/BoosterCard.vue'
import BxIcon from '@/components/boss/BxIcon.vue'
import EmptyState from '@/components/boss/EmptyState.vue'
import { bossApi } from '@/api/boss'

const route = useRoute()
const router = useRouter()

const STATUSES = [
  { value: '', label: '全部' },
  { value: 'AVAILABLE', label: '可接单' },
  { value: 'BUSY', label: '忙碌中' },
  { value: 'RESTING', label: '已休息' },
]
const LEVELS = [
  { value: '', label: '全部等级' },
  { value: 'ACE', label: '王牌打手' },
  { value: 'NORMAL', label: '普通打手' },
]

const categories = ref([])
const boosters = ref([])
const total = ref(0)
const page = ref(1)
const pages = ref(1)
const loading = ref(true)

const status = ref(route.query.status || '')
const level = ref(route.query.level || '')
const categoryId = ref(route.query.category ? Number(route.query.category) : null)
const q = ref(route.query.q || '')
const productId = ref(route.query.product || '')
const productTitle = ref('')
function queryText(value) { return typeof value === 'string' ? value : '' }
function booleanQuery(value) { return value === 'true' || value === 'false' ? value : '' }
function optionalBoolean(value) { return value === 'true' ? true : value === 'false' ? false : undefined }
const hero = ref(queryText(route.query.hero))
const rankTag = ref(queryText(route.query.rank_tag))
const hasVoice = ref(booleanQuery(route.query.has_voice))
const availableNow = ref(booleanQuery(route.query.available_now))
const advancedOpen = ref(Boolean(hero.value || rankTag.value || hasVoice.value === 'false' || availableNow.value === 'false'))
const activeAdvancedCount = computed(() => [hero.value.trim(), rankTag.value.trim(), hasVoice.value, availableNow.value].filter(Boolean).length)
function toggleVoiceChip() { hasVoice.value = hasVoice.value === 'true' ? '' : 'true'; search() }
function toggleAvailableNowChip() { availableNow.value = availableNow.value === 'true' ? '' : 'true'; search() }

const listError = ref('')
const categoryError = ref(false)
const moreBusy = ref(false)
let request = 0
let categoryRequest = 0
let productRequest = 0
let disposed = false

async function loadCategories() {
  const seq = ++categoryRequest
  categoryError.value = false
  try { const data = await bossApi.categories(); if (!disposed && seq === categoryRequest) categories.value = data }
  catch { if (!disposed && seq === categoryRequest) categoryError.value = true }
}

async function load(reset = true) {
  if (disposed) return
  if (!reset && (moreBusy.value || loading.value || page.value >= pages.value)) return
  const seq = ++request
  const next = reset ? 1 : page.value + 1
  if (reset) {
    boosters.value = []
    total.value = 0
    pages.value = 1
  }
  listError.value = ''
  moreBusy.value = !reset
  loading.value = reset
  try {
    const data = await bossApi.boosters({
      work_status: status.value,
      level: level.value,
      sort: 'level',
      category_id: categoryId.value,
      product_id: productId.value,
      q: q.value.trim(),
      hero: hero.value.trim() || undefined,
      rank_tag: rankTag.value.trim() || undefined,
      has_voice: optionalBoolean(hasVoice.value),
      available_now: optionalBoolean(availableNow.value),
      page: next,
      page_size: 12,
    })
    if (disposed || seq !== request) return
    page.value = next
    boosters.value = reset ? data.items : [...boosters.value, ...data.items]
    total.value = data.total
    pages.value = data.pages
  } catch {
    if (!disposed && seq === request) listError.value = '列表加载失败'
  } finally {
    if (!disposed && seq === request) { loading.value = false; moreBusy.value = false }
  }
}

async function search() {
  if (q.value.trim().length > 50) { listError.value = '搜索内容不能超过50字'; return }
  if (Array.from(hero.value.trim()).length > 40 || Array.from(rankTag.value.trim()).length > 40) {
    listError.value = '英雄和段位标签不能超过40字'
    return
  }
  await router.replace({
    query: {
      status: status.value || undefined,
      level: level.value || undefined,
      category: categoryId.value || undefined,
      product: productId.value || undefined,
      q: q.value.trim() || undefined,
      hero: hero.value.trim() || undefined,
      rank_tag: rankTag.value.trim() || undefined,
      has_voice: hasVoice.value || undefined,
      available_now: availableNow.value || undefined,
    },
  })
}

function selectCategory(id) { categoryId.value = id; productId.value = ''; search() }
function clearProduct() { productId.value = ''; search() }
function clearFilters() { return router.replace({ query: {} }) }
async function loadProductTitle() {
  const seq = ++productRequest
  const id = productId.value
  productTitle.value = ''
  if (!id) return
  try { const data = await bossApi.product(id); if (!disposed && seq === productRequest) productTitle.value = data.title }
  catch { if (!disposed && seq === productRequest) productTitle.value = `商品 #${id}` }
}
watch(() => route.query, (query) => {
  status.value = query.status || ''
  level.value = query.level || ''
  categoryId.value = query.category ? Number(query.category) : null
  q.value = query.q || ''
  productId.value = query.product || ''
  hero.value = queryText(query.hero)
  rankTag.value = queryText(query.rank_tag)
  hasVoice.value = booleanQuery(query.has_voice)
  availableNow.value = booleanQuery(query.available_now)
  if (hero.value || rankTag.value || hasVoice.value === 'false' || availableNow.value === 'false') {
    advancedOpen.value = true
  }
  load(true)
  loadProductTitle()
})

function more() {
  load(false)
}

onMounted(() => {
  loadCategories()
  load(true)
  loadProductTitle()
})
onUnmounted(() => { disposed = true; request += 1; categoryRequest += 1; productRequest += 1 })
</script>

<template>
  <BossShell title="达人">
    <div class="bx-container pt-6 md:pt-12">
      <header class="hidden md:flex md:items-end md:justify-between">
        <h1 class="bx-display text-6xl">达人</h1>
        <p class="text-sm bx-muted bx-num">{{ total }} 位达人</p>
      </header>

      <p v-if="categoryError" role="status" class="my-3 text-sm bx-muted">分类加载失败 <button type="button" class="underline" @click="loadCategories">重试</button></p>
      <p v-if="listError" role="alert" class="my-3 text-sm bx-muted">{{ listError }} <button type="button" class="underline" @click="load(!boosters.length)">重试</button></p>
      <form class="search md:mt-8" role="search" @submit.prevent="search">
        <BxIcon name="search" :size="18" class="bx-faint" />
        <input v-model="q" type="search" maxlength="50" class="min-w-0 flex-1 bg-transparent outline-none" placeholder="搜索陪玩昵称 / ID" aria-label="搜索达人" />
        <button type="submit" class="bx-btn bx-btn-primary bx-btn-sm">搜索</button>
      </form>
      <button v-if="productId" type="button" class="bx-chip bx-chip-active mt-3" @click="clearProduct" :aria-label="`清除商品筛选 ${productTitle || productId}`">服务：{{ productTitle || `#${productId}` }} <span aria-hidden="true">×</span></button>

      <div class="mt-4 space-y-2.5">
        <div class="bx-scroll-x -mx-4 px-4 md:mx-0 md:px-0">
          <button
            v-for="item in STATUSES"
            :key="item.value"
            type="button"
            class="bx-chip shrink-0"
            :class="{ 'bx-chip-active': status === item.value }"
            :aria-pressed="status === item.value"
            @click="status = item.value; search()"
          >{{ item.label }}</button>
          <span class="mx-1 w-px shrink-0 self-stretch" style="background: var(--bx-line)" aria-hidden="true" />
          <button
            v-for="item in LEVELS"
            :key="item.value"
            type="button"
            class="bx-chip shrink-0"
            :class="{ 'bx-chip-active': level === item.value }"
            :aria-pressed="level === item.value"
            @click="level = item.value; search()"
          >{{ item.label }}</button>
          <span class="mx-1 w-px shrink-0 self-stretch" style="background: var(--bx-line)" aria-hidden="true" />
          <button
            type="button"
            class="bx-chip shrink-0"
            :class="{ 'bx-chip-active': hasVoice === 'true' }"
            :aria-pressed="hasVoice === 'true'"
            @click="toggleVoiceChip"
          >有语音</button>
          <button
            type="button"
            class="bx-chip shrink-0"
            :class="{ 'bx-chip-active': availableNow === 'true' }"
            :aria-pressed="availableNow === 'true'"
            @click="toggleAvailableNowChip"
          >常驻中</button>
          <button
            type="button"
            class="bx-chip shrink-0"
            :class="{ 'bx-chip-active': advancedOpen || activeAdvancedCount > 0 }"
            :aria-expanded="advancedOpen"
            @click="advancedOpen = !advancedOpen"
          >
            <span>更多筛选</span>
            <span v-if="activeAdvancedCount > 0" class="bx-num rounded-full bg-[var(--bx-accent)] px-1.5 py-0.5 text-[10px] leading-none text-white">{{ activeAdvancedCount }}</span>
          </button>
        </div>
        <form v-if="advancedOpen" class="grid gap-3 rounded-xl border bx-hairline p-3 sm:grid-cols-2 lg:grid-cols-4" style="background: var(--bx-surface)" aria-label="达人资料筛选" @submit.prevent="search">
          <label><span class="bx-field-label">擅长英雄</span><input v-model="hero" class="bx-input w-full" type="text" maxlength="40" placeholder="输入完整英雄名" /></label>
          <label><span class="bx-field-label">段位标签</span><input v-model="rankTag" class="bx-input w-full" type="text" maxlength="40" placeholder="输入完整段位标签" /></label>
          <label><span class="bx-field-label">语音介绍</span><select v-model="hasVoice" class="bx-input w-full" @change="search"><option value="">全部</option><option value="true">有语音介绍</option><option value="false">无语音介绍</option></select></label>
          <label><span class="bx-field-label">常驻时段（UTC+8）</span><select v-model="availableNow" class="bx-input w-full" @change="search"><option value="">全部时段</option><option value="true">当前在常驻时段</option><option value="false">当前不在常驻时段</option></select></label>
          <div class="flex flex-wrap gap-2 sm:col-span-2 lg:col-span-4"><button type="submit" class="bx-btn bx-btn-primary bx-btn-sm">应用筛选</button><button type="button" class="bx-btn bx-btn-ghost bx-btn-sm" @click="clearFilters">清空全部筛选</button></div>
        </form>
        <div v-if="categories.length" class="bx-scroll-x -mx-4 px-4 md:mx-0 md:px-0">
          <button type="button" class="bx-chip" :class="{ 'bx-chip-active': categoryId === null }" :aria-pressed="categoryId === null" @click="selectCategory(null)">全部分类</button>
          <button
            v-for="category in categories"
            :key="category.id"
            type="button"
            class="bx-chip"
            :class="{ 'bx-chip-active': categoryId === category.id }"
            :aria-pressed="categoryId === category.id"
            @click="selectCategory(category.id)"
          >{{ category.name }}</button>
        </div>
      </div>

      <div v-if="loading" class="mt-6 bx-roster-grid" aria-busy="true" aria-label="正在加载达人">
        <div v-for="n in 4" :key="n" class="bx-skeleton aspect-[3/5]" />
      </div>
      <template v-else-if="boosters.length">
        <div class="mt-6 bx-roster-grid">
          <BoosterCard v-for="booster in boosters" :key="booster.id" :booster="booster" />
        </div>
        <div v-if="page < pages" class="mt-8 flex justify-center">
          <button type="button" class="bx-btn bx-btn-ghost" :disabled="moreBusy" @click="more">加载更多</button>
        </div>
      </template>
      <EmptyState v-else-if="!listError" title="暂时没有符合条件的达人" hint="试试放宽筛选条件" />
    </div>
  </BossShell>
</template>

<style scoped>
.search {
  display: flex;
  align-items: center;
  gap: 10px;
  height: 52px;
  padding: 0 6px 0 16px;
  border-radius: 999px;
  background: var(--bx-surface);
  border: 1px solid var(--bx-line-strong);
}
.search:focus-within { border-color: var(--bx-accent); box-shadow: 0 0 0 4px var(--bx-accent-soft); }
.bx-chip:focus-visible { outline: 2px solid currentColor; outline-offset: -3px; }
</style>
