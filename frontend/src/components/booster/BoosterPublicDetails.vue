<script setup>
import { computed, ref, watch } from 'vue'
const props = defineProps({ profile: { type: Object, required: true } })
const audioError = ref(false)
const weekdays = ['周一','周二','周三','周四','周五','周六','周日']
const visible = computed(() => props.profile.voice_url || props.profile.heroes?.length || props.profile.rank_tags?.length || props.profile.regular_hours?.length)
watch(() => props.profile.voice_url, () => { audioError.value = false })
</script>
<template>
  <section v-if="visible" class="mt-4 space-y-5 rounded-[22px] border bx-hairline p-5" style="background:var(--bx-surface)">
    <div v-if="profile.voice_url"><h2 class="text-sm font-medium">语音介绍 <span v-if="profile.voice_duration_seconds" class="ml-2 text-xs bx-faint">{{ Math.ceil(profile.voice_duration_seconds) }}秒</span></h2><audio :src="profile.voice_url" :key="profile.voice_url" controls preload="metadata" class="mt-2 w-full" aria-label="达人语音介绍" @error="audioError = true" /><p v-if="audioError" class="mt-2 text-xs bx-muted" role="status">语音暂时无法播放，请刷新页面后重试。</p></div>
    <div v-if="profile.heroes?.length"><h2 class="text-sm font-medium">擅长英雄</h2><div class="mt-2 flex flex-wrap gap-2"><span v-for="hero in profile.heroes" :key="hero" class="bx-tag bx-tag-quiet">{{ hero }}</span></div></div>
    <div v-if="profile.rank_tags?.length"><h2 class="text-sm font-medium">擅长段位</h2><div class="mt-2 flex flex-wrap gap-2"><span v-for="rank in profile.rank_tags" :key="rank" class="bx-tag bx-tag-quiet">{{ rank }}</span></div></div>
    <div v-if="profile.regular_hours?.length"><h2 class="text-sm font-medium">常驻时段 <span class="text-xs bx-faint">UTC+8</span></h2><ul class="mt-2 grid gap-2 text-sm bx-muted sm:grid-cols-2"><li v-for="(slot,index) in profile.regular_hours" :key="index">{{ weekdays[slot.weekday] }} {{ slot.start }}–{{ slot.end < slot.start ? '次日 ' : '' }}{{ slot.end }}</li></ul></div>
  </section>
</template>
