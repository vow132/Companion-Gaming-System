<script setup>
import { safeHtml } from '@/utils/safeHtml'
/** 商品详情：封面、价格、已售、标签、规格选择、服务详情、立即预约。 */
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import BossShell from '@/components/boss/BossShell.vue'
import BottomSheet from '@/components/boss/BottomSheet.vue'
import BxIcon from '@/components/boss/BxIcon.vue'
import EmptyState from '@/components/boss/EmptyState.vue'
import ProductCoupons from '@/components/boss/ProductCoupons.vue'
import ProductCoverFallback from '@/components/boss/ProductCoverFallback.vue'
import { LEVEL_LABEL, bossApi, errorText, formatMoney } from '@/api/boss'
import { useAuthStore } from '@/stores/auth'
import { useChatStore } from '@/stores/chat'

const route = useRoute()
const router = useRouter()
const authStore = useAuthStore()
const chatStore = useChatStore()
const supportBusy = ref(false)
const supportError = ref('')

async function contactSupport() {
  if (!authStore.isAuthenticated) {
    router.push({ name: 'login', query: { redirect: route.fullPath } })
    return
  }
  supportBusy.value = true
  supportError.value = ''
  try {
    const result = await chatStore.startAdminConversation()
    if (!result.success) throw new Error(result.error || '客服会话创建失败')
    router.push({ name: 'chat-detail', params: { id: result.data.id } })
  } catch (e) { supportError.value = errorText(e, '联系平台失败，请重试') }
  finally { supportBusy.value = false }
}

const product = ref(null)
const loading = ref(true)
const error = ref('')
const skuId = ref(null)
const sheetOpen = ref(false)
const activeImage = ref(0)

const sku = computed(() => product.value?.skus.find((item) => item.id === skuId.value) || null)
const price = computed(() => (sku.value ? sku.value.price : product.value?.min_price))
const limitReached = computed(() => {
  const p = product.value
  return !!(p?.daily_limit && p.today_ordered != null && p.today_ordered >= p.daily_limit)
})
const images = computed(() => {
  if (product.value?.cover_images?.length) return product.value.cover_images
  return product.value?.cover_image ? [product.value.cover_image] : []
})

function book() {
  if (!sku.value) {
    sheetOpen.value = true
    return
  }
  router.push({
    name: 'boss-checkout',
    params: { id: product.value.id },
    query: { sku: sku.value.id, booster: route.query.booster || undefined },
  })
}

function confirmSku() {
  if (!sku.value) return
  sheetOpen.value = false
  book()
}

onMounted(async () => {
  try {
    product.value = await bossApi.product(route.params.id)
    if (product.value.skus.length === 1) skuId.value = product.value.skus[0].id
  } catch (e) {
    error.value = errorText(e, '服务不存在或已下架')
  } finally {
    loading.value = false
  }
})
</script>

