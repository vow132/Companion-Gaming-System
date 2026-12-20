<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { authDestination } from '@/utils/authDestination'
import AuthShell from '@/components/auth/AuthShell.vue'
import { useCountdown } from '@/composables/useCountdown'
import { useAuthStore } from '@/stores/auth'
import { useGamesStore } from '@/stores/games'
import { useSiteStore } from '@/stores/site'
import { PAGE_BACKGROUNDS } from '@/data/gameImages'
import { loginNoticeForReason, normalizeLogoutReason } from '@/utils/authReason'
import { getGamePlatformLabel, getGameServiceTypes, resolveGameVisual } from '@/utils/gameCatalog'

const router = useRouter()
const route = useRoute()
const authStore = useAuthStore()
const gamesStore = useGamesStore()
const siteStore = useSiteStore()

const copy = {
  title: '\u8d26\u6237\u5165\u53e3',
  description: '',
  accountAccess: '\u8d26\u6237\u5165\u53e3',
  randomBackground: '\u5f53\u524d\u70ed\u533a',
  currentZone: '\u5f53\u524d\u6218\u573a',
  currentZoneMeta: '\u767b\u5f55\u540e\u7ee7\u7eed\u4f60\u7684\u9700\u6c42\u3001\u8ba2\u5355\u548c\u5bf9\u8bdd\u3002',
  signIn: '\u767b\u5f55',
  pleaseEnterBoth: '\u8bf7\u586b\u5199\u90ae\u7bb1\u548c\u5bc6\u7801\u3002',
  email: '\u90ae\u7bb1',
  password: '\u5bc6\u7801',
  hide: '\u9690\u85cf',
  show: '\u663e\u793a',
  emailPlaceholder: '\u8bf7\u8f93\u5165\u5e38\u7528\u90ae\u7bb1',
  passwordPlaceholder: '\u8bf7\u8f93\u5165\u5bc6\u7801',
  entering: '\u8fdb\u5165\u4e2d...',
  enterPlatform: '\u8fdb\u5165\u5e73\u53f0',
  createAccount: '\u521b\u5efa\u8d26\u53f7',
  backHome: '\u8fd4\u56de\u9996\u9875',
  featuredEntry: '\u70ed\u95e8\u5165\u53e3',
}

const email = ref('')
const password = ref('')
const showPassword = ref(false)
const isTyping = ref(false)
const errorMessage = ref('')
const backgroundUrl = ref(PAGE_BACKGROUNDS.login)
const spotlightTitle = ref(copy.currentZone)
const spotlightMeta = ref(copy.currentZoneMeta)

// 「N 天内免登录」：不勾选时关掉浏览器即退出（服务端会话最多 24 小时）
const remember = ref(false)
const rememberDays = computed(() => {
  const days = Number(siteStore.settings.login_session_days)
  return Number.isFinite(days) && days >= 1 ? Math.trunc(days) : 7
})

// 第二步：后台开启登录邮箱验证时，密码正确后输入发到账号邮箱的验证码
const challenge = ref(null) // { token, maskedEmail, remember }
const code = ref('')
const resendCountdown = useCountdown()
const resending = ref(false)
const infoMessage = ref('')

// 条件图形验证码：仅在服务端返回 login_captcha_required 时显示，绑定当前归一化邮箱
const loginCaptchaRequired = ref(false)
const loginCaptchaId = ref('')
const loginCaptchaImage = ref('')
const loginCaptchaCode = ref('')
const loginCaptchaLoading = ref(false)
const loginCaptchaError = ref('')
let captchaRequestSeq = 0

function clearLoginCaptcha({ hide = true } = {}) {
  captchaRequestSeq += 1
  loginCaptchaId.value = ''
  loginCaptchaImage.value = ''
  loginCaptchaCode.value = ''
  loginCaptchaError.value = ''
  loginCaptchaLoading.value = false
  if (hide) loginCaptchaRequired.value = false
}

async function refreshLoginCaptcha() {
  const targetEmail = email.value.trim().toLowerCase()
  if (!targetEmail) return
  const seq = ++captchaRequestSeq
  loginCaptchaLoading.value = true
  loginCaptchaError.value = ''
  loginCaptchaId.value = ''
  loginCaptchaImage.value = ''
  loginCaptchaCode.value = ''
  const result = await authStore.fetchCaptcha({ scene: 'login', email: targetEmail })
  if (seq !== captchaRequestSeq || email.value.trim().toLowerCase() !== targetEmail) return
  loginCaptchaLoading.value = false
  if (result.success) {
    loginCaptchaId.value = result.captchaId
    loginCaptchaImage.value = result.image
  } else {
    loginCaptchaError.value = result.error || '验证码加载失败，请点击重试'
  }
}

watch(
  () => email.value.trim().toLowerCase(),
  (nextEmail, prevEmail) => {
    if (nextEmail !== prevEmail) {
      clearLoginCaptcha({ hide: true })
    }
  },
)

