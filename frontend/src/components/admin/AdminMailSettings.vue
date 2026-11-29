<script setup>
/**
 * 后台「邮件设置」：SMTP 发信 + 注册/登录邮箱验证码开关。
 *
 * 接口：GET/PUT /admin/mail/settings、POST /admin/mail/test
 *
 * 防锁死：验证码只在「开关打开且测试邮件发送成功」后生效；修改服务器、
 * 端口、加密方式、账号、授权码或发件邮箱会在切换已验证的设置前测试新连接。
 * 测试邮件只发给当前管理员自己的邮箱——开启登录验证码的人一定收得到。
 */
import { computed, onMounted, reactive, ref } from 'vue'

import api from '@/utils/api'
import { formatDateTime } from '@/utils/display'
import { useAuthStore } from '@/stores/auth'
import { useSiteStore } from '@/stores/site'

const authStore = useAuthStore()
const siteStore = useSiteStore()

const PRESETS = [
  { label: 'QQ 邮箱', host: 'smtp.qq.com', port: 465, security: 'ssl' },
  { label: '163 邮箱', host: 'smtp.163.com', port: 465, security: 'ssl' },
  { label: '腾讯企业邮', host: 'smtp.exmail.qq.com', port: 465, security: 'ssl' },
  { label: '阿里企业邮', host: 'smtp.qiye.aliyun.com', port: 465, security: 'ssl' },
]
const SECURITY_OPTIONS = [
  { value: 'ssl', label: 'SSL（465）', port: 465 },
  { value: 'starttls', label: 'STARTTLS（587）', port: 587 },
  { value: 'none', label: '不加密（25）', port: 25 },
]

const form = reactive({
  smtp_host: '',
  smtp_port: 465,
  smtp_security: 'ssl',
  smtp_username: '',
  smtp_from_email: '',
  smtp_from_name: '',
  register_email_code_enabled: true,
  login_email_code_enabled: true,
})
// 授权码只写不读：留空 = 保持原值
const passwordInput = ref('')
const settings = ref(null)
const loading = ref(true)
const saving = ref(false)
const testing = ref(false)
const notice = ref({ type: '', text: '' })

const verified = computed(() => !!settings.value?.smtp_verified_at)
const passwordPlaceholder = computed(() => (
  settings.value?.password_set ? '已配置（留空则保持不变）' : 'QQ/163 邮箱请填写「授权码」，不是登录密码'
))

function syncForm(data) {
  settings.value = data
  form.smtp_host = data.smtp_host || ''
  form.smtp_port = data.smtp_port || 465
  form.smtp_security = data.smtp_security || 'ssl'
  form.smtp_username = data.smtp_username || ''
  form.smtp_from_email = data.smtp_from_email || ''
  form.smtp_from_name = data.smtp_from_name || ''
  form.register_email_code_enabled = data.register_email_code_enabled !== false
  form.login_email_code_enabled = data.login_email_code_enabled !== false
  passwordInput.value = ''
}

function applyPreset(preset) {
  form.smtp_host = preset.host
  form.smtp_port = preset.port
  form.smtp_security = preset.security
}

function selectSecurity(option) {
  const defaults = SECURITY_OPTIONS.map((item) => item.port)
  form.smtp_security = option.value
  // 端口还是某个默认值时跟着切换；自定义端口保持不动
  if (!form.smtp_port || defaults.includes(Number(form.smtp_port))) form.smtp_port = option.port
}

function buildPayload() {
  const port = Number(form.smtp_port)
  return {
    smtp_host: form.smtp_host.trim() || null,
    smtp_port: Number.isFinite(port) && port > 0 ? Math.trunc(port) : null,
    smtp_security: form.smtp_security,
    smtp_username: form.smtp_username.trim() || null,
    smtp_password: passwordInput.value ? passwordInput.value : null,
    smtp_from_email: form.smtp_from_email.trim() || null,
    smtp_from_name: form.smtp_from_name.trim() || null,
    register_email_code_enabled: form.register_email_code_enabled,
    login_email_code_enabled: form.login_email_code_enabled,
  }
}

