<script setup>
/**
 * 登录 / 注册外壳（2026-11-29 换成老板端新设计）：流体主视觉 + 衬线大标题 + 玻璃表单卡。
 * 表单内部仍是 LoginView / RegisterView 原有的 .input / .btn-* 结构，这里用作用域样式
 * 统一成 .bx 的视觉，不改表单逻辑。
 */
import { computed } from 'vue'

import FluidHero from '@/components/boss/FluidHero.vue'
import { useSettingsStore } from '@/stores/settings'
import { useSiteStore } from '@/stores/site'

defineProps({
  eyebrow: { type: String, default: '专业电竞护航' },
  title: { type: String, default: '挑一位大神，今晚就上分。' },
  description: { type: String, default: '平台统一定价、资金托管、完成后才结算。注册即为老板账号，想接单可以申请入驻成为达人。' },
  spotlightLabel: { type: String, default: '' },
  spotlightTitle: { type: String, default: '' },
  spotlightMeta: { type: String, default: '' },
})

const settingsStore = useSettingsStore()
const siteStore = useSiteStore()
const isDark = computed(() => settingsStore.resolvedTheme === 'dark')
const siteName = computed(() => siteStore.settings.site_name || '游戏服务平台')
const benefits = ['资金托管，确认后结算', '平台统一定价', '可指定心仪达人']
</script>

<template>
  <div class="bx auth">
    <FluidHero :dark="isDark" />
    <div class="auth__inner bx-container">
      <section class="auth__story">
        <router-link :to="{ name: 'home' }" class="inline-flex items-center gap-2.5">
          <span class="auth__logo" aria-hidden="true" />
          <span class="bx-display text-2xl">{{ siteName }}</span>
        </router-link>
        <p class="bx-eyebrow mt-16 hidden md:block">{{ eyebrow }}</p>
        <h1 class="bx-display mt-4 hidden text-6xl md:block lg:text-7xl">{{ title }}</h1>
        <p class="mt-5 hidden max-w-md text-[15px] leading-relaxed bx-muted md:block">{{ description }}</p>
        <ul class="mt-8 hidden flex-wrap gap-2 md:flex" aria-label="平台服务特点">
          <li v-for="benefit in benefits" :key="benefit" class="bx-tag bx-tag-quiet !h-8 !px-3 !text-xs">{{ benefit }}</li>
        </ul>
      </section>
      <section class="auth__panel"><slot /></section>
    </div>
  </div>
</template>

<style scoped>
.auth { position: relative; min-height: 100vh; overflow: hidden; }
.auth__inner {
  position: relative;
  display: grid;
  min-height: 100vh;
  align-content: center;
  gap: 32px;
  padding-top: 32px;
  padding-bottom: 48px;
}
@media (min-width: 768px) {
  .auth__inner { grid-template-columns: 1.1fr minmax(380px, 440px); align-items: center; gap: 64px; }
}
.auth__logo {
  width: 28px;
  height: 28px;
  border-radius: 9px;
  background: conic-gradient(from 210deg, var(--bx-accent), #6a6ff0, #f2efe9, var(--bx-accent));
}
.auth__panel {
  padding: 28px;
  border-radius: 28px;
  background: var(--bx-glass);
  border: 1px solid var(--bx-line-strong);
  backdrop-filter: blur(24px) saturate(150%);
  -webkit-backdrop-filter: blur(24px) saturate(150%);
  box-shadow: var(--bx-shadow-pop);
}

/* —— 把旧表单控件统一成新设计 —— */
.auth__panel :deep(.eyebrow) { font-size: 11px; letter-spacing: 0.18em; text-transform: uppercase; color: var(--bx-ink-3); }
.auth__panel :deep(h2) { font-family: var(--bx-font-display); font-weight: 400; font-size: 40px; line-height: 1.05; color: var(--bx-ink); }
.auth__panel :deep(.text-ink-1) { color: var(--bx-ink); }
.auth__panel :deep(.text-ink-2) { color: var(--bx-ink-2); }
.auth__panel :deep(.label) { display: block; margin-bottom: 8px; font-size: 13px; font-weight: 600; color: var(--bx-ink-2); }
.auth__panel :deep(.input) {
  width: 100%;
  min-height: 48px;
  padding: 12px 16px;
  border-radius: 14px;
  border: 1px solid var(--bx-line-strong);
  background: var(--bx-surface-2);
  color: var(--bx-ink);
  font-size: 15px;
}
.auth__panel :deep(.input:focus) { outline: none; border-color: var(--bx-accent); box-shadow: 0 0 0 4px var(--bx-accent-soft); }
.auth__panel :deep(.btn-primary),
.auth__panel :deep(.btn-secondary),
.auth__panel :deep(.btn-ghost) {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  min-height: 48px;
  border-radius: 999px;
  font-weight: 600;
  box-shadow: none;
}
.auth__panel :deep(.btn-primary) { background: var(--bx-cta); color: var(--bx-cta-ink); border: 0; }
.auth__panel :deep(.btn-primary:disabled) { opacity: 0.45; }
.auth__panel :deep(.btn-secondary) { background: transparent; color: var(--bx-ink); border: 1px solid var(--bx-line-strong); }
.auth__panel :deep(.btn-ghost) { background: transparent; color: var(--bx-ink-2); border: 0; }
.auth__panel :deep(.cyber-divider) { height: 1px; background: var(--bx-line); }
.auth__panel :deep(.message-error) { border-radius: 14px; padding: 12px 14px; font-size: 13px; color: var(--bx-danger); background: rgba(210, 59, 59, 0.1); border: 0; }
.auth__panel :deep(.message-info) { border-radius: 14px; padding: 12px 14px; font-size: 13px; color: var(--bx-ink-2); background: var(--bx-surface-2); border: 0; }
</style>
