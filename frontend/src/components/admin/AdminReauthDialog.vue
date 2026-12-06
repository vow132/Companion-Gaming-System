<script setup>
import { nextTick, ref, watch } from 'vue'
import { adminReauthState as state, cancelAdminReauth, submitAdminReauth } from '@/utils/adminReauth'
const password = ref('')
const input = ref(null)
watch(() => state.open, async open => { password.value = ''; if (open) { await nextTick(); input.value?.focus() } })
async function submit() {
  const value = password.value
  password.value = ''
  await submitAdminReauth(value)
}
</script>
<template>
  <Teleport to="body">
    <div v-if="state.open" class="modal-scrim" @keydown.esc="cancelAdminReauth">
      <form class="modal-card modal-sheet space-y-4 p-6" role="dialog" aria-modal="true" aria-labelledby="reauth-title" @submit.prevent="submit">
        <h2 id="reauth-title" class="text-xl font-semibold">验证管理员身份</h2>
        <p class="text-sm text-ink-2">提权、调账、备份与密钥设置需要重新验证密码。验证有效期为10分钟。</p>
        <label class="block"><span class="label">当前管理员密码</span><input ref="input" v-model="password" class="input" type="password" autocomplete="current-password" :disabled="state.busy" required /></label>
        <p v-if="state.error" class="message-error" role="alert">{{ state.error }}</p>
        <div class="flex justify-end gap-3"><button type="button" class="btn-ghost" :disabled="state.busy" @click="cancelAdminReauth">取消</button><button type="submit" class="btn-primary" :disabled="state.busy || !password">{{ state.busy ? '验证中…' : '验证并继续' }}</button></div>
      </form>
    </div>
  </Teleport>
</template>
