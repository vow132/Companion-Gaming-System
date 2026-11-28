<script setup>
/**
 * 商品卡：封面 + 标题 + 标签 + 价格 / 已售。
 * 没有封面图时生成按商品 id 固定的渐变封面，避免空白占位。
 */
import { computed } from 'vue'

import { formatMoney } from '@/api/boss'

const props = defineProps({
  product: { type: Object, required: true },
  compact: { type: Boolean, default: false },
})

const PALETTES = [
  ['#ff7a50', '#3b3fb5', '#f2efe9'],
  ['#6a6ff0', '#0f766e', '#f6d6b8'],
  ['#e4572e', '#2a2a6c', '#ffd1a8'],
  ['#14b8a6', '#4338ca', '#fde68a'],
  ['#f472b6', '#1e3a8a', '#fde2e4'],
  ['#f59e0b', '#7c2d12', '#fff1d6'],
]
const palette = computed(() => PALETTES[props.product.id % PALETTES.length])
const coverStyle = computed(() => {
  const [a, b, c] = palette.value
  return {
    background: `radial-gradient(120% 90% at 85% 10%, ${a} 0%, transparent 55%),
      radial-gradient(90% 80% at 10% 90%, ${b} 0%, transparent 60%),
      radial-gradient(60% 50% at 60% 70%, ${c}55 0%, transparent 70%), #121214`,
  }
})
const serial = computed(() => String(props.product.id).padStart(2, '0'))
</script>

<template>
  <router-link
    :to="{ name: 'boss-product', params: { id: product.id } }"
    class="product-card group"
  >
    <div class="product-card__media">
      <img
        v-if="product.cover_image"
        :src="product.cover_image"
        :alt="product.title"
        class="h-full w-full object-cover transition-transform duration-700 group-hover:scale-[1.04]"
        loading="lazy"
      />
      <div v-else class="product-card__art" :style="coverStyle">
        <span class="bx-eyebrow !text-white/70">{{ product.category_name || product.game_name || '平台精选' }}</span>
        <span class="bx-display text-[44px] text-white/90">No.{{ serial }}</span>
        <div class="bx-grain" style="opacity: 0.12" />
      </div>
      <span v-if="product.is_featured" class="product-card__badge">精选</span>
    </div>
    <div class="flex flex-1 flex-col gap-2 p-3.5 md:p-4">
      <h3 class="line-clamp-2 text-[15px] font-semibold leading-snug" :class="compact ? 'min-h-0' : 'min-h-[2.6em]'">
        {{ product.title }}
      </h3>
      <div v-if="product.tags?.length && !compact" class="flex flex-wrap gap-1">
        <span v-for="tag in product.tags.slice(0, 2)" :key="tag" class="bx-tag">{{ tag }}</span>
      </div>
      <div class="mt-auto flex items-end justify-between pt-1">
        <p class="flex items-baseline gap-0.5">
          <span class="text-sm bx-price">¥</span>
          <span class="bx-price text-[26px]">{{ formatMoney(product.min_price) }}</span>
          <span class="ml-0.5 text-xs bx-faint">/单起</span>
        </p>
        <span class="text-xs bx-faint bx-num">已售 {{ product.sold_count }}</span>
      </div>
    </div>
  </router-link>
</template>

<style scoped>
.product-card {
  height: 100%;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  border-radius: 20px;
  background: var(--bx-surface);
  border: 1px solid var(--bx-line);
  transition: transform 0.5s var(--bx-ease), border-color 0.3s, box-shadow 0.5s var(--bx-ease);
}
.product-card:hover {
  transform: translateY(-3px);
  border-color: var(--bx-line-strong);
  box-shadow: var(--bx-shadow-pop);
}
.product-card__media {
  position: relative;
  aspect-ratio: 4 / 3;
  overflow: hidden;
  background: var(--bx-surface-2);
}
.product-card__art {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  padding: 14px;
}
.product-card__badge {
  position: absolute;
  top: 10px;
  right: 10px;
  height: 24px;
  padding: 0 10px;
  border-radius: 999px;
  display: inline-flex;
  align-items: center;
  font-size: 11px;
  font-weight: 600;
  color: #fff;
  background: rgba(10, 10, 12, 0.55);
  backdrop-filter: blur(8px);
  border: 1px solid rgba(255, 255, 255, 0.18);
}
</style>
