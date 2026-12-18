<script setup>
import { onMounted, reactive, ref, watch } from 'vue'
import TagInput from '@/components/common/TagInput.vue'
import VoicePillPlayer from '@/components/booster/VoicePillPlayer.vue'
import { useAuthStore } from '@/stores/auth'
import { errorText } from '@/api/boss'
import api from '@/utils/api'

const props = defineProps({ showSchedule: { type: Boolean, default: true } })
const auth = useAuthStore()
const form = reactive({ heroes: '', rank_tags: '', regular_hours: [] })
const saving = ref(false)
const audioBusy = ref(false)
const audioError = ref('')
const audioMessage = ref('')
const voiceSubmission = ref(null)
let voiceSequence = 0
const error = ref('')
const message = ref('')
const weekdays = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']
const TIME_PATTERN = /^(?:[01]\d|2[0-3]):[0-5]\d$/

function loadDraft() {
  const profile = auth.user || {}
  form.heroes = (profile.heroes || []).join('，')
  form.rank_tags = (profile.rank_tags || []).join('，')
  form.regular_hours = (profile.regular_hours || []).map(slot => ({ ...slot }))
}
watch(() => auth.user?.id, () => { loadDraft(); voiceSubmission.value = null; loadVoiceState() })
watch(() => auth.user?.voice_url, () => { audioError.value = '' })
onMounted(() => { loadDraft(); loadVoiceState() })

async function loadVoiceState() {
  audioError.value = ''
  const sequence = ++voiceSequence
  const session = auth.getSessionContext()
  try {
    const { data } = await api.get('/users/me/voice-review')
    if (!sameSession(session) || sequence !== voiceSequence) return
    voiceSubmission.value = data.submission
    if (auth.user) auth.user = { ...auth.user, voice_url: data.url, voice_duration_seconds: data.duration_seconds }
  } catch (e) { if (sameSession(session) && sequence === voiceSequence) audioError.value = errorText(e, '审核状态加载失败，请重试') }
}

function tags(raw) {
  return [...new Set(raw.split(/[，,]/).map(value => value.trim()).filter(Boolean))]
}
function addSlot() {
  if (form.regular_hours.length < 14) form.regular_hours.push({ weekday: 0, start: '20:00', end: '23:00' })
}
function hoursOverlap(slots) {
  const week = 7 * 1440
  const minutes = time => Number(time.slice(0, 2)) * 60 + Number(time.slice(3))
  const intervals = slots.flatMap(slot => {
    const start = minutes(slot.start)
    const end = minutes(slot.end)
    const begin = Number(slot.weekday) * 1440 + start
    const finish = Number(slot.weekday) * 1440 + end + (end < start ? 1440 : 0)
    return finish > week ? [[begin, week], [0, finish - week]] : [[begin, finish]]
  }).sort((a, b) => a[0] - b[0])
  return intervals.some((interval, index) => index > 0 && interval[0] < intervals[index - 1][1])
}
async function save() {
  if (saving.value) return
  error.value = ''
  message.value = ''
  const heroes = tags(form.heroes)
  const rank_tags = tags(form.rank_tags)
  if ([heroes, rank_tags].some(list => list.length > 20 || list.some(value => Array.from(value).length > 40))) {
    error.value = '英雄和段位各最多20项，每项不超过40字'
    return
  }
  if (props.showSchedule) {
    if (form.regular_hours.length > 14 || form.regular_hours.some(slot => !Number.isInteger(Number(slot.weekday)) || Number(slot.weekday) < 0 || Number(slot.weekday) > 6)) {
      error.value = '请填写有效星期，常驻时段最多14段'
      return
    }
    if (form.regular_hours.some(slot => !TIME_PATTERN.test(slot.start) || !TIME_PATTERN.test(slot.end) || slot.start === slot.end)) {
      error.value = '请填写有效起止时刻，开始和结束不能相同'
      return
    }
    if (hoursOverlap(form.regular_hours)) {
      error.value = '常驻时段不能重叠，包括跨午夜的部分'
      return
    }
  }
  saving.value = true
  try {
    const payload = props.showSchedule
      ? { heroes, rank_tags, regular_hours: form.regular_hours.map(slot => ({ weekday: Number(slot.weekday), start: slot.start, end: slot.end })) }
      : { heroes, rank_tags }
    await api.patch('/boosters/me/profile', payload)
    await auth.fetchCurrentUser()
    message.value = props.showSchedule ? '擅长项目和常驻时段已保存' : '擅长项目已保存'
  } catch (e) { error.value = errorText(e, '资料保存失败') }
  finally { saving.value = false }
}

