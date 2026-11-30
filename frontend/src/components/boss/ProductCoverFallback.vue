<script setup>
defineProps({ product: { type: Object, required: true } })
</script>

<template>
  <div class="service-cover" aria-hidden="true">
    <span class="service-cover__title">{{ product.game_name || product.category_name || product.title }}</span>
    <span v-if="product.game_name && product.category_name && product.category_name !== product.game_name" class="service-cover__category">
      {{ product.category_name }}
    </span>
  </div>
</template>

<style scoped>
.service-cover {
  display: flex;
  height: 100%;
  flex-direction: column;
  justify-content: end;
  gap: 4px;
  padding: clamp(12px, 7%, 32px);
  background: var(--bx-surface-2);
  color: var(--bx-ink);
}
.service-cover__title {
  font-family: var(--bx-font-display);
  font-size: clamp(18px, 2.4vw, 34px);
  line-height: 1.2;
  overflow-wrap: anywhere;
  text-wrap: balance;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.service-cover__category { font-size: 12px; color: var(--bx-ink-2); }
</style>
