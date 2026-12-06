<script setup>
/** 达人列表：搜索昵称 / ID，按接单状态、等级、分类筛选。 */
import { onMounted, ref, watch } from 'vue'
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

const listError = ref('')
const categoryError = ref(false)
const moreBusy = ref(false)
let request = 0

async function loadCategories() {
  categoryError.value = false
  try { categories.value = await bossApi.categories() }
  catch { categoryError.value = true }
}

async function load(reset = true) {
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
      page: next,
      page_size: 12,
    })
    if (seq !== request) return
    page.value = next
    boosters.value = reset ? data.items : [...boosters.value, ...data.items]
    total.value = data.total
    pages.value = data.pages
  } catch {
    if (seq === request) listError.value = '列表加载失败'
  } finally {
    if (seq === request) { loading.value = false; moreBusy.value = false }
  }
}

async function search() {
  router.replace({
    query: {
      status: status.value || undefined,
      level: level.value || undefined,
      category: categoryId.value || undefined,
      product: productId.value || undefined,
      q: q.value.trim() || undefined,
    },
  })
}

function selectCategory(id) { categoryId.value = id; productId.value = ''; search() }
function clearProduct() { productId.value = ''; search() }
watch(() => route.query, (query) => {
  status.value = query.status || ''
  level.value = query.level || ''
  categoryId.value = query.category ? Number(query.category) : null
  q.value = query.q || ''
  productId.value = query.product || ''
  load(true)
})

function more() {
  load(false)
}

onMounted(async () => {
  loadCategories()
  load(true)
  if (productId.value) {
    try { productTitle.value = (await bossApi.product(productId.value)).title }
    catch { productTitle.value = `商品 #${productId.value}` }
  }
})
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
        <input v-model="q" type="search" class="min-w-0 flex-1 bg-transparent outline-none" placeholder="搜索陪玩昵称 / ID" aria-label="搜索达人" />
        <button type="submit" class="bx-btn bx-btn-primary bx-btn-sm">搜索</button>
      </form>
      <button v-if="productId" type="button" class="bx-chip bx-chip-active mt-3" @click="clearProduct" :aria-label="`清除商品筛选 ${productTitle || productId}`">服务：{{ productTitle || `#${productId}` }} <span aria-hidden="true">×</span></button>

      <div class="mt-4 space-y-2.5">
        <div class="bx-scroll-x -mx-4 px-4 md:mx-0 md:px-0">
          <button
            v-for="item in STATUSES"
            :key="item.value"
            type="button"
            class="bx-chip"
            :class="{ 'bx-chip-active': status === item.value }"
            :aria-pressed="status === item.value"
            @click="status = item.value; search()"
          >{{ item.label }}</button>
          <span class="mx-1 w-px shrink-0 self-stretch" style="background: var(--bx-line)" aria-hidden="true" />
          <button
            v-for="item in LEVELS"
            :key="item.value"
            type="button"
            class="bx-chip"
            :class="{ 'bx-chip-active': level === item.value }"
            :aria-pressed="level === item.value"
            @click="level = item.value; search()"
          >{{ item.label }}</button>
        </div>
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