async function audioDuration(file) {
  const url = URL.createObjectURL(file)
  const player = new Audio()
  let timer
  try {
    return await new Promise((resolve, reject) => {
      player.preload = 'metadata'
      player.onloadedmetadata = () => Number.isFinite(player.duration) && player.duration > 0 ? resolve(player.duration) : reject(new Error('无法读取音频时长'))
      player.onerror = () => reject(new Error('无法读取音频，请使用有效 MP3 或 WAV 文件'))
      timer = window.setTimeout(() => reject(new Error('音频读取超时，请重新选择文件')), 10000)
      player.src = url
    })
  } finally {
    window.clearTimeout(timer)
    player.onloadedmetadata = null
    player.onerror = null
    player.removeAttribute('src')
    player.load()
    URL.revokeObjectURL(url)
  }
}
async function uploadVoice(event) {
  const input = event.target
  const audio = input.files?.[0]
  if (!audio || audioBusy.value) return
  audioError.value = ''
  audioMessage.value = ''
  if (!/\.(mp3|wav)$/i.test(audio.name) || audio.size > 5 * 1024 * 1024) {
    audioError.value = '请选择5MB以内的 MP3 或 WAV 文件'
    input.value = ''
    return
  }
  audioBusy.value = true
  const session = auth.getSessionContext()
  try {
    if (await audioDuration(audio) > 60) throw new Error('语音介绍不能超过60秒')
    if (!sameSession(session)) return
    const data = new FormData()
    data.append('audio', audio)
    const { data: voice } = await api.post('/boosters/me/voice', data)
    if (!sameSession(session)) return
    // The upload response is authoritative. A separate /auth/me request may
    // fail or reuse a pre-upload response, leaving a deleted/replaced voice
    // visible. Updating only audio fields also preserves every editor draft.
    voiceSequence += 1
    voiceSubmission.value = voice.submission
    if (auth.user) auth.user = { ...auth.user, voice_url: voice.url, voice_duration_seconds: voice.duration_seconds }
    audioMessage.value = voice.url ? '新语音已提交审核，原已通过语音继续展示' : '语音已提交审核，通过后将在达人主页展示'
  } catch (e) { if (sameSession(session)) audioError.value = errorText(e, '语音上传失败') }
  finally { audioBusy.value = false; input.value = '' }
}
async function removeVoice() {
  if (audioBusy.value) return
  audioBusy.value = true
  audioError.value = ''
  audioMessage.value = ''
  const session = auth.getSessionContext()
  try {
    await api.delete('/boosters/me/voice')
    if (!sameSession(session)) return
    voiceSequence += 1
    voiceSubmission.value = null
    if (auth.user) auth.user = { ...auth.user, voice_url: null, voice_duration_seconds: null }
    audioMessage.value = '语音介绍已移除'
  }
  catch (e) { if (sameSession(session)) audioError.value = errorText(e, '移除语音失败') }
  finally { audioBusy.value = false }
}
function sameSession(session) {
  // Access-token rotation during a request is valid; the account and session
  // generation must still match before sending or applying an audio change.
  return auth.isCurrentSession({ ...session, token: auth.accessToken })
}
</script>

