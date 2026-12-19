<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'

import BxIcon from '@/components/boss/BxIcon.vue'
import { LEVEL_LABEL, WORK_STATUS_LABEL, formatMoney } from '@/api/boss'

const props = defineProps({
  booster: { type: Object, required: true },
})

const MAX_VISIBLE_TAGS = 5

const profile = computed(() => ({ name: 'boss-booster', params: { id: props.booster.id } }))
const initial = computed(() => Array.from(props.booster.username?.trim() || '')[0] || '·')
const isAce = computed(() => props.booster.booster_level === 'ACE')
const allTags = computed(() => [
  ...(props.booster.heroes || []).map(label => ({ label, kind: 'hero' })),
  ...(props.booster.rank_tags || []).map(label => ({ label, kind: 'rank' })),
])
const visibleTags = computed(() => allTags.value.slice(0, MAX_VISIBLE_TAGS))
const overflowTags = computed(() => Math.max(0, allTags.value.length - MAX_VISIBLE_TAGS))
const imageFailed = ref(false)
const voiceElement = ref(null)
const voiceFailed = ref(false)
const voicePlaying = ref(false)
const voiceCurrent = ref(0)
const voiceDuration = ref(0)

const totalSeconds = computed(() => voiceDuration.value || Number(props.booster.voice_duration_seconds || 0))
const progressPercent = computed(() => {
  if (!totalSeconds.value) return 0
  return Math.min(100, Math.max(0, (voiceCurrent.value / totalSeconds.value) * 100))
})
function formatVoiceTime(seconds) {
  const sec = Math.max(0, Math.round(Number(seconds || 0)))
  const min = Math.floor(sec / 60)
  const rem = sec % 60
  return `${min}:${String(rem).padStart(2, '0')}`
}

watch(() => props.booster.avatar_url, () => { imageFailed.value = false })
watch(() => props.booster.voice_url, () => {
  voiceFailed.value = false
  voicePlaying.value = false
  voiceCurrent.value = 0
  voiceDuration.value = 0
})
function playVoice(event) {
  voicePlaying.value = true
  const audio = event.currentTarget
  for (const other of audio.ownerDocument.querySelectorAll('audio[data-booster-voice]')) {
    if (other !== audio && !other.paused) other.pause()
  }
}
function onVoicePause() { voicePlaying.value = false }
function onVoiceEnded() { voicePlaying.value = false; voiceCurrent.value = 0 }
function onVoiceMeta(event) {
  const d = event.currentTarget?.duration
  if (Number.isFinite(d) && d > 0) voiceDuration.value = d
}
function onVoiceTime(event) {
  const audio = event.currentTarget
  if (!audio) return
  voiceCurrent.value = Number(audio.currentTime || 0)
  if (Number.isFinite(audio.duration) && audio.duration > 0) voiceDuration.value = audio.duration
}
async function toggleVoice() {
  const audio = voiceElement.value
  if (!audio || voiceFailed.value) return
  if (audio.paused) {
    try { await audio.play() }
    catch { voicePlaying.value = false; voiceFailed.value = true }
  } else {
    audio.pause()
  }
}
function seekVoice(event) {
  const audio = voiceElement.value
  const duration = totalSeconds.value
  if (!audio || !duration || voiceFailed.value) return
  const rect = event.currentTarget.getBoundingClientRect()
  if (!rect.width) return
  const ratio = Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width))
  audio.currentTime = ratio * duration
  voiceCurrent.value = audio.currentTime
}
function nudgeVoice(deltaSeconds) {
  const audio = voiceElement.value
  const duration = totalSeconds.value
  if (!audio || !duration || voiceFailed.value) return
  audio.currentTime = Math.min(duration, Math.max(0, Number(audio.currentTime || 0) + deltaSeconds))
  voiceCurrent.value = audio.currentTime
}
function retryVoice() {
  voiceFailed.value = false
  voicePlaying.value = false
  voiceElement.value?.load()
}
onBeforeUnmount(() => { voiceElement.value?.pause() })
</script>