const isLoading = computed(() => authStore.loading)
const isFormValid = computed(() =>
  email.value.trim() !== ''
  && password.value.trim() !== ''
  && (!loginCaptchaRequired.value || (loginCaptchaId.value !== '' && loginCaptchaCode.value.trim() !== ''))
)
const isCodeValid = computed(() => /^\d{6}$/.test(code.value.trim()))

// 被服务端踢下线时解释为什么突然回到登录页。原因可能是设备超限、改密码、
// 管理员重置、账号停用、刷新令牌自然过期或普通会话失效，统一由
// utils/authReason 映射文案；路由 query 与 store 任一携带已知原因都生效。
const sessionNotice = computed(() => {
  const queryReason = normalizeLogoutReason(route.query.reason)
  if (queryReason) return loginNoticeForReason(queryReason)
  return loginNoticeForReason(authStore.lastLogoutReason)
})

async function handleLogin() {
  if (!isFormValid.value) {
    errorMessage.value = copy.pleaseEnterBoth
    return
  }

  errorMessage.value = ''
  infoMessage.value = ''

  const result = await authStore.login(email.value, password.value, {
    remember: remember.value,
    captchaId: loginCaptchaRequired.value ? loginCaptchaId.value : '',
    captchaCode: loginCaptchaRequired.value ? loginCaptchaCode.value : '',
  })
  if (result.success && result.verificationRequired) {
    clearLoginCaptcha({ hide: true })
    challenge.value = {
      token: result.challengeToken,
      maskedEmail: result.maskedEmail,
      remember: result.remember,
    }
    code.value = ''
    resendCountdown.start(result.resendAfter)
    return
  }
  if (result.success) {
    clearLoginCaptcha({ hide: true })
    finishLogin()
    return
  }

  if (result.code === 'login_captcha_required' || result.captchaRequired) {
    loginCaptchaRequired.value = true
    errorMessage.value = result.error
    await refreshLoginCaptcha()
    return
  }

  errorMessage.value = result.error
  if (loginCaptchaRequired.value) {
    loginCaptchaCode.value = ''
    await refreshLoginCaptcha()
  }
}

function finishLogin() {
  // 重新登录成功后清掉失效提示，避免下次再进登录页时重复显示
  authStore.clearLogoutReason()
  // 没有指定回跳时：打手进大厅，管理员和老板进首页
  const redirect = authDestination(router, route.query.redirect) || (authStore.isBooster ? '/hall' : '/')
  router.push(redirect)
}

async function handleVerify() {
  if (!challenge.value || !isCodeValid.value) {
    errorMessage.value = '请输入 6 位邮箱验证码'
    return
  }
  errorMessage.value = ''
  const result = await authStore.verifyLogin(challenge.value.token, code.value, {
    remember: challenge.value.remember,
  })
  if (result.success) {
    finishLogin()
    return
  }
  if (result.code === 'login_challenge_expired') {
    backToPassword()
  } else {
    code.value = ''
  }
  errorMessage.value = result.error
}

async function handleResend() {
  if (!challenge.value || resendCountdown.active.value || resending.value) return
  resending.value = true
  errorMessage.value = ''
  infoMessage.value = ''
  const result = await authStore.resendLoginCode(challenge.value.token)
  resending.value = false
  if (result.success) {
    infoMessage.value = `验证码已重新发送到 ${result.maskedEmail}`
    resendCountdown.start(result.resendAfter)
    return
  }
  if (result.retryAfter) resendCountdown.start(result.retryAfter)
  if (result.code === 'login_challenge_expired') backToPassword()
  errorMessage.value = result.error
}

function backToPassword() {
  challenge.value = null
  code.value = ''
  infoMessage.value = ''
  resendCountdown.stop()
}

function togglePassword() {
  showPassword.value = !showPassword.value
}

onMounted(async () => {
  // 「N 天内免登录」的天数跟随后台设置
  siteStore.fetchSettings().catch(() => {})
  await gamesStore.ensureCatalog()

  // 默认展示三角洲行动（有本地素材的旗舰游戏）；缺图阶段保留 fallback 到 randomGame。
  const featuredGame = gamesStore.catalogGames.find((game) => game.name === '三角洲行动') || gamesStore.randomGame
  const visual = resolveGameVisual(featuredGame)
  const modes = getGameServiceTypes(featuredGame).slice(0, 2).join(' / ')

  backgroundUrl.value = PAGE_BACKGROUNDS.login
  spotlightTitle.value = featuredGame?.name || copy.currentZone
  spotlightMeta.value = featuredGame
    ? `${getGamePlatformLabel(featuredGame.platform)} / ${modes || copy.featuredEntry}`
    : copy.currentZoneMeta
})
</script>

