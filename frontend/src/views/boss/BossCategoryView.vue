<script setup>
/** 分类页：左侧分类（手机为横向胶囊）、搜索、排序、商品网格。 */
import { nextTick, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import BossShell from '@/components/boss/BossShell.vue'
import BxIcon from '@/components/boss/BxIcon.vue'
import EmptyState from '@/components/boss/EmptyState.vue'
import ProductCard from '@/components/boss/ProductCard.vue'
import { bossApi } from '@/api/boss'

const route = useRoute()
const router = useRouter()

const SORTS = [
  { value: 'default', label: '综合' },
  { value: 'sales', label: '销量' },
  { value: 'price_asc', label: '价格从低到高' },
  { value: 'price_desc', label: '价格从高到低' },
]

const categories = ref([])
const products = ref([])
const total = ref(0)
const page = ref(1)
const pages = ref(1)
const loading = ref(true)
const searchInput = ref(null)

const categoryId = ref(route.query.category ? Number(route.query.category) : null)
const q = ref(route.query.q || '')
const sort = ref(route.query.sort || 'default')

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
    products.value = []
    total.value = 0
    pages.value = 1
  }
  listError.value = ''
  moreBusy.value = !reset
  loading.value = reset
  try {
    const data = await bossApi.products({ category_id: categoryId.value, q: q.value.trim(), sort: sort.value, page: next, page_size: 18 })
    if (seq !== request) return
    page.value = next
    products.value = reset ? data.items : [...products.value, ...data.items]
    total.value = data.total
    pages.value = data.pages
  } catch {
    if (seq === request) listError.value = '列表加载失败'
  } finally {
    if (seq === request) { loading.value = false; moreBusy.value = false }
  }
}

function syncQuery() {
  router.replace({
    query: {
      category: categoryId.value || undefined,
      q: q.value.trim() || undefined,
      sort: sort.value !== 'default' ? sort.value : undefined,
    },
  })
}

function pick(id) {
  categoryId.value = id
}

watch([categoryId, sort], () => { syncQuery(); load(true) })

function submitSearch() {
  syncQuery()
  load(true)
}

function more() {
  load(false)
}

onMounted(async () => {
  loadCategories()
  await load(true)
  if (route.query.focus === 'search') {
    await nextTick()
    searchInput.value?.focus()
  }
})
</script>

<template>
  <BossShell title="全部服务">
    <div class="bx-container pt-6 md:pt-12">
      <header class="hidden md:block">
        <p class="bx-eyebrow">Catalog</p>
        <h1 class="bx-display mt-2 text-6xl">全部服务</h1>
      </header>

      <p v-if="categoryError" role="status" class="my-3 text-sm bx-muted">分类加载失败 <button type="button" class="underline" @click="loadCategories">重试</button></p>
      <p v-if="listError" role="alert" class="my-3 text-sm bx-muted">{{ listError }} <button type="button" class="underline" @click="load(!products.length)">重试</button></p>
      <form class="search mt-0 md:mt-8" role="search" @submit.prevent="submitSearch">
        <BxIcon name="search" :size="18" class="bx-faint" />
        <input ref="searchInput" v-model="q" type="search" class="min-w-0 flex-1 bg-transparent outline-none" placeholder="输入关键字 / 服务 / 项目" aria-label="搜索服务" />
        <button v-if="q" type="button" class="bx-faint" aria-label="清空" @click="q = ''; submitSearch()"><BxIcon name="close" :size="16" /></button>
      </form>

      <div class="mt-6 md:grid md:grid-cols-[200px_1fr] md:gap-10">
        <!-- 分类：桌面竖排，手机横滑 -->
        <aside>
          <div class="bx-scroll-x -mx-4 px-4 md:mx-0 md:flex-col md:gap-1 md:overflow-visible md:px-0">
            <button type="button" class="cat" :class="{ 'cat--active': categoryId === null }" @click="pick(null)">
              全部
            </button>
            <button
              v-for="category in categories"
              :key="category.id"
              type="button"
              class="cat"
              :class="{ 'cat--active': categoryId === category.id }"
              @click="pick(category.id)"
            >
              {{ category.name }}
              <span class="cat__count bx-num">{{ category.product_count }}</span>
            </button>
          </div>
        </aside>

        <section class="mt-5 md:mt-0">
          <div class="flex items-center justify-between gap-3">
            <p class="text-sm bx-muted bx-num">共 {{ total }} 项服务</p>
            <label class="sort">
              <span class="sr-only">排序</span>
              <select v-model="sort" class="bg-transparent text-sm outline-none">
                <option v-for="item in SORTS" :key="item.value" :value="item.value">{{ item.label }}</option>
              </select>
            </label>
          </div>

          <div v-if="loading" class="mt-4 grid grid-cols-2 gap-3 lg:grid-cols-3 lg:gap-4">
            <div v-for="n in 6" :key="n" class="bx-skeleton aspect-[3/4]" />
          </div>
          <template v-else-if="products.length">
            <div class="mt-4 grid grid-cols-2 gap-3 lg:grid-cols-3 lg:gap-4">
              <ProductCard v-for="product in products" :key="product.id" :product="product" />
            </div>
            <div v-if="page < pages" class="mt-8 flex justify-center">
              <button type="button" class="bx-btn bx-btn-ghost" :disabled="moreBusy" @click="more">加载更多</button>
            </div>
          </template>
          <EmptyState v-else-if="!listError" title="没有找到相关服务" hint="换个关键词，或看看其他分类" />
        </section>
      </div>
    </div>
  </BossShell>
</template>

<style scoped>
.search {
  display: flex;
  align-items: center;
  gap: 10px;
  height: 48px;
  padding: 0 16px;
  border-radius: 999px;
  background: var(--bx-surface);
  border: 1px solid var(--bx-line-strong);
}
.search:focus-within { border-color: var(--bx-accent); box-shadow: 0 0 0 4px var(--bx-accent-soft); }
.cat {
  display: inline-flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  height: 36px;
  padding: 0 14px;
  border-radius: 999px;
  white-space: nowrap;
  font-size: 14px;
  color: var(--bx-ink-2);
  border: 1px solid var(--bx-line);
  transition: all 0.2s;
}
.cat:hover { color: var(--bx-ink); }
.cat--active { color: var(--bx-cta-ink); background: var(--bx-cta); border-color: transparent; }
.cat__count { font-size: 11px; opacity: 0.6; }
@media (min-width: 768px) {
  .cat { width: 100%; height: 44px; border-radius: 12px; border-color: transparent; padding: 0 14px; }
  .cat--active { background: var(--bx-surface); color: var(--bx-ink); border-color: var(--bx-line-strong); }
}
.sort {
  display: inline-flex;
  align-items: center;
  height: 34px;
  padding: 0 12px;
  border-radius: 999px;
  border: 1px solid var(--bx-line);
  color: var(--bx-ink-2);
}
.sort select option { color: #111; }
</style>