<template>
  <article class="booster-card" :class="{ 'booster-card--ace': isAce }">
    <router-link :to="profile" class="booster-card__profile" :aria-label="`查看 ${booster.username} 的达人主页`">
      <div class="booster-card__cover">
        <img
          v-if="booster.avatar_url && !imageFailed" :src="booster.avatar_url" alt=""
          class="booster-card__photo" loading="lazy" decoding="async" @error="imageFailed = true"
        />
        <div v-else class="booster-card__monogram" aria-hidden="true">
          <span>{{ initial }}</span>
        </div>
        <span class="booster-card__tier">
          <BxIcon v-if="isAce" name="crown" :size="14" />
          {{ LEVEL_LABEL[booster.booster_level] }}
        </span>
        <div class="booster-card__cover-meta">
          <span class="truncate bx-num" :title="`ID ${booster.id}`">ID {{ booster.id }}</span>
          <span class="booster-card__status" :class="`booster-card__status--${booster.work_status}`">
            {{ WORK_STATUS_LABEL[booster.work_status] }}
          </span>
        </div>
      </div>
      <div class="booster-card__identity">
        <div class="flex min-w-0 items-center gap-1">
          <h3 class="truncate text-lg font-semibold leading-tight" :title="booster.username">{{ booster.username }}</h3>
          <span v-if="booster.gender" class="text-xs bx-muted" :aria-label="booster.gender === 'FEMALE' ? '女' : '男'">
            {{ booster.gender === 'FEMALE' ? '♀' : '♂' }}
          </span>
          <BxIcon name="arrow" :size="16" class="ml-auto shrink-0 bx-muted" />
        </div>
        <div class="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs bx-muted bx-num">
          <span v-if="booster.rating_avg != null" class="inline-flex items-center gap-1">
            <BxIcon name="star" :size="13" /><span class="sr-only">评分</span>{{ booster.rating_avg }}
          </span>
          <span v-else>暂无评分</span>
          <span>完成 {{ booster.completed_orders }} 单</span>
        </div>
        <p v-if="booster.bio" class="mt-2 line-clamp-2 text-[13px] leading-5 bx-muted">{{ booster.bio }}</p>
        <div v-if="allTags.length" class="mt-2 flex flex-wrap gap-1 text-xs bx-muted">
          <span
            v-for="(item, index) in visibleTags"
            :key="index"
            class="max-w-full break-words rounded border bx-hairline px-1.5 py-0.5"
            :style="item.kind === 'rank' ? 'background: var(--bx-surface-2)' : undefined"
          >{{ item.label }}</span>
          <span v-if="overflowTags > 0" class="rounded border bx-hairline px-1.5 py-0.5 bx-faint bx-num">+{{ overflowTags }}</span>
        </div>
      </div>
    </router-link>

    <div v-if="booster.voice_url" class="booster-card__voice">
      <p class="mb-2 text-xs bx-muted">语音介绍 <span v-if="booster.voice_duration_seconds">· {{ Math.ceil(booster.voice_duration_seconds) }}秒</span></p>
      <div class="bx-voice-pill" :class="{ 'bx-voice-pill--playing': voicePlaying }">
        <button
          type="button"
          class="bx-voice-play"
          :disabled="voiceFailed"
          :aria-label="voicePlaying ? `暂停 ${booster.username} 的语音介绍` : `播放 ${booster.username} 的语音介绍`"
          @click="toggleVoice"
        >
          <svg v-if="voicePlaying" viewBox="0 0 16 16" class="h-3.5 w-3.5 fill-current" aria-hidden="true"><rect x="3.5" y="3" width="3" height="10" rx="1" /><rect x="9.5" y="3" width="3" height="10" rx="1" /></svg>
          <svg v-else viewBox="0 0 16 16" class="ml-0.5 h-3.5 w-3.5 fill-current" aria-hidden="true"><path d="M4 3.2a.7.7 0 0 1 1.06-.6l8.1 4.8a.7.7 0 0 1 0 1.2l-8.1 4.8A.7.7 0 0 1 4 12.8V3.2Z" /></svg>
        </button>
        <div
          class="bx-voice-track"
          role="slider"
          tabindex="0"
          aria-label="播放进度"
          aria-valuemin="0"
          :aria-valuemax="Math.ceil(totalSeconds)"
          :aria-valuenow="Math.round(voiceCurrent)"
          @click="seekVoice"
          @keydown.left.prevent="nudgeVoice(-5)"
          @keydown.right.prevent="nudgeVoice(5)"
        >
          <div class="bx-voice-fill" :style="{ width: `${progressPercent}%` }" />
        </div>
        <span class="bx-voice-time">{{ voicePlaying || voiceCurrent > 0 ? formatVoiceTime(voiceCurrent) : formatVoiceTime(totalSeconds) }}</span>
      </div>
      <audio
        :key="booster.voice_url"
        ref="voiceElement"
        :src="booster.voice_url"
        preload="none"
        data-booster-voice
        class="sr-only"
        :aria-label="`试听 ${booster.username} 的语音介绍`"
        @play="playVoice"
        @pause="onVoicePause"
        @ended="onVoiceEnded"
        @loadedmetadata="onVoiceMeta"
        @timeupdate="onVoiceTime"
        @error="voiceFailed = true; voicePlaying = false"
      />
      <p v-if="voiceFailed" role="status" class="mt-2 text-xs bx-muted">语音暂时无法播放 <button type="button" class="underline" @click="retryVoice">重试</button></p>
    </div>

    <div class="booster-card__services">
      <div v-if="booster.services?.length" class="flex flex-wrap items-center justify-between gap-x-2 text-xs bx-muted">
        <span>提供服务 · {{ booster.service_count }}</span>
        <router-link v-if="booster.service_count > booster.services.length" :to="profile" class="booster-card__more">
          查看全部 <BxIcon name="chevron" :size="12" />
        </router-link>
      </div>
      <p v-else class="text-xs bx-muted">暂无上架服务</p>
      <ul v-if="booster.services?.length" class="mt-1">
        <li v-for="service in booster.services" :key="`${service.kind}-${service.id}`">
          <router-link
            :to="service.kind === 'PRODUCT'
              ? { name: 'boss-product', params: { id: service.id }, query: { booster: booster.id } }
              : { ...profile, hash: `#service-${service.id}` }"
            class="booster-card__service"
          >
            <span class="booster-card__service-title" :title="service.title">{{ service.title }}</span>
            <span class="text-xs bx-muted bx-num">已售 {{ service.sold_count }}</span>
            <span class="booster-card__price bx-num">
              {{ service.price == null ? '待定价' : `¥${formatMoney(service.price)}` }}<small v-if="service.price != null && service.price_unit === 'HOUR'">/时</small>
            </span>
          </router-link>
        </li>
      </ul>
    </div>
  </article>
