<script setup>
/**
 * 老板端首页：摄影主视觉 + 搜索 + 入口卡片 + 公告 + 精选商品 + 在线达人 + 全部商品。
 * 参考站（dl.anaaa.cn）的信息结构，视觉参考 Unicorn Studio。
 */
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'

import BossShell from '@/components/boss/BossShell.vue'
import BoosterCard from '@/components/boss/BoosterCard.vue'
import BxIcon from '@/components/boss/BxIcon.vue'
import ProductCard from '@/components/boss/ProductCard.vue'
import { bossApi } from '@/api/boss'
import { vReveal } from '@/composables/useReveal'
import { useAuthStore } from '@/stores/auth'
import { useSiteStore } from '@/stores/site'

const router = useRouter()
const authStore = useAuthStore()
const siteStore = useSiteStore()

const keyword = ref('')
const categories = ref([])
const featured = ref([])
const products = ref([])
const boosters = ref([])
const activeCategory = ref(null)
const loading = ref(true)
const loadingMore = ref(false)
const page = ref(1)
const pages = ref(1)

const siteName = computed(() => siteStore.settings.site_name || '游戏服务平台')
const notice = computed(() => siteStore.settings.announcement || '下单资金由平台托管，验收后结算')

// 老板最常用的是「发需求」，放第一位（原来只能在「我的」列表里找到）；
// 客户点单榜仍可在排行榜页切换查看。
const entries = computed(() => [
  { key: 'publish', title: '发布需求', sub: '写需求定价格，达人来接', icon: 'plus', to: { name: 'order-create' } },
  { key: 'boosters', title: '找达人', sub: '按状态与等级挑选', icon: 'users', to: { name: 'boss-boosters' } },
  { key: 'rank-b', title: '陪玩榜', sub: '本周人气 TOP', icon: 'trophy', to: { name: 'boss-rank', query: { tab: 'booster' } } },
  authStore.isBooster
    ? { key: 'desk', title: '打手工作台', sub: '去大厅接单', icon: 'briefcase', to: { name: 'hall' } }
    : { key: 'apply', title: '陪玩入驻', sub: '成为大神赚取收益', icon: 'spark', to: { name: 'boss-apply' } },
])

const errors = ref({})
let productRequest = 0
async function loadProducts(reset = true) {
  if (!reset && (loadingMore.value || page.value >= pages.value)) return
  const seq = ++productRequest
  const next = reset ? 1 : page.value + 1
  if (reset) { loading.value = true; products.value = [] }
  loadingMore.value = !reset
  delete errors.value.products
  try {
    const data = await bossApi.products({ category_id: activeCategory.value, page: next, page_size: 12 })
    if (seq !== productRequest) return
    products.value = reset ? data.items : [...products.value, ...data.items]
    pages.value = data.pages
    page.value = next
  } catch {
    if (seq === productRequest) errors.value.products = '商品加载失败'
  } finally {
    if (seq === productRequest) { loadingMore.value = false; loading.value = false }
  }
}

async function loadSection(name) {
  delete errors.value[name]
  try {
    if (name === 'categories') categories.value = await bossApi.categories()
    else if (name === 'featured') featured.value = (await bossApi.products({ featured: true, page_size: 8 })).items
    else if (name === 'boosters') boosters.value = (await bossApi.boosters({ work_status: 'AVAILABLE', page_size: 4 })).items
  } catch {
    errors.value[name] = { categories: '商品分类加载失败', featured: '精选商品加载失败', boosters: '达人推荐加载失败' }[name]
  }
}

function selectCategory(id) {
  activeCategory.value = id
  loadProducts(true)
}

function loadMore() {
  if (page.value >= pages.value) return
  loadProducts(false)
}

function search() {
  router.push({ name: 'boss-category', query: { q: keyword.value.trim() || undefined } })
}

onMounted(() => {
  loadProducts()
  for (const name of ['categories', 'featured', 'boosters']) loadSection(name)
})
</script>