<template>
  <BossShell title="服务详情" hide-tabbar>
    <div v-if="loading" class="bx-container pt-6">
      <div class="bx-skeleton aspect-[4/3] md:aspect-[16/7]" />
      <div class="bx-skeleton mt-6 h-8 w-2/3" />
      <div class="bx-skeleton mt-3 h-5 w-1/2" />
    </div>

    <EmptyState v-else-if="error" :title="error" hint="返回首页看看其他服务">
      <router-link :to="{ name: 'home' }" class="bx-btn bx-btn-primary">回到首页</router-link>
    </EmptyState>

    <div v-else-if="product" class="bx-container pb-32 pt-0 md:pb-16 md:pt-10">
      <div class="md:grid md:grid-cols-[1.1fr_1fr] md:gap-12">
        <!-- 图集 -->
        <section class="-mx-4 md:mx-0">
          <div class="gallery">
            <img v-if="images.length" :src="images[activeImage]" :alt="product.title" class="h-full w-full object-cover" />
            <ProductCoverFallback v-else :product="product" />
          </div>
          <div v-if="images.length > 1" class="bx-scroll-x mt-3 px-4 md:px-0">
            <button
              v-for="(image, index) in images"
              :key="image"
              type="button"
              class="thumb"
              :class="{ 'thumb--active': index === activeImage }"
              :aria-label="`查看第 ${index + 1} 张图`"
              @click="activeImage = index"
            >
              <img :src="image" alt="" class="h-full w-full object-cover" />
            </button>
          </div>
        </section>

        <!-- 信息 -->
        <section class="relative">
          <div class="info-card md:sticky md:top-24">
            <div class="flex items-end justify-between gap-3">
              <p class="flex items-baseline gap-1">
                <span class="bx-price text-xl">¥</span>
                <span class="bx-price text-[52px]">{{ formatMoney(price) }}</span>
                <span class="text-sm bx-faint">/单{{ sku ? '' : '起' }}</span>
              </p>
              <span class="bx-tag bx-tag-quiet bx-num">已售 {{ product.sold_count }}</span>
            </div>

            <div class="mt-4 flex flex-wrap gap-1.5">
              <span v-for="tag in product.tags" :key="tag" class="bx-tag">{{ tag }}</span>
              <span v-if="product.daily_limit" class="bx-tag bx-tag-quiet">每日限购 {{ product.daily_limit }} 件</span>
            </div>

            <h1 class="mt-4 text-[22px] font-semibold leading-snug md:text-[28px]">{{ product.title }}</h1>
            <p v-if="product.subtitle" class="mt-2 text-[15px] leading-relaxed bx-muted">{{ product.subtitle }}</p>

            <div class="bx-divider my-6" />

            <p class="bx-field-label">选择规格</p>
            <div class="grid grid-cols-2 gap-2">
              <button
                v-for="item in product.skus"
                :key="item.id"
                type="button"
                class="sku"
                :class="{ 'sku--active': skuId === item.id }"
                @click="skuId = item.id"
              >
                <span class="flex items-center gap-1.5 text-sm font-semibold">
                  <BxIcon v-if="skuId === item.id" name="check" :size="14" />{{ item.name }}
                </span>
                <span class="mt-1 flex items-center justify-between text-xs">
                  <span class="bx-faint">{{ item.required_level ? `需${LEVEL_LABEL[item.required_level]}` : '所有打手' }}</span>
                  <span class="bx-num" style="color: var(--bx-accent)">¥{{ formatMoney(item.price) }}</span>
                </span>
              </button>
            </div>

            <div class="mt-6 flex items-center gap-3 text-xs bx-muted">
              <BxIcon name="shield" :size="16" />
              <span>资金托管，打手完成并经你确认后才结算</span>
            </div>
            <div class="mt-2 flex items-center gap-3 text-xs bx-muted">
              <BxIcon name="users" :size="16" />
              <span class="bx-num">{{ product.booster_count }} 位达人可接此服务</span>
            </div>

            <div class="mt-8 hidden gap-3 md:flex">
              <button type="button" class="bx-btn bx-btn-ghost" :disabled="supportBusy" @click="contactSupport">联系客服</button>
              <router-link :to="{ name: 'boss-boosters', query: { product: product.id, category: product.category_id } }" class="bx-btn bx-btn-ghost">看看达人</router-link>
              <button type="button" class="bx-btn bx-btn-primary flex-1" :disabled="limitReached" @click="book">
                {{ limitReached ? '今日已达限购数量' : '立即预约' }}
              </button>
            </div>
            <p v-if="supportError" role="alert" class="mt-3 text-sm bx-muted">{{ supportError }}</p>
            <ProductCoupons :total="price" />
          </div>
        </section>
      </div>

      <section class="mt-12 md:mt-20 md:max-w-3xl">
        <div class="flex items-center gap-4">
          <h2 class="bx-display text-3xl md:text-4xl">服务详情</h2>
          <span class="bx-divider flex-1" />
        </div>
        <!-- 后端已用 html_sanitizer 清洗 -->
        <div v-if="product.detail" class="bx-prose mt-6" v-html="safeHtml(product.detail)" />
        <p v-else class="mt-6 bx-muted">暂无更多说明，可下单后与达人沟通细节。</p>
      </section>
    </div>

    <!-- 手机底部操作条 -->
    <div v-if="product" class="action-bar md:hidden">
      <button type="button" :disabled="supportBusy" @click="contactSupport" class="flex min-h-11 flex-col items-center gap-0.5 px-2 text-[11px] bx-muted">
        <BxIcon name="chat" :size="20" />客服
      </button>
      <button type="button" class="bx-btn bx-btn-primary flex-1" :disabled="limitReached" @click="book">
        {{ limitReached ? '今日已达限购' : sku ? `立即预约 · ¥${formatMoney(sku.price)}` : '立即预约' }}
      </button>
    </div>

    <BottomSheet :open="sheetOpen" title="选择规格" @close="sheetOpen = false">
      <div v-if="product" class="grid gap-2">
        <button
          v-for="item in product.skus"
          :key="item.id"
          type="button"
          class="sku sku--row"
          :class="{ 'sku--active': skuId === item.id }"
          @click="skuId = item.id"
        >
          <span class="text-[15px] font-semibold">{{ item.name }}</span>
          <span class="text-xs bx-faint">{{ item.required_level ? `需${LEVEL_LABEL[item.required_level]}` : '所有打手' }}</span>
          <span class="ml-auto bx-price text-2xl">¥{{ formatMoney(item.price) }}</span>
        </button>
      </div>
      <template #footer>
        <button type="button" class="bx-btn bx-btn-primary bx-btn-block" :disabled="!sku" @click="confirmSku">确定</button>
      </template>
    </BottomSheet>
  </BossShell>
</template>

<style scoped>
.gallery {
  position: relative;
  aspect-ratio: 4 / 3;
  overflow: hidden;
  background: var(--bx-surface-2);
}
@media (min-width: 768px) {
  .gallery { border-radius: 28px; border: 1px solid var(--bx-line); }
}
.thumb {
  height: 64px;
  width: 64px;
  flex-shrink: 0;
  overflow: hidden;
  border-radius: 12px;
  opacity: 0.6;
  border: 1px solid var(--bx-line);
  transition: opacity 0.2s;
}
.thumb--active { opacity: 1; border-color: var(--bx-ink); }
.info-card { padding-top: 20px; }
@media (min-width: 768px) {
  .info-card { padding: 28px; border-radius: 28px; background: var(--bx-surface); border: 1px solid var(--bx-line); }
}
.sku {
  display: flex;
  flex-direction: column;
  padding: 12px 14px;
  border-radius: 14px;
  text-align: left;
  border: 1px solid var(--bx-line-strong);
  transition: border-color 0.2s, background-color 0.2s;
}
.sku:hover { border-color: var(--bx-ink-3); }
.sku--active { border-color: var(--bx-accent); background: var(--bx-accent-soft); }
.sku--row { flex-direction: row; align-items: center; gap: 10px; padding: 16px; }
.action-bar {
  position: fixed;
  left: 0;
  right: 0;
  bottom: 0;
  z-index: 40;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 16px calc(10px + env(safe-area-inset-bottom));
  background: var(--bx-glass);
  backdrop-filter: blur(18px);
  -webkit-backdrop-filter: blur(18px);
  border-top: 1px solid var(--bx-line);
}
</style>