async function load() {
  loading.value = true
  try {
    const response = await api.get('/admin/mail/settings')
    syncForm(response.data)
  } catch (err) {
    notice.value = { type: 'error', text: err.message || '加载邮件设置失败' }
  } finally {
    loading.value = false
  }
}

async function save() {
  saving.value = true
  notice.value = { type: '', text: '' }
  try {
    const response = await api.put('/admin/mail/settings', buildPayload())
    syncForm(response.data)
    notice.value = {
      type: 'success',
      text: response.data.smtp_verified_at
        ? '已保存'
        : '已保存。请点击「发送测试邮件」，测试成功后验证码才会生效。',
    }
    siteStore.fetchSettings(true).catch(() => {})
  } catch (err) {
    notice.value = { type: 'error', text: err.message || '保存失败' }
  } finally {
    saving.value = false
  }
}

async function sendTest() {
  testing.value = true
  notice.value = { type: '', text: '' }
  try {
    const response = await api.post('/admin/mail/test')
    notice.value = { type: 'success', text: `${response.data.message}，邮箱验证码已生效。` }
    await load()
    siteStore.fetchSettings(true).catch(() => {})
  } catch (err) {
    notice.value = { type: 'error', text: err.message || '测试邮件发送失败' }
  } finally {
    testing.value = false
  }
}

onMounted(load)
</script>

