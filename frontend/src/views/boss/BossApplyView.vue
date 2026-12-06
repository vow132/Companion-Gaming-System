<script setup>
/** 陪玩入驻：提交申请（游戏、段位、证明截图），管理员审核通过后升级为打手。 */
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { useRoute } from 'vue-router'

import BossShell from '@/components/boss/BossShell.vue'
import BxIcon from '@/components/boss/BxIcon.vue'
import { bossApi, errorText } from '@/api/boss'
import { useAuthStore } from '@/stores/auth'

const route = useRoute()
const authStore = useAuthStore()

const application = ref(null)
const loading = ref(true)
const submitting = ref(false)
const error = ref('')
const preview = ref('')
const form = reactive({ game_name: '', current_rank: '', target_rank: '', note: '', proof: null })

const status = computed(() => application.value?.status || 'NONE')
const fromHall = computed(() => !!route.query.from)
const canSubmit = computed(() => form.game_name && form.current_rank && form.target_rank && form.proof && !submitting.value)

const STEPS = [
  { title: '提交资料', text: '填写擅长的游戏和段位，上传战绩截图' },
  { title: '平台审核', text: '管理员核对资料，一般 24 小时内完成' },
  { title: '开始接单', text: '审核通过即升级为打手，进入大厅接单' },
]

function onFile(event) {
  const file = event.target.files?.[0]
  if (!file) return
  if (file.size > 10 * 1024 * 1024 || !/^image\/(png|jpeg|webp|gif)$/.test(file.type)) {
    error.value = '请选择 10MB 以内的 PNG、JPEG、WebP 或 GIF 图片'
    return
  }
  if (preview.value) URL.revokeObjectURL(preview.value)
  form.proof = file
  preview.value = URL.createObjectURL(file)
}

async function submit() {
  if (!canSubmit.value) return
  submitting.value = true
  error.value = ''
  try {
    const data = new FormData()
    data.append('game_name', form.game_name)
    data.append('current_rank', form.current_rank)
    data.append('target_rank', form.target_rank)
    if (form.note) data.append('note', form.note)
    data.append('proof_image', form.proof)
    application.value = await bossApi.submitBoosterApplication(data)
  } catch (e) {
    error.value = errorText(e, '提交失败，请稍后重试')
  } finally {
    submitting.value = false
  }
}

async function loadApplication() {
  loading.value = true
  error.value = ''
  try {
    application.value = await bossApi.boosterApplication()
  } catch (e) {
    error.value = errorText(e, '申请状态加载失败，请重试')
  } finally {
    loading.value = false
  }
}
onMounted(loadApplication)
onBeforeUnmount(() => { if (preview.value) URL.revokeObjectURL(preview.value) })
</script>

<template>
  <BossShell title="陪玩入驻">
    <div class="bx-container max-w-3xl pt-6 md:pt-14">
      <p class="bx-eyebrow">Join us</p>
      <h1 class="bx-display mt-2 text-5xl md:text-7xl">成为达人，<br />把技术变成收入。</h1>
      <p v-if="fromHall" class="mt-4 rounded-xl px-4 py-3 text-sm" style="background: var(--bx-accent-soft); color: var(--bx-accent)">
        订单大厅仅对打手开放，提交入驻申请并通过审核后即可接单。
      </p>

      <ol class="mt-10 grid gap-3 md:grid-cols-3">
        <li v-for="(step, index) in STEPS" :key="step.title" class="step">
          <span class="bx-display text-4xl bx-faint">0{{ index + 1 }}</span>
          <p class="mt-4 font-semibold">{{ step.title }}</p>
          <p class="mt-1 text-sm bx-muted">{{ step.text }}</p>
        </li>
      </ol>

      <div v-if="loading" class="bx-skeleton mt-8 h-64" />
      <p v-else-if="error && !application" class="mt-8 text-sm" role="alert">{{ error }} <button class="underline" type="button" @click="loadApplication">重试</button></p>

      <section v-else-if="authStore.isBooster" class="state mt-8">
        <BxIcon name="check" :size="28" />
        <p class="bx-display mt-3 text-3xl">你已经是打手了</p>
        <div class="mt-5 flex gap-3">
          <router-link :to="{ name: 'hall' }" class="bx-btn bx-btn-primary">去大厅接单</router-link>
          <router-link :to="{ name: 'booster-desk' }" class="bx-btn bx-btn-ghost">完善达人资料</router-link>
        </div>
      </section>

      <section v-else-if="status === 'PENDING'" class="state mt-8">
        <span class="bx-status bx-status-BUSY">审核中</span>
        <p class="bx-display mt-3 text-3xl">申请已提交，等待审核</p>
        <p class="mt-2 text-sm bx-muted">申请游戏：{{ application.game_name }} · {{ application.current_rank }} → {{ application.target_rank }}</p>
      </section>

      <form v-else class="form mt-8 space-y-5" @submit.prevent="submit">
        <div v-if="status === 'REJECTED'" class="rounded-xl px-4 py-3 text-sm" style="background: var(--bx-accent-soft); color: var(--bx-accent)">
          上次申请未通过{{ application?.review_note ? `：${application.review_note}` : '' }}，可修改后重新提交。
        </div>
        <label class="block">
          <span class="bx-field-label">擅长的游戏</span>
          <input v-model="form.game_name" class="bx-input" maxlength="100" placeholder="例如：三角洲行动" required />
        </label>
        <div class="grid grid-cols-2 gap-3">
          <label class="block">
            <span class="bx-field-label">当前段位</span>
            <input v-model="form.current_rank" class="bx-input" maxlength="50" required />
          </label>
          <label class="block">
            <span class="bx-field-label">最高段位</span>
            <input v-model="form.target_rank" class="bx-input" maxlength="50" required />
          </label>
        </div>
        <label class="block">
          <span class="bx-field-label">自我介绍（可选）</span>
          <textarea v-model="form.note" class="bx-input min-h-[96px] resize-none" maxlength="500" placeholder="擅长的地图、打法、可接单时间" />
        </label>
        <div>
          <span class="bx-field-label">战绩 / 段位截图</span>
          <label class="upload">
            <img v-if="preview" :src="preview" class="h-full w-full object-cover" alt="已选截图预览" />
            <span v-else class="flex flex-col items-center gap-2 text-sm bx-muted"><BxIcon name="plus" />点击上传图片（10MB 以内）</span>
            <input type="file" accept="image/png,image/jpeg,image/webp,image/gif" class="sr-only" @change="onFile" />
          </label>
        </div>
        <p v-if="error" class="text-sm" style="color: var(--bx-danger)" role="alert">{{ error }}</p>
        <button type="submit" class="bx-btn bx-btn-primary bx-btn-block" :disabled="!canSubmit">
          {{ submitting ? '提交中…' : '提交入驻申请' }}
        </button>
      </form>
    </div>
  </BossShell>
</template>

<style scoped>
.step, .state, .form {
  padding: 22px;
  border-radius: 22px;
  background: var(--bx-surface);
  border: 1px solid var(--bx-line);
}
.form { padding: 24px; }
.upload {
  display: flex;
  height: 180px;
  cursor: pointer;
  align-items: center;
  justify-content: center;
  overflow: hidden;
  border-radius: 16px;
  border: 1px dashed var(--bx-line-strong);
  background: var(--bx-surface-2);
}
</style>
