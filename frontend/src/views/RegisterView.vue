<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { authDestination } from '@/utils/authDestination'
import AuthShell from '@/components/auth/AuthShell.vue'
import { useCountdown } from '@/composables/useCountdown'
import { useAuthStore } from '@/stores/auth'
import { useGamesStore } from '@/stores/games'
import { useSiteStore } from '@/stores/site'
import { PAGE_BACKGROUNDS } from '@/data/gameImages'
import { getGamePlatformLabel, getGameServiceTypes, resolveGameVisual } from '@/utils/gameCatalog'

const router = useRouter()
const route = useRoute()
// 通过邀请链接（/register?invite=CODE）注册：带上邀请码，好友首单后邀请人获得返利
const inviteCode = ref(String(route.query.invite || '').trim().toUpperCase().slice(0, 16))
const authStore = useAuthStore()
const gamesStore = useGamesStore()
const siteStore = useSiteStore()

const copy = {
  eyebrow: '\u521b\u5efa\u8d26\u6237',
  title: '\u6ce8\u518c\u8d26\u53f7',
  description: '',
  randomBackground: '\u5f53\u524d\u70ed\u533a',
  defaultSpotlight: '\u521b\u5efa\u4f60\u7684\u8eab\u4efd',
  defaultMeta: '\u6ce8\u518c\u540e\u5c31\u80fd\u53d1\u5e03\u9700\u6c42\u3001\u7ba1\u7406\u8ba2\u5355\u548c\u8fdb\u5165\u804a\u5929\u3002',
  createAccount: '\u521b\u5efa\u8d26\u6237',
  signUp: '\u6ce8\u518c',
  email: '\u90ae\u7bb1',
  displayName: '\u6635\u79f0',
  password: '\u5bc6\u7801',
  confirmPassword: '\u786e\u8ba4\u5bc6\u7801',
  hide: '\u9690\u85cf',
  show: '\u663e\u793a',
  emailPlaceholder: '\u8bf7\u8f93\u5165\u5e38\u7528\u90ae\u7bb1',
  displayNamePlaceholder: '\u8bf7\u8f93\u5165\u4f60\u7684\u5e73\u53f0\u6635\u79f0',
  passwordPlaceholder: '至少 8 位，含大写字母和数字',
  confirmPlaceholder: '再输入一次密码',
  passwordLength: '密码至少 8 位，须包含大写字母和数字。',
  passwordMismatch: '\u4e24\u6b21\u8f93\u5165\u7684\u5bc6\u7801\u4e0d\u4e00\u81f4\u3002',
  completeAll: '\u8bf7\u5148\u5b8c\u6210\u6240\u6709\u5fc5\u586b\u9879\u3002',
  creating: '\u521b\u5efa\u4e2d...',
  createAccountButton: '\u521b\u5efa\u8d26\u53f7',
  alreadyHaveOne: '\u5df2\u6709\u8d26\u53f7',
  backHome: '\u8fd4\u56de\u9996\u9875',
  featuredEntry: '\u8fdb\u5165\u4e13\u533a\u540e\u7ee7\u7eed\u9009\u62e9\u6a21\u5f0f',
}

const email = ref('')
const username = ref('')
const password = ref('')
const confirmPassword = ref('')
const showPassword = ref(false)
const isTyping = ref(false)
const errorMessage = ref('')
const captchaId = ref('')
const captchaCode = ref('')
const captchaImage = ref('')
const captchaLoading = ref(false)
const backgroundUrl = ref(PAGE_BACKGROUNDS.register)