<template>
  <section class="surface-card p-4 sm:p-6">
    <h2 class="text-2xl font-semibold text-ink-1">邮件设置</h2>
    <p class="mt-2 text-sm text-ink-2">配置发信邮箱（SMTP），用于注册和登录时发送邮箱验证码。</p>

    <div v-if="notice.text" class="mt-4" :class="notice.type === 'success' ? 'message-success' : 'message-error'">
      {{ notice.text }}
    </div>

    <div
      v-if="settings"
      class="mt-4 max-w-2xl rounded-tile border p-4 text-sm"
      :class="verified ? 'border-success/40 text-ink-1' : 'border-line-1 text-ink-2'"
      data-testid="mail-status"
    >
      <template v-if="verified">
        <p class="font-semibold">发信正常 · 测试于 {{ formatDateTime(settings.smtp_verified_at) }}</p>
        <p class="mt-1 text-xs leading-5 text-ink-3">
          注册验证码：{{ settings.register_email_code_required ? '已生效' : '已关闭' }}；
          登录验证码：{{ settings.login_email_code_required ? '已生效' : '已关闭' }}。
        </p>
      </template>
      <template v-else>
        <p class="font-semibold">尚未通过测试 · 邮箱验证码未生效</p>
        <p class="mt-1 text-xs leading-5 text-ink-3">
          保存配置后点击「发送测试邮件」，测试邮件会发到你的账号邮箱（{{ authStore.user?.email }}），
          发送成功后下面打开的验证码才会生效。更换已验证的服务器时，保存操作会先测试新设置。
        </p>
      </template>
    </div>

    <form v-if="!loading" class="mt-6 grid max-w-2xl gap-5" @submit.prevent="save">
      <div class="rounded-tile border border-line-1 p-4">
        <p class="text-sm font-semibold text-ink-1">验证码开关</p>
        <label class="mt-3 flex cursor-pointer items-start gap-2 text-sm text-ink-1">
          <input id="mail-register-code" v-model="form.register_email_code_enabled" type="checkbox" class="mt-0.5 h-4 w-4" />
          <span>注册需要邮箱验证码<span class="block text-xs text-ink-3">开启后注册不再单独校验图形验证码（图形码在获取邮箱验证码时校验）。</span></span>
        </label>
        <label class="mt-3 flex cursor-pointer items-start gap-2 text-sm text-ink-1">
          <input id="mail-login-code" v-model="form.login_email_code_enabled" type="checkbox" class="mt-0.5 h-4 w-4" />
          <span>登录需要邮箱验证码<span class="block text-xs text-ink-3">密码正确后再输入发到账号邮箱的验证码；用户可勾选「N 天内免登录」减少输入次数。</span></span>
        </label>
        <p
          v-if="form.login_email_code_enabled && settings?.unverified_user_count > 0"
          class="mt-3 rounded-field bg-surface-2 px-3 py-2 text-xs leading-5 text-ink-2"
          data-testid="mail-unverified-warning"
        >
          还有 {{ settings.unverified_user_count }} 个账号的邮箱没有验证过（开启邮箱验证码之前注册的）。
          开启登录验证码后，这些账号必须能收到邮件才能登录；用验证码登录成功一次即视为已验证。
        </p>
      </div>

      <div class="rounded-tile border border-line-1 p-4">
        <div class="flex flex-wrap items-center justify-between gap-3">
          <p class="text-sm font-semibold text-ink-1">SMTP 服务器</p>
          <div class="flex flex-wrap gap-2">
            <button
              v-for="preset in PRESETS"
              :key="preset.host"
              type="button"
              class="filter-pill !px-3 !py-1 text-xs"
              @click="applyPreset(preset)"
            >
              {{ preset.label }}
            </button>
          </div>
        </div>

        <div class="mt-4 space-y-4">
          <div class="grid gap-4 sm:grid-cols-[1fr_120px]">
            <div>
              <label class="label" for="smtp-host">服务器地址</label>
              <input id="smtp-host" v-model="form.smtp_host" type="text" maxlength="255" class="input min-h-[44px]" placeholder="例如：smtp.qq.com" />
            </div>
            <div>
              <label class="label" for="smtp-port">端口</label>
              <input id="smtp-port" v-model.number="form.smtp_port" type="number" min="1" max="65535" class="input min-h-[44px]" />
            </div>
          </div>

          <div>
            <p class="label">加密方式</p>
            <div class="grid gap-2 sm:grid-cols-3">
              <button
                v-for="option in SECURITY_OPTIONS"
                :key="option.value"
                type="button"
                :class="form.smtp_security === option.value ? 'filter-pill-active' : 'filter-pill'"
                :aria-pressed="form.smtp_security === option.value"
                @click="selectSecurity(option)"
              >
                {{ option.label }}
              </button>
            </div>
          </div>

          <div class="grid gap-4 sm:grid-cols-2">
            <div>
              <label class="label" for="smtp-username">登录账号</label>
              <input id="smtp-username" v-model="form.smtp_username" type="text" maxlength="255" autocomplete="off" class="input min-h-[44px]" placeholder="通常是完整邮箱地址" />
            </div>
            <div>
              <label class="label" for="smtp-password">授权码 / 密码</label>
              <input id="smtp-password" v-model="passwordInput" type="password" maxlength="255" autocomplete="new-password" class="input min-h-[44px]" :placeholder="passwordPlaceholder" />
            </div>
          </div>

          <div class="grid gap-4 sm:grid-cols-2">
            <div>
              <label class="label" for="smtp-from-email">发件邮箱</label>
              <input id="smtp-from-email" v-model="form.smtp_from_email" type="email" maxlength="255" class="input min-h-[44px]" placeholder="一般与登录账号相同" />
            </div>
            <div>
              <label class="label" for="smtp-from-name">发件人名称（可选）</label>
              <input id="smtp-from-name" v-model="form.smtp_from_name" type="text" maxlength="100" class="input min-h-[44px]" :placeholder="siteStore.settings.site_name || '例如：俱乐部名称'" />
            </div>
          </div>
        </div>
      </div>

      <div class="flex flex-wrap items-center gap-3">
        <button class="btn-primary min-h-[44px] !px-5" :disabled="saving || testing">
          {{ saving ? '保存中...' : '保存设置' }}
        </button>
        <button
          type="button"
          class="btn-secondary min-h-[44px] !px-5"
          :disabled="saving || testing || !settings?.smtp_host"
          @click="sendTest"
        >
          {{ testing ? '发送中...' : '发送测试邮件' }}
        </button>
        <p class="text-xs leading-5 text-ink-3">首次配置请先保存再测试。更换服务器或账号时请重新填写授权码。新连接测试成功后生效。</p>
      </div>
    </form>
    <p v-else class="mt-6 text-sm text-ink-3">加载中...</p>
  </section>
</template>