<template>
  <BossShell overlay>
    <!-- ── 主视觉 ─────────────────────────────────────── -->
    <section class="relative overflow-hidden">
      <picture class="home-photo" aria-hidden="true">
        <img
          src="/media/field-operation.webp"
          srcset="/media/field-operation-small.webp 800w, /media/field-operation.webp 1600w"
          sizes="(max-width: 767px) 100vw, 65vw"
          width="1600" height="1067" alt="" fetchpriority="high"
        />
      </picture>
      <div class="home-intro bx-container relative flex flex-col justify-end pb-5 md:min-h-[560px] md:pb-12 md:pt-28">
        <p v-reveal class="bx-reveal bx-eyebrow hidden !text-[color:var(--bx-ink-2)] md:block">{{ siteName }} · 专业电竞护航</p>
        <h1 v-reveal class="bx-reveal bx-display max-w-4xl text-[36px] md:mt-4 md:text-[80px]" style="--bx-delay: 80ms">
          挑一位大神，<br /><em class="not-italic" style="color: var(--bx-accent)">今晚</em>就上分。
        </h1>
        <p v-reveal class="bx-reveal mt-2 max-w-lg text-sm leading-relaxed bx-muted md:mt-4 md:text-lg" style="--bx-delay: 160ms">
          选服务、找搭子，也可以发布需求等达人接单。
        </p>
        <form v-reveal class="bx-reveal search-bar mt-4 md:mt-6" style="--bx-delay: 240ms" role="search" @submit.prevent="search">
          <BxIcon name="search" :size="20" class="ml-1 shrink-0 bx-faint" />
          <input v-model="keyword" type="search" class="min-w-0 flex-1 bg-transparent text-[15px] outline-none placeholder:text-[color:var(--bx-ink-3)]" placeholder="搜索服务、项目或玩法" aria-label="搜索服务" />
          <button type="submit" class="bx-btn bx-btn-primary bx-btn-sm">搜索</button>
        </form>
      </div>
      <a class="home-photo-credit" href="/media/field-operation-credit.html">摄影来源</a>
    </section>

    <!-- ── 入口卡片 ───────────────────────────────────── -->
    <section class="bx-container md:mt-4">
      <nav class="entry-nav" aria-label="俱乐部服务入口">
        <router-link
          v-for="(entry, index) in entries"
          :key="entry.key"
          v-reveal
          :to="entry.to"
          class="bx-reveal entry-card group"
          :class="{ 'entry-card--secondary': index > 1 }"
          :style="{ '--bx-delay': `${index * 70}ms` }"
        >
          <span class="entry-card__icon"><BxIcon :name="entry.icon" :size="20" /></span>
          <span class="entry-card__title">{{ entry.title }}</span>
          <span class="entry-card__description bx-muted">
            {{ entry.sub }}
            <BxIcon name="arrow" :size="16" class="transition-transform duration-300 group-hover:translate-x-1" />
          </span>
        </router-link>
      </nav>

      <div class="notice mt-1 md:mt-3">
        <span class="bx-tag shrink-0">公告</span>
        <p class="truncate text-sm bx-muted">{{ notice }}</p>
      </div>
    </section>

    <div v-if="Object.keys(errors).length" class="bx-container mt-6" role="status">
      <p v-for="(message, section) in errors" :key="section" class="text-sm bx-muted">
        {{ message }} <button type="button" class="underline" @click="section === 'products' ? loadProducts(products.length === 0) : loadSection(section)">重试</button>
      </p>
    </div>

    <!-- ── 精选 ───────────────────────────────────────── -->
    <section v-if="featured.length" class="bx-container mt-6 md:mt-10">
      <div v-reveal class="bx-reveal flex items-end justify-between">
        <div>
          <h2 class="bx-display text-3xl md:text-5xl">本周精选</h2>
        </div>
        <router-link :to="{ name: 'boss-category' }" class="inline-flex min-h-11 items-center gap-1 text-sm bx-muted hover:underline">
          全部服务 <BxIcon name="arrow" :size="16" />
        </router-link>
      </div>
      <div class="bx-scroll-x -mx-4 mt-3 gap-3 px-4 pb-2 md:mx-0 md:mt-6 md:grid md:grid-cols-4 md:gap-4 md:px-0">
        <div v-for="product in featured" :key="product.id" class="w-[85%] shrink-0 md:w-auto">
          <ProductCard :product="product" featured-row />
        </div>
      </div>
    </section>

    <!-- ── 在线达人 ───────────────────────────────────── -->
    <section v-if="boosters.length" class="bx-container mt-16 md:mt-24">
      <div v-reveal class="bx-reveal flex items-end justify-between">
        <div>
          <p class="bx-eyebrow">Online now</p>
          <h2 class="bx-display mt-2 text-4xl md:text-5xl">此刻可接单</h2>
        </div>
        <router-link :to="{ name: 'boss-boosters' }" class="inline-flex items-center gap-1 text-sm bx-muted hover:underline">
          全部达人 <BxIcon name="arrow" :size="16" />
        </router-link>
      </div>
      <div class="mt-6 grid gap-3 md:grid-cols-2 md:gap-4">
        <BoosterCard v-for="booster in boosters" :key="booster.id" :booster="booster" />
      </div>
    </section>

    <!-- ── 全部服务 ───────────────────────────────────── -->
    <section class="bx-container mt-16 md:mt-24">
      <div v-reveal class="bx-reveal">
        <p class="bx-eyebrow">All services</p>
        <h2 class="bx-display mt-2 text-4xl md:text-5xl">全部服务</h2>
      </div>
      <div class="bx-scroll-x -mx-4 mt-6 px-4 md:mx-0 md:px-0">
        <button type="button" class="bx-chip" :class="{ 'bx-chip-active': activeCategory === null }" @click="selectCategory(null)">全部</button>
        <button
          v-for="category in categories"
          :key="category.id"
          type="button"
          class="bx-chip"
          :class="{ 'bx-chip-active': activeCategory === category.id }"
          @click="selectCategory(category.id)"
        >{{ category.name }}</button>
      </div>

      <div v-if="loading" class="mt-6 grid grid-cols-2 gap-3 md:grid-cols-4 md:gap-4">
        <div v-for="n in 8" :key="n" class="bx-skeleton aspect-[3/4]" />
      </div>
      <div v-else class="mt-6 grid grid-cols-2 gap-3 md:grid-cols-4 md:gap-4">
        <ProductCard v-for="product in products" :key="product.id" :product="product" />
      </div>
      <p v-if="!loading && !errors.products && !products.length" class="py-16 text-center bx-muted">该分类下暂时没有服务</p>
      <div v-if="page < pages" class="mt-8 flex justify-center">
        <button type="button" class="bx-btn bx-btn-ghost" :disabled="loadingMore" @click="loadMore">
          {{ loadingMore ? '加载中…' : '加载更多' }}
        </button>
      </div>
    </section>
  </BossShell>