const isLoading = computed(() => authStore.loading)
// 后台「注册需要验证码」开关；默认开启，未拉到设置时按开启处理。
const captchaEnabled = computed(() => siteStore.settings.registration_captcha_enabled !== false)
// 邮箱验证码：后台开启且 SMTP 已测试成功时生效。图形验证码改为在
// 「获取验证码」时校验，提交注册只看邮箱验证码。
const emailCodeRequired = computed(() => siteStore.settings.register_email_code_required === true)
const emailCode = ref('')
const sendingCode = ref(false)
const codeSentTo = ref('')
const codeCountdown = useCountdown()
const remember = ref(false)
const rememberDays = computed(() => {
  const days = Number(siteStore.settings.login_session_days)
  return Number.isFinite(days) && days >= 1 ? Math.trunc(days) : 7
})
const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/
const canSendCode = computed(() => (
  EMAIL_PATTERN.test(email.value.trim())
  && (!captchaEnabled.value || captchaCode.value.trim() !== '')
  && !codeCountdown.active.value
  && !sendingCode.value
))
// 注册默认权限文案：同时考虑发单/接单两个新用户默认开关，
// 关闭发单时再按自助申请开关引导自助申请或联系管理员。
const defaultMeta = computed(() => {
  // 全站发单管控关闭时，注册默认禁发单也会失效（所有人都能发单），
  // 所以按「有效默认」展示文案；管控开启时仍按注册默认值展示。
  const globalOpen = siteStore.settings.publish_permission_required === false
  const canPublishByDefault = globalOpen
    || siteStore.settings.registration_default_can_publish !== false
  const canAcceptByDefault = siteStore.settings.registration_default_can_accept !== false
  if (canPublishByDefault && canAcceptByDefault) {
    return '注册后就能发布需求、管理订单和进入聊天。'
  }
  if (canPublishByDefault) {
    return '注册后即可发布需求；接单权限需联系管理员开通。'
  }
  const applyEnabled = siteStore.settings.publish_permission_apply_enabled !== false
  if (canAcceptByDefault) {
    return `注册后即可接单；发单权限可${applyEnabled ? '在个人中心自助申请' : '联系管理员开通'}。`
  }
  return `发单与接单默认都未开通；发单可${applyEnabled ? '在个人中心自助申请' : '联系管理员开通'}，接单请联系管理员。`
})

const spotlightTitle = ref(copy.defaultSpotlight)
// 初始 fallback 与可见段落同源；拉到站点设置后自动跟随
const spotlightMeta = ref(defaultMeta.value)

function isPasswordStrong(pw) {
  return pw.length >= 8 && /[A-Z]/.test(pw) && /\d/.test(pw)
}

const passwordError = computed(() => {
  if (password.value && !isPasswordStrong(password.value)) {
    return copy.passwordLength
  }

  if (confirmPassword.value && password.value !== confirmPassword.value) {
    return copy.passwordMismatch
  }

  return ''
})

const isFormValid = computed(() => {
  return (
    email.value.trim() !== '' &&
    username.value.trim() !== '' &&
    isPasswordStrong(password.value) &&
    password.value === confirmPassword.value &&
    (emailCodeRequired.value
      ? /^\d{6}$/.test(emailCode.value.trim())
      : (!captchaEnabled.value || captchaCode.value.trim() !== ''))
  )
})

async function refreshCaptcha() {
  if (!captchaEnabled.value) {
    captchaId.value = ''
    captchaImage.value = ''
    captchaCode.value = ''
    return
  }
  captchaLoading.value = true
  const result = await authStore.fetchCaptcha()
  if (result.success) {
    captchaId.value = result.captchaId
    captchaImage.value = result.image
  } else {
    captchaId.value = ''
    captchaImage.value = ''
  }
  captchaLoading.value = false
}

function isCaptchaError(result) {
  if (!captchaEnabled.value || emailCodeRequired.value) return false
  if (result.status === 400) return true
  return /验证码/.test(result.error || '')
}

async function sendEmailCode() {
  if (!canSendCode.value) {
    if (!EMAIL_PATTERN.test(email.value.trim())) errorMessage.value = '请先填写正确的邮箱'
    else if (captchaEnabled.value && !captchaCode.value.trim()) errorMessage.value = '请先输入图形验证码'
    return
  }
  sendingCode.value = true
  errorMessage.value = ''
  const result = await authStore.sendRegisterCode(
    email.value.trim(),
    captchaEnabled.value ? captchaId.value : '',
    captchaEnabled.value ? captchaCode.value.trim() : '',
  )
  sendingCode.value = false
  // 图形验证码一次性：无论成功与否都换一张（重发时需要新的）
  if (captchaEnabled.value) {
    captchaCode.value = ''
    refreshCaptcha()
  }
  if (result.success) {
    codeSentTo.value = result.maskedEmail
    codeCountdown.start(result.resendAfter)
    return
  }
  if (result.retryAfter) codeCountdown.start(result.retryAfter)
  errorMessage.value = result.error
}

