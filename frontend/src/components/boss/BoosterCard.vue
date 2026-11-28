<script setup>
/** 达人卡：头像、等级、状态、简介、可接服务前几项、下单入口。 */
import { computed } from 'vue'

import BxIcon from '@/components/boss/BxIcon.vue'
import { LEVEL_LABEL, WORK_STATUS_LABEL, formatMoney } from '@/api/boss'

const props = defineProps({
  booster: { type: Object, required: true },
})

const initial = computed(() => (props.booster.username || '?').slice(0, 1))
const isAce = computed(() => props.booster.booster_level === 'ACE')
const resting = computed(() => props.booster.work_status === 'RESTING')
</script>

<template>
  <article class="booster-card">
    <header class="flex items-start gap-3.5">
      <router-link :to="{ name: 'boss-booster', params: { id: booster.id } }" class="relative shrink-0">
        <img v-if="booster.avatar_url" :src="booster.avatar_url" class="h-14 w-14 rounded-2xl object-cover" alt="" />
        <span v-else class="booster-card__avatar">{{ initial }}</span>
        <span v-if="isAce" class="booster-card__ace" title="王牌打手"><BxIcon name="crown" :size="11" /></span>
      </router-link>
      <div class="min-w-0 flex-1">
        <div class="flex items-center gap-2">
          <router-link :to="{ name: 'boss-booster', params: { id: booster.id } }" class="truncate text-[16px] font-semibold hover:underline">
            {{ booster.username }}
          </router-link>
          <span v-if="booster.gender" class="text-xs bx-faint">{{ booster.gender === 'FEMALE' ? '♀' : '♂' }}</span>
        </div>
        <div class="mt-1.5 flex flex-wrap items-center gap-2">
          <span class="bx-status" :class="`bx-status-${booster.work_status}`">{{ WORK_STATUS_LABEL[booster.work_status] }}</span>
          <span class="text-xs bx-muted">{{ LEVEL_LABEL[booster.booster_level] }}</span>
          <span v-if="booster.rating_avg" class="flex items-center gap-0.5 text-xs bx-muted bx-num">
            <BxIcon name="star" :size="12" />{{ booster.rating_avg }}
          </span>
          <span class="text-xs bx-faint bx-num">完成 {{ booster.completed_orders }} 单</span>
        </div>
      </div>
      <router-link
        :to="{ name: 'boss-booster', params: { id: booster.id } }"
        class="bx-btn bx-btn-sm shrink-0"
        :class="resting ? 'bx-btn-ghost' : 'bx-btn-primary'"
      >{{ resting ? '已休息' : '下单' }}</router-link>
    </header>

    <p v-if="booster.bio" class="mt-3 line-clamp-2 text-sm leading-relaxed bx-muted">{{ booster.bio }}</p>

    <div v-if="booster.services?.length" class="mt-4">
      <p class="mb-2 text-xs bx-faint">提供服务（{{ booster.service_count }}）</p>
      <ul class="divide-y booster-card__list">
        <li v-for="service in booster.services" :key="`${service.kind}-${service.id}`">
          <router-link
            :to="service.kind === 'PRODUCT'
              ? { name: 'boss-product', params: { id: service.id }, query: { booster: booster.id } }
              : { name: 'boss-booster', params: { id: booster.id }, hash: `#service-${service.id}` }"
            class="flex items-center gap-3 py-2.5 text-sm"
          >
            <span class="min-w-0 flex-1 truncate">{{ service.title }}</span>
            <span class="text-xs bx-faint bx-num">销量 {{ service.sold_count }}</span>
            <span class="bx-price w-16 text-right text-lg">¥{{ formatMoney(service.price) }}</span>
          </router-link>
        </li>
      </ul>
      <router-link
        v-if="booster.service_count > booster.services.length"
        :to="{ name: 'boss-booster', params: { id: booster.id } }"
        class="mt-1 inline-flex items-center gap-1 text-xs bx-muted hover:underline"
      >查看全部 <BxIcon name="chevron" :size="12" /></router-link>
    </div>
  </article>
</template>

<style scoped>
.booster-card {
  padding: 18px;
  border-radius: 20px;
  background: var(--bx-surface);
  border: 1px solid var(--bx-line);
  transition: border-color 0.3s;
}
.booster-card:hover { border-color: var(--bx-line-strong); }
.booster-card__avatar {
  display: inline-flex;
  height: 56px;
  width: 56px;
  align-items: center;
  justify-content: center;
  border-radius: 16px;
  font-family: var(--bx-font-display);
  font-size: 26px;
  color: var(--bx-ink);
  background: linear-gradient(140deg, var(--bx-accent-soft), var(--bx-surface-2));
  box-shadow: inset 0 0 0 1px var(--bx-line-strong);
}
.booster-card__ace {
  position: absolute;
  right: -4px;
  bottom: -4px;
  display: inline-flex;
  height: 20px;
  width: 20px;
  align-items: center;
  justify-content: center;
  border-radius: 999px;
  color: #fff;
  background: var(--bx-accent);
  box-shadow: 0 0 0 2px var(--bx-surface);
}
.booster-card__list { border-color: var(--bx-line); }
.booster-card__list > li + li { border-top: 1px solid var(--bx-line); }
</style>