</template>

<style scoped>
.home-photo {
  position: absolute;
  inset: 3.5rem 0 0 auto;
  width: 65%;
  pointer-events: none;
  isolation: isolate;
  mask-image: linear-gradient(to right, transparent, #000 34%), linear-gradient(to bottom, transparent, #000 8%, #000 84%, transparent);
  mask-composite: intersect;
}
.home-photo img { width: 100%; height: 100%; object-fit: cover; object-position: center 55%; filter: saturate(.25); }
.home-photo::after {
  content: '';
  position: absolute;
  inset: 0;
  background: radial-gradient(ellipse at 85% 62%, rgb(255 77 29 / .9), rgb(232 85 40 / .69) 18%, transparent 48%);
  mix-blend-mode: color;
}
.home-photo-credit {
  position: absolute;
  right: 1rem;
  bottom: .75rem;
  padding: .35rem .65rem;
  border-radius: .4rem;
  background: rgb(16 18 19 / .82);
  color: #fff;
  font-size: .75rem;
}
.home-photo-credit:hover { text-decoration: underline; }
.home-photo-credit:focus-visible { outline: 2px solid currentColor; outline-offset: 2px; }
@media (max-width: 767px) {
  .home-intro { padding-top: calc(3.5rem + clamp(128px, 38vw, 192px) + 8px); }
  .home-photo {
    inset: 3.5rem 0 auto;
    width: 100%;
    height: clamp(128px, 38vw, 192px);
    mask-image: linear-gradient(to bottom, transparent, #000 10%, #000 75%, transparent);
  }
  .home-photo-credit { top: 4.2rem; bottom: auto; right: .75rem; }
}
.search-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  max-width: 560px;
  padding: 6px 6px 6px 14px;
  border-radius: 999px;
  background: var(--bx-glass);
  border: 1px solid var(--bx-line-strong);
  backdrop-filter: blur(18px);
  -webkit-backdrop-filter: blur(18px);
}
.entry-nav { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); column-gap: 12px; }
.entry-card {
  display: flex;
  align-items: center;
  gap: 8px;
  min-height: 48px;
  padding: 8px 12px;
  border-radius: 14px;
  background: var(--bx-surface);
  border: 1px solid var(--bx-line);
  transition: border-color 0.2s;
}
.entry-card:hover { border-color: var(--bx-line-strong); }
.entry-card:focus-visible { outline: 2px solid var(--bx-accent); outline-offset: 2px; }
.entry-card__title { font-weight: 600; }
.entry-card__description { display: none; }
.entry-card__icon {
  display: inline-flex;
  height: 28px;
  width: 28px;
  align-items: center;
  justify-content: center;
  border-radius: 12px;
  background: var(--bx-surface-2);
}
.entry-card--secondary {
  min-height: 44px;
  justify-content: center;
  color: var(--bx-ink-2);
  border: 0;
  background: transparent;
  font-size: 14px;
}
.entry-card--secondary .entry-card__title { font-weight: 400; }
.entry-card--secondary .entry-card__icon { display: none; }
.entry-card--secondary:hover { text-decoration: underline; }
@media (min-width: 768px) {
  .entry-nav { grid-template-columns: repeat(2, minmax(0, 2fr)) repeat(2, minmax(0, 1fr)); gap: 16px; }
  .entry-card { flex-wrap: wrap; padding: 16px 20px; }
  .entry-card__description { display: flex; flex-basis: 100%; align-items: center; justify-content: space-between; font-size: 14px; }
  .entry-card--secondary .entry-card__description { display: none; }
}
.notice {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 12px 14px;
  border-radius: 14px;
  background: var(--bx-surface);
  border: 1px solid var(--bx-line);
}
</style>