<template>
  <AuthShell>
    <div class="space-y-6">
      <div class="space-y-1.5">
        <p class="eyebrow">{{ copy.accountAccess }}</p>
        <h2 class="mt-2 text-2xl font-semibold text-ink-1">{{ copy.signIn }}</h2>
        <p class="text-sm text-ink-2">登录后继续你的需求、订单和对话。</p>
      </div>

      <div v-if="sessionNotice" class="message-info">
        {{ sessionNotice }}
      </div>

      <div v-if="errorMessage" class="message-error">
        {{ errorMessage }}
      </div>

      <div v-if="infoMessage" class="message-info">
        {{ infoMessage }}
      </div>

      <form v-if="challenge" class="space-y-5" data-testid="login-code-step" @submit.prevent="handleVerify">
        <p class="text-sm text-ink-2">
          为保障账号安全，验证码已发送到 <span class="font-medium text-ink-1">{{ challenge.maskedEmail }}</span>，10 分钟内有效。
        </p>
        <div>
          <label for="login-code" class="label">邮箱验证码</label>
          <div class="flex min-w-0 items-stretch gap-3">
            <input
              id="login-code"
              v-model="code"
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
              :disabled="resendCountdown.active.value || resending"
              @click="handleResend"
            >
              {{ resendCountdown.active.value ? `重新发送 (${resendCountdown.remaining.value}s)` : '重新发送' }}
            </button>
          </div>
          <p class="helper-text">没收到？请检查垃圾邮件箱。</p>
        </div>

        <button type="submit" :disabled="isLoading || !isCodeValid" class="btn-primary w-full py-3">
          {{ isLoading ? copy.entering : '验证并登录' }}
        </button>
        <button type="button" class="btn-ghost w-full py-2 text-sm" @click="backToPassword">
          返回修改账号
        </button>
      </form>

      <form v-else class="space-y-5" @submit.prevent="handleLogin">
        <router-link :to="{ name: 'forgot-password' }" class="inline-flex min-h-11 items-center text-sm underline bx-muted">忘记密码？</router-link>
        <div>
          <label for="email" class="label">{{ copy.email }}</label>
          <input
            id="email"
            v-model="email"
            type="email"
            class="input"
            :class="{ 'input-error': errorMessage && !email }"
            :placeholder="copy.emailPlaceholder"
            autocomplete="email"
            required
            @focus="isTyping = true"
            @blur="isTyping = false"
          />
        </div>

        <div>
          <div class="mb-1.5 flex items-center justify-between">
            <label for="password" class="label !mb-0">{{ copy.password }}</label>
            <button type="button" class="text-xs uppercase tracking-[0.12em] text-ink-2 transition-colors hover:text-ink-1" @click="togglePassword">
              {{ showPassword ? copy.hide : copy.show }}
            </button>
          </div>
          <input
            id="password"
            v-model="password"
            :type="showPassword ? 'text' : 'password'"
            class="input"
            :class="{ 'input-error': errorMessage && !password }"
            :placeholder="copy.passwordPlaceholder"
            autocomplete="current-password"
            required
          />
        </div>

        <div v-if="loginCaptchaRequired" class="space-y-2" data-testid="login-captcha-step">
          <label for="login-captcha" class="label !mb-0">图形验证码</label>
          <div class="flex min-w-0 items-stretch gap-3">
            <input
              id="login-captcha"
              v-model="loginCaptchaCode"
              type="text"
              maxlength="10"
              class="input min-w-0 flex-1"
              placeholder="请输入图中字符"
              autocomplete="off"
              required
            />
            <button
              type="button"
              class="flex h-11 w-[124px] shrink-0 items-center justify-center overflow-hidden rounded-xl border border-line-1 bg-surface-2 transition-colors hover:border-line-2"
              :disabled="loginCaptchaLoading"
              title="点击刷新验证码"
              aria-label="刷新图形验证码"
              @click="refreshLoginCaptcha"
            >
              <img v-if="loginCaptchaImage" :src="loginCaptchaImage" alt="图形验证码" class="h-full w-full object-contain" />
              <span v-else class="text-xs text-ink-3">{{ loginCaptchaLoading ? '加载中…' : '点击重试' }}</span>
            </button>
          </div>
          <p v-if="loginCaptchaError" class="text-xs text-danger" role="alert">{{ loginCaptchaError }}</p>
          <p v-else class="helper-text">登录尝试较多，请输入图中验证码后继续；点击图片可更换。</p>
        </div>

        <label class="flex cursor-pointer select-none items-center gap-2 text-sm text-ink-2">
          <input
            id="login-remember"
            v-model="remember"
            type="checkbox"
            class="h-4 w-4 rounded border-line-1"
          />
          <span>{{ rememberDays }} 天内免登录</span>
          <span class="text-xs text-ink-3">（公共电脑请勿勾选）</span>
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
          {{ isLoading ? copy.entering : copy.enterPlatform }}
        </button>
      </form>

      <div class="cyber-divider"></div>

      <div class="grid gap-3 sm:grid-cols-2">
        <router-link :to="{ name: 'register', query: { redirect: authDestination(router, route.query.redirect) } }" class="btn-secondary w-full py-3">
          {{ copy.createAccount }}
        </router-link>
        <router-link to="/" class="btn-ghost w-full py-3">
          {{ copy.backHome }}
        </router-link>
      </div>
    </div>
  </AuthShell>
</template>