<template>
  <section class="mt-3 space-y-6 rounded-[22px] border bx-hairline p-5" style="background:var(--bx-surface)">
    <div class="space-y-3">
      <h2 class="font-semibold">语音介绍</h2>
      <p class="text-sm bx-muted">用一分钟介绍你的打法、沟通方式和擅长项目。</p>
      <div v-if="voiceSubmission" class="space-y-2 rounded-xl border bx-hairline p-3" data-voice-review-state>
        <p class="text-sm font-medium">第 {{ voiceSubmission.version }} 版 · {{ {PENDING:'待审核',APPROVED:'已通过',REJECTED:'未通过',SUPERSEDED:'已替换',DELETED:'已移除'}[voiceSubmission.status] }}</p>
        <p v-if="voiceSubmission.status === 'PENDING'" class="text-sm bx-muted">{{ auth.user?.voice_url ? '审核期间，主页继续展示原已通过语音。' : '审核通过前，其他用户无法试听这条语音。' }}</p>
        <p v-if="voiceSubmission.review_note" class="text-sm bx-muted">审核原因：{{ voiceSubmission.review_note }}</p>
        <VoicePillPlayer
          v-if="voiceSubmission.status === 'PENDING' && voiceSubmission.url"
          :src="voiceSubmission.url"
          :duration-seconds="Number(voiceSubmission.duration_seconds || 0)"
          preload="none"
          aria-label="待审语音试听"
          error-text=""
          class="max-w-md"
          @error="audioError = '待审语音暂时无法播放，请刷新播放地址'"
        />
      </div>
      <p v-if="auth.user?.voice_url" class="text-sm bx-muted">已通过语音 · 当前主页展示</p>
      <VoicePillPlayer
        v-if="auth.user?.voice_url"
        :src="auth.user.voice_url"
        :duration-seconds="Number(auth.user.voice_duration_seconds || 0)"
        preload="metadata"
        aria-label="我的语音介绍"
        error-text=""
        class="max-w-md"
        @error="audioError = '语音暂时无法播放，请刷新播放地址'"
      />
      <div class="space-y-2">
        <div class="flex flex-wrap items-center gap-3">
          <label class="bx-btn bx-btn-ghost cursor-pointer min-h-[44px]" :class="{ 'pointer-events-none opacity-45': audioBusy }">
            <span>{{ audioBusy ? '上传中…' : (auth.user?.voice_url || voiceSubmission?.status === 'PENDING' ? '更换语音文件' : '选择音频文件') }}</span>
            <input type="file" accept="audio/mpeg,audio/wav,audio/x-wav,.mp3,.wav" class="sr-only" :disabled="audioBusy" @change="uploadVoice" />
          </label>
          <button v-if="auth.user?.voice_url || voiceSubmission?.status === 'PENDING'" type="button" class="bx-btn bx-btn-ghost" :disabled="audioBusy" @click="removeVoice">移除语音</button>
          <button type="button" class="bx-btn bx-btn-ghost" :disabled="audioBusy" @click="loadVoiceState">刷新审核状态</button>
        </div>
        <p class="text-xs bx-faint">支持 MP3 / WAV，5MB 以内，最长 60 秒；上传后需运营审核通过才会公开展示。</p>
      </div>
      <p v-if="audioBusy" class="text-sm bx-muted" role="status">正在更新语音…</p>
      <p v-if="audioError" class="text-sm text-danger" role="alert">{{ audioError }} <button type="button" class="underline" :disabled="audioBusy" @click="loadVoiceState">刷新播放地址</button></p>
      <p v-if="audioMessage && !audioError" class="text-sm text-success" role="status">{{ audioMessage }}</p>
    </div>
    <form class="space-y-4 border-t bx-hairline pt-5" @submit.prevent="save">
      <h2 class="font-semibold">{{ showSchedule ? '擅长项目与常驻时段' : '擅长项目' }}</h2>
      <TagInput v-model="form.heroes" label="擅长英雄" placeholder="例如：李白，按回车或逗号添加" :disabled="saving" />
      <TagInput v-model="form.rank_tags" label="擅长段位" placeholder="例如：王者，按回车或逗号添加" :disabled="saving" />
      <div v-if="showSchedule" class="space-y-3">
        <div class="flex items-center justify-between gap-3"><h3 class="text-sm font-medium">常驻时段（UTC+8）</h3><button type="button" class="bx-btn bx-btn-ghost bx-btn-sm" :disabled="form.regular_hours.length >= 14" @click="addSlot">添加时段</button></div>
        <p class="text-xs bx-faint">结束时间早于开始时间表示跨午夜；最多14段。</p>
        <div v-for="(slot,index) in form.regular_hours" :key="index" class="grid grid-cols-2 items-end gap-2 rounded-xl border bx-hairline p-3 sm:grid-cols-[1fr_1fr_1fr_auto]">
          <div><label :for="`slot-day-${index}`" class="bx-field-label">星期</label><select :id="`slot-day-${index}`" v-model.number="slot.weekday" class="bx-input"><option v-for="(day,value) in weekdays" :key="value" :value="value">{{ day }}</option></select></div>
          <label><span class="bx-field-label">开始</span><input v-model="slot.start" type="time" class="bx-input" required /></label>
          <label><span class="bx-field-label">{{ slot.end < slot.start ? '次日结束' : '结束' }}</span><input v-model="slot.end" type="time" class="bx-input" required /></label>
          <button type="button" class="bx-btn bx-btn-ghost" :aria-label="`移除第${index+1}个时段`" @click="form.regular_hours.splice(index,1)">移除</button>
        </div>
      </div>
      <p v-if="error" class="text-sm text-danger" role="alert">{{ error }}</p><p v-if="message" class="text-sm text-success" role="status">{{ message }}</p>
      <button type="submit" class="bx-btn bx-btn-primary" :disabled="saving">{{ saving ? '保存中…' : (showSchedule ? '保存擅长项目与时段' : '保存擅长项目') }}</button>
    </form>
  </section>
</template>
