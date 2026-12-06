<script setup>
defineProps({ reviews: { type: Array, default: () => [] }, targets: { type: Array, default: () => [] }, userId: Number, isOwner: Boolean, isBooster: Boolean, editing: Boolean })
const form = defineModel('form', { type: Object, required: true })
const emit = defineEmits(['edit', 'submit', 'cancel'])
</script>
<template>
  <section class="surface-card space-y-4 p-6 sm:p-8">
    <h3 class="section-title !text-2xl">{{ isBooster ? '给老板留个评价' : '说说这次体验' }}</h3>
    <div v-for="review in reviews" :key="review.id" class="stat-card"><div class="flex items-center justify-between gap-3"><span class="text-sm text-ink-2">{{ review.reviewer?.username }}</span><span class="text-warning">{{ '★'.repeat(review.rating) }}{{ '☆'.repeat(5 - review.rating) }}</span></div><p v-if="review.content" class="mt-2 text-sm text-ink-2">{{ review.content }}</p><button v-if="review.reviewer_id === userId" type="button" class="btn-ghost mt-2 !px-3 !py-1 !text-xs" @click="emit('edit', review)">修改</button></div>
    <div v-if="targets.length || editing" class="stat-card space-y-3"><p class="info-tile__label">{{ editing ? '修改评价' : '写评价' }}</p><label v-if="isOwner && !editing && targets.length > 1" class="label">评价对象<select class="input" :value="form.target_id || targets[0]?.id" @change="form.target_id = Number($event.target.value)"><option v-for="target in targets" :key="target.id" :value="target.id">{{ target.name }}</option></select></label><div class="flex gap-1" role="group" aria-label="评分"><button v-for="star in 5" :key="star" type="button" class="min-h-11 min-w-11 text-2xl" :class="star <= form.rating ? 'text-warning' : 'text-ink-3'" :aria-label="`${star} 星`" :aria-pressed="star <= form.rating" @click="form.rating = star">★</button></div><textarea v-model="form.content" class="input resize-none" maxlength="2000" aria-label="评价内容" :placeholder="isOwner ? '打法怎么样？服务达到预期了吗？' : '老板好配合吗？沟通顺畅吗？'" /><div class="flex gap-2"><button type="button" class="btn-primary !px-4 !py-2" @click="emit('submit')">{{ editing ? '保存修改' : '说说这次体验' }}</button><button v-if="editing" type="button" class="btn-ghost !px-4 !py-2" @click="emit('cancel')">取消</button></div></div>
  </section>
</template>
