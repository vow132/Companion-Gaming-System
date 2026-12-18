<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
const props = defineProps({ profile: { type: Object, required: true } })
const audioError = ref(false)
const audioRef = ref(null)
const playing = ref(false)
const current = ref(0)
const duration = ref(0)
const weekdays = ['周一','周二','周三','周四','周五','周六','周日']
const visible = computed(() => props.profile.voice_url || props.profile.heroes?.length || props.profile.rank_tags?.length || props.profile.regular_hours?.length)
const totalSeconds = computed(() => duration.value || Number(props.profile.voice_duration_seconds || 0))
const progressPercent = computed(() => (totalSeconds.value ? Math.min(100, Math.max(0, (current.value / totalSeconds.value) * 100)) : 0))

function formatVoiceTime(seconds) {
  const sec = Math.max(0, Math.round(Number(seconds || 0)))
  const min = Math.floor(sec / 60)
  const rem = sec % 60
  return `${min}:${String(rem).padStart(2, '0')}`
}
async function toggle() {
  const audio = audioRef.value
  if (!audio || audioError.value) return
  if (audio.paused) {
    try { await audio.play() }
    catch { playing.value = false; audioError.value = true }
  } else {
    audio.pause()
  }
}
function seek(event) {
  const audio = audioRef.value
  const total = totalSeconds.value
  if (!audio || !total || audioError.value) return
  const rect = event.currentTarget.getBoundingClientRect()
  if (!rect.width) return
  audio.currentTime = Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width)) * total
  current.value = audio.currentTime
}
function nudge(deltaSeconds) {
  const audio = audioRef.value
  const total = totalSeconds.value
  if (!audio || !total || audioError.value) return
  audio.currentTime = Math.min(total, Math.max(0, Number(audio.currentTime || 0) + deltaSeconds))
  current.value = audio.currentTime
}
function onMeta(event) {
  const d = event.currentTarget?.duration
  if (Number.isFinite(d) && d > 0) duration.value = d
}
function onTime(event) {
  const audio = event.currentTarget
  if (!audio) return
  current.value = Number(audio.currentTime || 0)
  if (Number.isFinite(audio.duration) && audio.duration > 0) duration.value = audio.duration
}
watch(() => props.profile.voice_url, () => { audioError.value = false; playing.value = false; current.value = 0; duration.value = 0 })
onBeforeUnmount(() => { audioRef.value?.pause() })
</script>
<template>
  <section v-if="visible" class="mt-4 space-y-5 rounded-[22px] border bx-hairline p-5" style="background:var(--bx-surface)">
    <div v-if="profile.voice_url">
      <h2 class="text-sm font-medium">语音介绍 <span v-if="profile.voice_duration_seconds" class="ml-2 text-xs bx-faint">{{ Math.ceil(profile.voice_duration_seconds) }}秒</span></h2>
      <div class="bx-voice-pill mt-2.5 max-w-md" :class="{ 'bx-voice-pill--playing': playing }">
        <button
          type="button"
          class="bx-voice-play"
          :disabled="audioError"
          :aria-label="playing ? '暂停达人语音介绍' : '播放达人语音介绍'"
          @click="toggle"
        >
          <svg v-if="playing" viewBox="0 0 16 16" class="h-3.5 w-3.5 fill-current" aria-hidden="true"><rect x="3.5" y="3" width="3" height="10" rx="1" /><rect x="9.5" y="3" width="3" height="10" rx="1" /></svg>
          <svg v-else viewBox="0 0 16 16" class="ml-0.5 h-3.5 w-3.5 fill-current" aria-hidden="true"><path d="M4 3.2a.7.7 0 0 1 1.06-.6l8.1 4.8a.7.7 0 0 1 0 1.2l-8.1 4.8A.7.7 0 0 1 4 12.8V3.2Z" /></svg>
        </button>
        <div
          class="bx-voice-track"
          role="slider"
          tabindex="0"
          aria-label="播放进度"
          aria-valuemin="0"
          :aria-valuemax="Math.ceil(totalSeconds)"
          :aria-valuenow="Math.round(current)"
          @click="seek"
          @keydown.left.prevent="nudge(-5)"
          @keydown.right.prevent="nudge(5)"
        >
          <div class="bx-voice-fill" :style="{ width: `${progressPercent}%` }" />
        </div>
        <span class="bx-voice-time">{{ playing || current > 0 ? formatVoiceTime(current) : formatVoiceTime(totalSeconds) }}</span>
      </div>
      <audio
        ref="audioRef"
        :src="profile.voice_url"
        :key="profile.voice_url"
        preload="metadata"
        class="sr-only"
        aria-label="达人语音介绍"
        @play="playing = true"
        @pause="playing = false"
        @ended="playing = false; current = 0"
        @loadedmetadata="onMeta"
        @timeupdate="onTime"
        @error="audioError = true; playing = false"
      />
      <p v-if="audioError" class="mt-2 text-xs bx-muted" role="status">语音暂时无法播放，请刷新页面后重试。</p>
    </div>
    <div v-if="profile.heroes?.length"><h2 class="text-sm font-medium">擅长英雄</h2><div class="mt-2 flex flex-wrap gap-2"><span v-for="hero in profile.heroes" :key="hero" class="bx-tag bx-tag-quiet">{{ hero }}</span></div></div>
    <div v-if="profile.rank_tags?.length"><h2 class="text-sm font-medium">擅长段位</h2><div class="mt-2 flex flex-wrap gap-2"><span v-for="rank in profile.rank_tags" :key="rank" class="bx-tag bx-tag-quiet">{{ rank }}</span></div></div>
    <div v-if="profile.regular_hours?.length"><h2 class="text-sm font-medium">常驻时段 <span class="text-xs bx-faint">UTC+8</span></h2><ul class="mt-2 grid gap-2 text-sm bx-muted sm:grid-cols-2"><li v-for="(slot,index) in profile.regular_hours" :key="index">{{ weekdays[slot.weekday] }} {{ slot.start }}–{{ slot.end < slot.start ? '次日 ' : '' }}{{ slot.end }}</li></ul></div>
  </section>
</template>