async function handleRegister() {
  if (!isFormValid.value) {
    errorMessage.value = passwordError.value || copy.completeAll
    return
  }

  errorMessage.value = ''

  const result = await authStore.register(
    email.value,
    username.value,
    password.value,
    emailCodeRequired.value ? '' : captchaId.value,
    emailCodeRequired.value ? '' : captchaCode.value.trim(),
    { emailCode: emailCodeRequired.value ? emailCode.value : '', remember: remember.value, inviteCode: inviteCode.value },
  )
  if (result.success) {
    router.push(authDestination(router, route.query.redirect) || '/')
    return
  }

  errorMessage.value = result.error
  if (isCaptchaError(result)) {
    captchaCode.value = ''
    await refreshCaptcha()
  }
}

function togglePassword() {
  showPassword.value = !showPassword.value
}

onMounted(async () => {
  // 强制刷新：后台可能刚关掉/打开注册验证码，不能沿用启动时的缓存值。
  // 设置请求失败时保留默认「开启」，避免网络抖动直接把注册表单判成不可提交。
  // 与游戏目录并行发出，验证码/主打游戏都不互相等一次跨境往返。
  const siteReady = siteStore.fetchSettings(true).then(() => {
    if (captchaEnabled.value) {
      refreshCaptcha()
    }
  })
  await gamesStore.ensureCatalog()
  await siteReady

  // 默认展示三角洲行动（有本地素材的旗舰游戏）；缺图阶段保留 fallback 到 randomGame。
  const featuredGame = gamesStore.catalogGames.find((game) => game.name === '三角洲行动') || gamesStore.randomGame
  const visual = resolveGameVisual(featuredGame)
  const modes = getGameServiceTypes(featuredGame).slice(0, 2).join(' / ')

  backgroundUrl.value = PAGE_BACKGROUNDS.register
  spotlightTitle.value = featuredGame?.name || copy.defaultSpotlight
  spotlightMeta.value = featuredGame
    ? `${getGamePlatformLabel(featuredGame.platform)} / ${modes || copy.featuredEntry}`
    : defaultMeta.value
})
</script>

