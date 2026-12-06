<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import AuthShell from '@/components/auth/AuthShell.vue'
import { useAuthStore } from '@/stores/auth'
import { useSiteStore } from '@/stores/site'
import { useCountdown } from '@/composables/useCountdown'
import { errorText } from '@/api/boss'
import api from '@/utils/api'

const router = useRouter()
const authStore = useAuthStore()
const siteStore = useSiteStore()
const form = reactive({ email: '', code: '', new_password: '', confirm: '', captcha_id: '', captcha_code: '' })
const captchaImage = ref('')
const busy = ref(false)
const sending = ref(false)
const message = ref('')
const error = ref('')
const countdown = useCountdown()
const captchaEnabled = computed(() => siteStore.settings.registration_captcha_enabled !== false)
const validEmail = computed(() => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(form.email.trim()))
const validPassword = computed(() => form.new_password.length >= 8 && /[A-Z]/.test(form.new_password) && /\d/.test(form.new_password) && form.new_password === form.confirm)

async function refreshCaptcha() {
  if (!captchaEnabled.value) return
  const result = await authStore.fetchCaptcha()
  form.captcha_id = result.success ? result.captchaId : ''
  captchaImage.value = result.success ? result.image : ''
  form.captcha_code = ''
  if (!result.success) error.value = result.error || '图形验证码加载失败，请重试'
}
async function sendCode() {
  if (sending.value || countdown.active.value || !validEmail.value) return
  sending.value = true
  error.value = ''
  try {
    const { data } = await api.post('/auth/password-reset/code', {
      email: form.email.trim(),
      captcha_id: captchaEnabled.value ? form.captcha_id : undefined,
      captcha_code: captchaEnabled.value ? form.captcha_code.trim() : undefined,
    }, { skipAuthRecovery: true })
    message.value = data.message || '若邮箱已注册，你将收到重置验证码。'
    countdown.start(60)
  } catch (e) { error.value = errorText(e); if (e.retryAfter) countdown.start(e.retryAfter) }
  finally { sending.value = false; await refreshCaptcha() }
}
async function resetPassword() {
  if (busy.value || !validPassword.value || !/^\d{6}$/.test(form.code)) return
  busy.value = true
  error.value = ''
  try {
    await api.post('/auth/password-reset', { email: form.email.trim(), code: form.code, new_password: form.new_password }, { skipAuthRecovery: true })
    form.new_password = ''
    form.confirm = ''
    router.replace({ name: 'login', query: { reason: 'password-reset' } })
  } catch (e) { error.value = errorText(e, '重置失败，请核对验证码') }
  finally { busy.value = false }
}
onMounted(async () => { await siteStore.fetchSettings(); await refreshCaptcha() })
</script>

<template>
  <AuthShell>
    <h1 class="text-2xl font-semibold">找回密码</h1>
    <p class="mt-2 text-sm bx-muted">通过账号邮箱验证身份。重置成功后所有设备需重新登录。</p>
    <form class="mt-6 space-y-4" @submit.prevent="resetPassword">
      <label class="block"><span class="bx-field-label">账号邮箱</span><input v-model="form.email" type="email" autocomplete="email" class="bx-input" required maxlength="254" /></label>
      <div v-if="captchaEnabled" class="flex items-end gap-3">
        <label class="min-w-0 flex-1"><span class="bx-field-label">图形验证码</span><input v-model="form.captcha_code" class="bx-input" autocomplete="off" maxlength="10" /></label>
        <button type="button" class="min-h-11" aria-label="刷新图形验证码" @click="refreshCaptcha"><img v-if="captchaImage" :src="captchaImage" alt="图形验证码" class="h-11" /><span v-else>重试验证码</span></button>
      </div>
      <div class="flex items-end gap-3">
        <label class="min-w-0 flex-1"><span class="bx-field-label">邮箱验证码</span><input v-model="form.code" class="bx-input" autocomplete="one-time-code" inputmode="numeric" pattern="[0-9]{6}" maxlength="6" required /></label>
        <button type="button" class="bx-btn bx-btn-ghost" :disabled="sending || countdown.active.value || !validEmail || (captchaEnabled && !form.captcha_code)" @click="sendCode">{{ countdown.active.value ? `${countdown.remaining.value}秒后重发` : sending ? '发送中…' : '获取验证码' }}</button>
      </div>
      <label class="block"><span class="bx-field-label">新密码</span><input v-model="form.new_password" type="password" autocomplete="new-password" class="bx-input" minlength="8" maxlength="128" required /><span class="mt-1 block text-xs bx-faint">至少8位，包含大写字母和数字</span></label>
      <label class="block"><span class="bx-field-label">确认新密码</span><input v-model="form.confirm" type="password" autocomplete="new-password" class="bx-input" maxlength="128" required /></label>
      <p v-if="message" role="status" class="text-sm bx-muted">{{ message }}</p>
      <p v-if="error" role="alert" class="text-sm text-danger">{{ error }}</p>
      <button type="submit" class="bx-btn bx-btn-primary bx-btn-block" :disabled="busy || !validEmail || !validPassword || !/^[0-9]{6}$/.test(form.code)">{{ busy ? '正在重置…' : '重置密码' }}</button>
      <router-link :to="{ name: 'login' }" class="flex min-h-11 items-center justify-center text-sm underline bx-muted">返回登录</router-link>
    </form>
  </AuthShell>
</template>
