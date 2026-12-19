<script setup>
import { formatMoney } from '@/api/boss'
import ProductCoverFallback from './ProductCoverFallback.vue'

defineProps({
  product: { type: Object, required: true },
  compact: { type: Boolean, default: false },
  featuredRow: { type: Boolean, default: false },
})

</script>

<template>
  <router-link
    :to="{ name: 'boss-product', params: { id: product.id } }"
    class="product-card group"
    :class="{ 'product-card--featured-row': featuredRow }"
  >
    <div class="product-card__media">
      <img
        v-if="product.cover_image"
        :src="product.cover_image"
        :alt="product.title"
        class="h-full w-full object-cover transition-transform duration-700 group-hover:scale-[1.04]"
        loading="lazy"
      />
      <ProductCoverFallback v-else :product="product" />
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
          <span class="ml-0.5 text-xs bx-muted">/单起</span>
        </p>
        <span class="text-xs bx-muted bx-num">已售 {{ product.sold_count }}</span>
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
.product-card__media::after {
  content: '';
  position: absolute;
  inset: 60% 0 0;
  background: linear-gradient(transparent, rgba(12, 10, 9, 0.24));
  pointer-events: none;
}
.product-card__badge {
  position: absolute;
  top: 10px;
  right: 10px;
  z-index: 1;
  height: 24px;
  padding: 0 10px;
  border-radius: 999px;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 11px;
  font-weight: 600;
  color: #f8ecd0;
  background: rgba(16, 14, 12, 0.68);
  backdrop-filter: blur(10px);
  border: 1px solid rgba(237, 207, 136, 0.36);
}
.product-card__badge::before {
  content: '';
  width: 5px;
  height: 5px;
  border-radius: 999px;
  background: #edcf88;
}
@media (max-width: 767px) {
  .product-card--featured-row { display: grid; grid-template-columns: 32% minmax(0, 1fr); }
  .product-card--featured-row .product-card__media { aspect-ratio: auto; min-height: 104px; }
  .product-card--featured-row .product-card__badge { display: none; }
}
@media (prefers-reduced-motion: reduce) {
  .product-card, .product-card img { transition: none; }
  .product-card:hover, .product-card:hover img { transform: none; }
}
</style>