<template>
  <AuthShell>
    <div class="space-y-6">
      <div class="space-y-1.5">
        <p class="eyebrow">{{ copy.eyebrow }}</p>
        <h2 class="mt-2 text-2xl font-semibold text-ink-1">{{ copy.signUp }}</h2>
        <p class="text-sm text-ink-2">{{ defaultMeta }}</p>
      </div>

      <div v-if="errorMessage" class="message-error">
        {{ errorMessage }}
      </div>

      <div v-if="inviteCode" class="message-info" data-testid="register-invite">
        好友邀请你加入（邀请码 {{ inviteCode }}），注册后可能获得新人优惠券。
      </div>

      <form class="space-y-5" @submit.prevent="handleRegister">
        <div>
          <label for="register-email" class="label">{{ copy.email }}</label>
          <input
            id="register-email"
            v-model="email"
            type="email"
            class="input"
            :placeholder="copy.emailPlaceholder"
            autocomplete="email"
            required
            @focus="isTyping = true"
            @blur="isTyping = false"
          />
        </div>

        <div>
          <label for="register-username" class="label">{{ copy.displayName }}</label>
          <input
            id="register-username"
            v-model="username"
            type="text"
            class="input"
            :placeholder="copy.displayNamePlaceholder"
            autocomplete="username"
            required
          />
        </div>

        <div>
          <div class="mb-1.5 flex items-center justify-between">
            <label for="register-password" class="label !mb-0">{{ copy.password }}</label>
            <button type="button" class="text-xs uppercase tracking-[0.12em] text-ink-2 transition-colors hover:text-ink-1" @click="togglePassword">
              {{ showPassword ? copy.hide : copy.show }}
            </button>
          </div>
          <input
            id="register-password"
            v-model="password"
            :type="showPassword ? 'text' : 'password'"
            class="input"
            :class="{ 'input-error': password && !isPasswordStrong(password) }"
            :placeholder="copy.passwordPlaceholder"
            autocomplete="new-password"
            required
          />
        </div>

        <div>
          <label for="register-confirm-password" class="label">{{ copy.confirmPassword }}</label>
          <input
            id="register-confirm-password"
            v-model="confirmPassword"
            :type="showPassword ? 'text' : 'password'"
            class="input"
            :class="{ 'input-error': confirmPassword && password !== confirmPassword }"
            :placeholder="copy.confirmPlaceholder"
            autocomplete="new-password"
            required
          />
          <p v-if="passwordError" class="helper-text !text-danger">
            {{ passwordError }}
          </p>
        </div>

        <div v-if="captchaEnabled" class="min-w-0">
          <label for="register-captcha" class="label">{{ emailCodeRequired ? '图形验证码' : '验证码' }}</label>
          <div class="flex min-w-0 items-stretch gap-3">
            <input
              id="register-captcha"
              v-model="captchaCode"
              type="text"
              class="input min-w-0 flex-1"
              placeholder="输入图中字符"
              maxlength="6"
              autocomplete="off"
              :required="!emailCodeRequired"
            />
            <button
              type="button"
              title="点击刷新"
              :disabled="captchaLoading"
              class="flex h-11 w-28 shrink-0 items-center justify-center overflow-hidden rounded-field border border-line-1 bg-surface-2 text-xs text-ink-2 transition-opacity hover:opacity-80 disabled:opacity-60"
              @click="refreshCaptcha"
            >
              <img
                v-if="captchaImage"
                :src="captchaImage"
                alt="验证码"
                title="点击刷新"
                class="h-full w-full object-cover"
              />
              <span v-else>点击重试</span>
            </button>
          </div>
          <p v-if="emailCodeRequired" class="helper-text">输入图形验证码后获取邮箱验证码。</p>
        </div>

        <div v-if="emailCodeRequired" class="min-w-0" data-testid="register-email-code">
          <label for="register-email-code" class="label">邮箱验证码</label>
          <div class="flex min-w-0 items-stretch gap-3">
            <input
              id="register-email-code"
              v-model="emailCode"
              type="text"
              inputmode="numeric"
              pattern="[0-9]*"
              maxlength="6"
              class="input min-w-0 flex-1 tracking-[0.3em]"
              placeholder="6 位数字"
              autocomplete="one-time-code"
              required
            />
            <button
              type="button"
              class="btn-secondary shrink-0 whitespace-nowrap px-4"
              :disabled="!canSendCode"
              @click="sendEmailCode"
            >
              <template v-if="sendingCode">发送中...</template>
              <template v-else-if="codeCountdown.active.value">重新获取 ({{ codeCountdown.remaining.value }}s)</template>
              <template v-else>{{ codeSentTo ? '重新获取' : '获取验证码' }}</template>
            </button>
          </div>
          <p v-if="codeSentTo" class="helper-text">验证码已发送到 {{ codeSentTo }}，10 分钟内有效；没收到请检查垃圾邮件箱。</p>
        </div>

        <label class="flex cursor-pointer select-none items-center gap-2 text-sm text-ink-2">
          <input
            id="register-remember"
            v-model="remember"
            type="checkbox"
            class="h-4 w-4 rounded border-line-1"
          />
          <span>{{ rememberDays }} 天内免登录</span>
        </label>

        <button
          type="submit"
          :disabled="isLoading || !isFormValid"
          class="btn-primary w-full py-3"
        >
          <svg
            v-if="isLoading"
            class="h-5 w-5 animate-spin"
            fill="none"
            viewBox="0 0 24 24"
          >
            <circle class="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" stroke-width="4" />
            <path class="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z" />
          </svg>
          {{ isLoading ? copy.creating : copy.createAccountButton }}
        </button>
      </form>

      <div class="cyber-divider"></div>

      <div class="grid gap-3 sm:grid-cols-2">
        <router-link :to="{ name: 'login', query: { redirect: authDestination(router, route.query.redirect) } }" class="btn-secondary w-full py-3">
          {{ copy.alreadyHaveOne }}
        </router-link>
        <router-link to="/" class="btn-ghost w-full py-3">
          {{ copy.backHome }}
        </router-link>
      </div>
    </div>
  </AuthShell>
</template>
