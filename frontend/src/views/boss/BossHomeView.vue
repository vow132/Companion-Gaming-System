<script setup>
/**
 * 老板端首页：摄影主视觉 + 搜索 + 入口卡片 + 公告 + 精选商品 + 在线达人 + 全部商品。
 * 参考站（dl.anaaa.cn）的信息结构，视觉参考 Unicorn Studio。
 */
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { BadgeCheck, ShieldCheck, Sparkles } from 'lucide-vue-next'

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
const announcements = ref([])
const activeCategory = ref(null)
const loading = ref(true)
const loadingMore = ref(false)
const page = ref(1)
const pages = ref(1)

const siteName = computed(() => siteStore.settings.site_name || '游戏服务平台')
const notice = computed(() => announcements.value[0]?.title || '下单资金由平台托管，验收后结算')

// 老板最常用的是「发需求」，放第一位（原来只能在「我的」列表里找到）；
// 客户点单榜仍可在排行榜页切换查看。
const entries = computed(() => [
  { key: 'publish', title: '发布需求', sub: '自定玩法和预算', icon: 'plus', to: { name: 'order-create' } },
  { key: 'boosters', title: '找达人', sub: '按状态和等级挑选', icon: 'users', to: { name: 'boss-boosters' } },
  { key: 'rank-b', title: '陪玩榜', sub: '本周接单排行', icon: 'trophy', to: { name: 'boss-rank', query: { tab: 'booster' } } },
  authStore.isAdmin
    ? { key: 'admin', title: '管理后台', sub: '处理运营事务', icon: 'settings', to: { name: 'admin' } }
    : authStore.isBooster
    ? { key: 'desk', title: '打手工作台', sub: '前往接单大厅', icon: 'briefcase', to: { name: 'hall' } }
    : { key: 'apply', title: '陪玩入驻', sub: '提交入驻申请', icon: 'user-add', to: { name: 'boss-apply' } },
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
    else if (name === 'boosters') boosters.value = (await bossApi.boosters({ work_status: 'AVAILABLE', sort: 'level', page_size: 4 })).items
    else if (name === 'announcements') {
      const data = await bossApi.announcements()
      announcements.value = Array.isArray(data) ? data : data.items || []
    }
  } catch {
    errors.value[name] = { categories: '商品分类加载失败', featured: '精选商品加载失败', boosters: '达人推荐加载失败', announcements: '公告加载失败' }[name]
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
  for (const name of ['categories', 'featured', 'boosters', 'announcements']) loadSection(name)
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
      <div class="bx-grain" aria-hidden="true" />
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
        <div v-reveal class="bx-reveal bx-trust-strip mt-4" style="--bx-delay: 300ms" aria-label="平台保障">
          <span class="bx-trust-item"><ShieldCheck :size="14" style="color: var(--bx-accent)" aria-hidden="true" />资金平台托管</span>
          <span class="bx-trust-item"><BadgeCheck :size="14" style="color: var(--bx-accent)" aria-hidden="true" />达人实名与试音审核</span>
          <span class="bx-trust-item"><Sparkles :size="14" style="color: var(--bx-accent)" aria-hidden="true" />不满意可申诉赔付</span>
        </div>
      </div>
    </section>

    <!-- ── 入口卡片 ───────────────────────────────────── -->
    <section class="bx-container md:mt-4">
      <nav class="entry-nav" aria-label="俱乐部服务入口">
        <router-link
          v-for="entry in entries"
          :key="entry.key"
          :to="entry.to"
          class="entry-card"
          :class="{ 'entry-card--publish': entry.key === 'publish' }"
        >
          <span class="entry-card__icon"><BxIcon :name="entry.icon" :size="20" /></span>
          <span class="entry-card__copy">
            <span class="entry-card__title">{{ entry.title }}</span>
            <span class="entry-card__description">{{ entry.sub }}</span>
          </span>
          <BxIcon name="chevron" :size="14" class="entry-card__arrow" />
        </router-link>
      </nav>

      <div class="notice mt-3">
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
      <div class="mt-6 bx-roster-grid">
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
@media (max-width: 767px) {
  .home-intro { padding-top: calc(3.5rem + clamp(128px, 38vw, 192px) + 8px); }
  .home-photo {
    inset: 3.5rem 0 auto;
    width: 100%;
    height: clamp(128px, 38vw, 192px);
    mask-image: linear-gradient(to bottom, transparent, #000 10%, #000 75%, transparent);
  }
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
  box-shadow: 0 12px 32px -20px rgba(20, 18, 16, 0.3);
  backdrop-filter: blur(18px);
  -webkit-backdrop-filter: blur(18px);
  transition: border-color 0.2s var(--bx-ease), box-shadow 0.2s var(--bx-ease);
}
.search-bar:focus-within {
  border-color: var(--bx-accent);
  box-shadow: 0 0 0 4px var(--bx-accent-soft), 0 16px 36px -22px rgba(20, 18, 16, 0.35);
}
.entry-nav {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 1px;
  overflow: hidden;
  border: 1px solid var(--bx-line-strong);
  border-radius: 18px;
  background: var(--bx-line);
  box-shadow: var(--bx-shadow);
}
.entry-card {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  align-items: center;
  gap: 8px;
  min-height: 76px;
  padding: 12px;
  background: var(--bx-surface);
  color: var(--bx-ink);
  text-decoration: none;
  transition: background-color 0.2s var(--bx-ease);
}
.entry-card:hover, .entry-card:focus-visible { background: var(--bx-surface-2); }
.entry-card:focus-visible { outline: 2px solid var(--bx-accent); outline-offset: -3px; }
.entry-card__copy { display: grid; gap: 4px; }
.entry-card__title { font-size: 16px; line-height: 1.25; font-weight: 600; }
.entry-card__description { color: var(--bx-ink-2); font-size: 12px; line-height: 1.5; }
.entry-card__icon {
  display: grid;
  place-items: center;
  width: 32px;
  height: 32px;
  border: 1px solid var(--bx-line-strong);
  border-radius: 10px;
  color: var(--bx-ink-2);
  background: var(--bx-surface-2);
  transition: transform 0.25s var(--bx-ease), border-color 0.2s;
}
.entry-card:hover .entry-card__icon { transform: scale(1.04); border-color: var(--bx-accent); color: var(--bx-accent); }
.entry-card--publish .entry-card__icon {
  background: linear-gradient(135deg, var(--bx-accent), #c6431e);
  border-color: transparent;
  color: #fff;
  box-shadow: 0 8px 18px -10px rgba(228, 87, 46, 0.72);
}
.entry-card--publish:hover .entry-card__icon { color: #fff; }
.entry-card__arrow { display: none; transition: transform 0.22s var(--bx-ease), color 0.2s; }
@media (min-width: 768px) {
  .entry-nav { grid-template-columns: repeat(4, minmax(0, 1fr)); }
  .entry-card { min-height: 88px; padding: 16px; }
}
@media (min-width: 1024px) {
  .entry-card { grid-template-columns: auto minmax(0, 1fr) auto; gap: 12px; padding: 20px; }
  .entry-card__icon { width: 40px; height: 40px; border-radius: 12px; }
  .entry-card__arrow { display: block; color: var(--bx-ink-3); }
  .entry-card:hover .entry-card__arrow, .entry-card:focus-visible .entry-card__arrow { color: var(--bx-accent); transform: translateX(3px); }
}
.notice {
  position: relative;
  display: flex;
  align-items: center;
  gap: 10px;
  overflow: hidden;
  padding: 12px 16px;
  border-radius: 14px;
  background: var(--bx-surface);
  border: 1px solid var(--bx-line);
}
.notice::before {
  content: '';
  position: absolute;
  left: 0;
  top: 8px;
  bottom: 8px;
  width: 3px;
  border-radius: 0 3px 3px 0;
  background: var(--bx-accent);
}
</style>
