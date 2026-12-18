<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'

const props = defineProps({
  src: { type: String, required: true },
  durationSeconds: { type: Number, default: 0 },
  preload: { type: String, default: 'metadata' },
  ariaLabel: { type: String, default: '语音介绍' },
  errorText: { type: String, default: '语音暂时无法播放，请刷新页面后重试。' },
  allowRetry: { type: Boolean, default: false },
})

const emit = defineEmits(['error'])

const audioRef = ref(null)
const failed = ref(false)
const playing = ref(false)
const current = ref(0)
const duration = ref(0)

const totalSeconds = computed(() => duration.value || Number(props.durationSeconds || 0))
const progressPercent = computed(() => {
  if (!totalSeconds.value) return 0
  return Math.min(100, Math.max(0, (current.value / totalSeconds.value) * 100))
})

function formatVoiceTime(seconds) {
  const sec = Math.max(0, Math.round(Number(seconds || 0)))
  const min = Math.floor(sec / 60)
  const rem = sec % 60
  return `${min}:${String(rem).padStart(2, '0')}`
}

function onPlay(event) {
  playing.value = true
  const audio = event?.currentTarget
  const doc = audio?.ownerDocument
  if (!doc?.querySelectorAll) return
  for (const other of doc.querySelectorAll('audio[data-booster-voice]')) {
    if (other !== audio && !other.paused) {
      other.pause()
    }
  }
}

function onPause() {
  playing.value = false
}

function onEnded() {
  playing.value = false
  current.value = 0
}

function onMeta(event) {
  const d = event?.currentTarget?.duration
  if (Number.isFinite(d) && d > 0) {
    duration.value = d
  }
}

function onTime(event) {
  const audio = event?.currentTarget
  if (!audio) return
  current.value = Number(audio.currentTime || 0)
  if (Number.isFinite(audio.duration) && audio.duration > 0) {
    duration.value = audio.duration
  }
}

function onError(event) {
  failed.value = true
  playing.value = false
  emit('error', event)
}

async function toggle() {
  const audio = audioRef.value
  if (!audio || failed.value) return
  if (audio.paused) {
    try {
      await audio.play()
    } catch (err) {
      playing.value = false
      failed.value = true
      emit('error', err)
    }
  } else {
    audio.pause()
  }
}

function seek(event) {
  const audio = audioRef.value
  const total = totalSeconds.value
  if (!audio || !total || failed.value) return
  const rect = event.currentTarget.getBoundingClientRect()
  if (!rect.width) return
  const ratio = Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width))
  audio.currentTime = ratio * total
  current.value = audio.currentTime
}

function nudge(deltaSeconds) {
  const audio = audioRef.value
  const total = totalSeconds.value
  if (!audio || !total || failed.value) return
  audio.currentTime = Math.min(total, Math.max(0, Number(audio.currentTime || 0) + deltaSeconds))
  current.value = audio.currentTime
}

function retry() {
  failed.value = false
  playing.value = false
  audioRef.value?.load()
}

watch(
  () => props.src,
  () => {
    failed.value = false
    playing.value = false
    current.value = 0
    duration.value = 0
  },
)

onBeforeUnmount(() => {
  audioRef.value?.pause()
})
</script>

<template>
  <div>
    <div class="bx-voice-pill" :class="{ 'bx-voice-pill--playing': playing }">
      <button
        type="button"
        class="bx-voice-play"
        :disabled="failed"
        :aria-label="playing ? `暂停${ariaLabel}` : `播放${ariaLabel}`"
        @click="toggle"
      >
        <svg v-if="playing" viewBox="0 0 16 16" class="h-3.5 w-3.5 fill-current" aria-hidden="true">
          <rect x="3.5" y="3" width="3" height="10" rx="1" />
          <rect x="9.5" y="3" width="3" height="10" rx="1" />
        </svg>
        <svg v-else viewBox="0 0 16 16" class="ml-0.5 h-3.5 w-3.5 fill-current" aria-hidden="true">
          <path d="M4 3.2a.7.7 0 0 1 1.06-.6l8.1 4.8a.7.7 0 0 1 0 1.2l-8.1 4.8A.7.7 0 0 1 4 12.8V3.2Z" />
        </svg>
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
      data-booster-voice
      :src="src"
      :key="src"
      :preload="preload"
      class="sr-only"
      :aria-label="ariaLabel"
      @play="onPlay"
      @pause="onPause"
      @ended="onEnded"
      @loadedmetadata="onMeta"
      @timeupdate="onTime"
      @error="onError"
    />
    <p v-if="failed && errorText" class="mt-2 text-xs bx-muted" role="status">
      {{ errorText }}
      <button v-if="allowRetry" type="button" class="underline" @click="retry">重试</button>
    </p>
  </div>
</template>