</template>

<style scoped>
.booster-card {
  position: relative;
  --card-border: var(--bx-line-strong);
  --card-surface: var(--bx-surface);
  --plate: #324850;
  --plate-edge: #1f3037;
  --plate-ink: #e2eded;
  min-width: 0;
  overflow: hidden;
  border: 1px solid var(--card-border);
  border-radius: 18px;
  background: var(--card-surface);
  box-shadow: var(--bx-shadow);
  transition: transform 0.35s var(--bx-ease), border-color 0.25s, box-shadow 0.35s var(--bx-ease);
}
.booster-card:hover {
  transform: translateY(-3px);
  box-shadow: var(--bx-shadow-pop);
}
.booster-card--ace {
  --card-border: var(--bx-ace-line);
  --card-surface: var(--bx-ace-surface);
  --plate: #6c5431;
  --plate-edge: #382e22;
  --plate-ink: #f9e4b4;
  box-shadow: 0 0 24px var(--bx-ace-aura);
}
.booster-card--ace::before {
  content: '';
  position: absolute;
  inset: 0 0 auto;
  z-index: 2;
  height: 2px;
  background: linear-gradient(90deg, transparent, #e8c97a, transparent);
  pointer-events: none;
}
.booster-card__profile { display: block; }
.booster-card__cover {
  position: relative;
  isolation: isolate;
  display: grid;
  place-items: center;
  aspect-ratio: 1 / 1.06;
  overflow: hidden;
  color: #fff;
  background: linear-gradient(135deg, var(--plate), var(--plate-edge));
}
.booster-card__photo { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; object-position: center 36%; transition: transform 0.6s var(--bx-ease); }
.booster-card:hover .booster-card__photo { transform: scale(1.03); }
.booster-card__cover::after {
  content: '';
  position: absolute;
  inset: 52% 0 0;
  background: linear-gradient(transparent, rgb(11 15 18 / .76));
  pointer-events: none;
}
.booster-card__monogram {
  width: 54%;
  aspect-ratio: 1;
  display: grid;
  place-items: center;
  border: 1px solid color-mix(in srgb, var(--plate-ink) 38%, transparent);
  outline: 1px solid color-mix(in srgb, var(--plate-ink) 17%, transparent);
  outline-offset: 5px;
  border-radius: 50%;
  color: var(--plate-ink);
  container-type: inline-size;
}
.booster-card__monogram span { font: 400 56cqw/1 var(--bx-font-display); }
.booster-card__tier, .booster-card__cover-meta { position: absolute; z-index: 1; font-size: 12px; }
.booster-card__tier {
  top: 12px;
  left: 12px;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 4px 8px;
  border-radius: 4px;
  color: #f4f7f6;
  background: rgb(24 39 46 / .9);
  font-weight: 600;
  line-height: 16px;
}
.booster-card--ace .booster-card__tier {
  color: #3a270f;
  background: linear-gradient(135deg, #f8e4b2, #dfba6d);
  box-shadow: 0 4px 12px -4px rgba(209, 165, 75, 0.55);
}
.booster-card__cover-meta {
  inset: auto 12px 12px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  line-height: 16px;
}
.booster-card__status { display: inline-flex; flex-shrink: 0; align-items: center; gap: 4px; }
.booster-card__status::before { content: ''; width: 6px; height: 6px; border-radius: 50%; background: #c9c8c4; }
.booster-card__status--AVAILABLE::before { background: #87e1b2; }
.booster-card__status--BUSY::before { background: #ffd17b; }
.booster-card__identity, .booster-card__services, .booster-card__voice { padding: 12px; }
.booster-card__voice { padding-top: 0; }
.booster-card__services { margin-inline: 12px; padding-inline: 0; border-top: 1px solid var(--card-border); }
.booster-card__more { display: inline-flex; align-items: center; gap: 2px; min-height: 24px; }
.booster-card__service {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: baseline;
  gap: 2px 4px;
  padding-block: 8px;
}
.booster-card__service-title {
  grid-column: 1 / -1;
  display: -webkit-box;
  overflow: hidden;
  overflow-wrap: anywhere;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  font-size: 14px;
  line-height: 1.4;
}
.booster-card__services li + li { border-top: 1px solid var(--bx-line); }
.booster-card__services li:last-child a { padding-bottom: 0; }
.booster-card__price { color: var(--bx-ink); font-size: 14px; font-weight: 600; text-align: end; overflow-wrap: anywhere; }
.booster-card__price small { margin-left: 2px; color: var(--bx-ink-2); font-size: 11px; font-weight: 400; }
.booster-card--ace .booster-card__price { color: var(--bx-ace-ink); }
.booster-card__profile:hover h3, .booster-card__more:hover, .booster-card__service:hover .booster-card__service-title { text-decoration: underline; text-underline-offset: 3px; }
.booster-card a:focus-visible { outline: 2px solid var(--bx-accent); outline-offset: 2px; border-radius: 3px; }
.booster-card .booster-card__profile:focus-visible { outline-offset: -3px; position: relative; z-index: 2; border-radius: 14px 14px 0 0; }
@media (min-width: 768px) {
  .booster-card__identity { padding: 16px; }
  .booster-card__voice { padding-inline: 16px; }
  .booster-card__services { margin-inline: 16px; padding-block: 12px 16px; }
  .booster-card__tier { inset: 16px auto auto 16px; }
  .booster-card__cover-meta { inset: auto 16px 16px; }
}
</style>
