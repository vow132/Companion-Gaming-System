<script setup>
/** 打手的达人资料：接单状态、性别、简介，以及勾选可接的平台商品。 */
import { computed, onMounted, reactive, ref, watch } from 'vue'

import ServiceCardManager from '@/components/booster/ServiceCardManager.vue'
import WorkAvailabilityPanel from '@/components/booster/WorkAvailabilityPanel.vue'
import VoiceProfileEditor from '@/components/booster/VoiceProfileEditor.vue'
import api from '@/utils/api'
import BossShell from '@/components/boss/BossShell.vue'
import BxIcon from '@/components/boss/BxIcon.vue'
import { LEVEL_LABEL, bossApi, errorText, formatMoney } from '@/api/boss'
import { useAuthStore } from '@/stores/auth'

const authStore = useAuthStore()

const profile = reactive({ gender: null, bio: '' })
const products = ref([])
const categories = ref([])
const categoryId = ref('')
const keyword = ref('')
const catalogPage = ref(1)
const catalogPages = ref(1)
const catalogLoading = ref(false)
const avatarBusy = ref(false)
let catalogSequence = 0
const selected = ref(new Set())
const catalogReady = ref(false)
const saving = ref(false)
const savingProducts = ref(false)
const message = ref('')
const error = ref('')

const level = computed(() => authStore.user?.booster_level || 'NORMAL')
const lockedFor = (product) => level.value !== 'ACE' && product.ace_only

function flash(text) {
  message.value = text
  setTimeout(() => { if (message.value === text) message.value = '' }, 2400)
}

async function saveProfile(patch = {}) {
  saving.value = true
  error.value = ''
  try {
    await bossApi.updateMyBoosterProfile(Object.keys(patch).length ? patch : { gender: profile.gender || null, bio: profile.bio })
    await authStore.fetchCurrentUser()
    flash('资料已保存')
  } catch (e) {
    error.value = errorText(e)
  } finally {
    saving.value = false
  }
}

function toggle(id) {
  const next = new Set(selected.value)
  next.has(id) ? next.delete(id) : next.add(id)
  selected.value = next
}

async function saveProducts() {
  savingProducts.value = true
  error.value = ''
  try {
    const data = await bossApi.setMyProducts([...selected.value])
    selected.value = new Set(data.product_ids)
    flash('可接服务已更新')
  } catch (e) {
    error.value = errorText(e)
  } finally {
    savingProducts.value = false
  }
}

async function loadCatalog(page = 1) {
  const sequence = ++catalogSequence
  catalogLoading.value = true
  try {
    const data = await bossApi.products({ page, page_size: 20, category_id: categoryId.value, q: keyword.value.trim() })
    if (sequence !== catalogSequence) return
    products.value = data.items
    catalogPage.value = page
    catalogPages.value = data.pages
  } catch (e) { if (sequence === catalogSequence) error.value = errorText(e, '可接服务加载失败') }
  finally { if (sequence === catalogSequence) catalogLoading.value = false }
}
watch(categoryId, () => loadCatalog())
async function uploadAvatar(event) {
  const input = event.target
  const image = input.files?.[0]
  if (!image || avatarBusy.value) return
  if (image.size > 10 * 1024 * 1024) { error.value = '头像请小于10MB'; input.value = ''; return }
  avatarBusy.value = true
  try { const data = new FormData(); data.append('image', image); await api.post('/users/me/avatar', data); await authStore.fetchCurrentUser(); flash('头像已更新') }
  catch (e) { error.value = errorText(e, '头像上传失败') }
  finally { avatarBusy.value = false; input.value = '' }
}

onMounted(async () => {
  const user = authStore.user
  if (user) {
    profile.gender = user.gender
    profile.bio = user.bio || ''
  }
  try {
    const [mine, categoryData] = await Promise.all([bossApi.myProducts(), bossApi.categories(), loadCatalog()])
    categories.value = categoryData
    selected.value = new Set(mine.product_ids)
    catalogReady.value = true
  } catch (e) {
    error.value = errorText(e, '可接服务加载失败')
  }
})
</script>

<template>
  <BossShell title="达人资料">
    <div class="bx-container max-w-3xl pt-6 md:pt-12">
      <div class="flex items-end justify-between gap-4">
        <div>
          <p class="bx-eyebrow">{{ LEVEL_LABEL[level] }}</p>
          <h1 class="bx-display mt-2 text-5xl">达人资料</h1>
        </div>
        <router-link :to="{ name: 'boss-booster', params: { id: authStore.user?.id || 0 } }" class="bx-btn bx-btn-ghost bx-btn-sm">预览主页</router-link>
      </div>

      <p v-if="message" class="mt-4 text-sm" style="color: var(--bx-ok)" role="status">{{ message }}</p>
      <p v-if="error" class="mt-4 text-sm" style="color: var(--bx-danger)" role="alert">{{ error }}</p>

      <WorkAvailabilityPanel class="mt-6" variant="bx" />

      <section class="panel mt-3 space-y-4">
        <h2 class="font-semibold">基本资料</h2>
        <div class="flex flex-wrap items-center gap-4">
          <img v-if="authStore.user?.avatar_url" :src="authStore.user.avatar_url" alt="头像" class="h-16 w-16 rounded-2xl border bx-hairline object-cover" />
          <div v-else class="flex h-16 w-16 items-center justify-center rounded-2xl border bx-hairline text-lg font-semibold bx-muted" style="background: var(--bx-surface-2)">{{ authStore.user?.username?.[0] || '达' }}</div>
          <div class="space-y-1.5">
            <label class="bx-btn bx-btn-ghost bx-btn-sm cursor-pointer min-h-[44px]" :class="{ 'pointer-events-none opacity-45': avatarBusy }">
              <span>{{ avatarBusy ? '上传中…' : (authStore.user?.avatar_url ? '更换头像' : '上传头像') }}</span>
              <input type="file" accept="image/png,image/jpeg,image/webp" class="sr-only" :disabled="avatarBusy" @change="uploadAvatar" />
            </label>
            <p class="text-xs bx-faint">PNG / JPEG / WebP，10MB 以内</p>
          </div>
        </div>
        <div class="flex gap-2">
          <button type="button" class="bx-chip" :class="{ 'bx-chip-active': profile.gender === 'MALE' }" @click="profile.gender = 'MALE'">男</button>
          <button type="button" class="bx-chip" :class="{ 'bx-chip-active': profile.gender === 'FEMALE' }" @click="profile.gender = 'FEMALE'">女</button>
        </div>
        <label class="block">
          <span class="bx-field-label">简介</span>
          <textarea v-model="profile.bio" class="bx-input min-h-[96px] resize-none" maxlength="500" placeholder="擅长的地图、打法、性格，老板在达人卡片上能看到" />
        </label>
        <button type="button" class="bx-btn bx-btn-primary" :disabled="saving" @click="saveProfile()">保存资料</button>
      </section>

      <VoiceProfileEditor :show-schedule="false" />

      <section class="panel mt-3">
        <div class="flex items-center justify-between">
          <div>
            <h2 class="font-semibold">可接的平台服务</h2>
            <p class="mt-1 text-xs bx-faint">勾选后，这些服务的订单会出现在你的大厅，老板也能指定你下单</p>
          </div>
          <span class="bx-num text-sm bx-muted">{{ selected.size }} 项</span>
        </div>
        <form class="mt-4 flex flex-wrap gap-3" role="search" @submit.prevent="loadCatalog()"><select v-model="categoryId" class="bx-input flex-1" aria-label="商品分类"><option value="">全部分类</option><option v-for="category in categories" :key="category.id" :value="category.id">{{ category.name }}</option></select><input v-model="keyword" class="bx-input flex-1" type="search" aria-label="搜索可接服务" placeholder="搜索服务" /><button type="submit" class="bx-btn bx-btn-ghost">搜索</button></form>
        <p v-if="catalogLoading" class="mt-3 text-sm bx-muted" role="status">正在加载…</p>
        <ul class="mt-4 space-y-2">
          <li v-for="product in products" :key="product.id">
            <button
              type="button"
              class="pick"
              :class="{ 'pick--on': selected.has(product.id) }"
              :disabled="lockedFor(product)"
              @click="toggle(product.id)"
            >
              <span class="check"><BxIcon v-if="selected.has(product.id)" name="check" :size="14" /></span>
              <span class="min-w-0 flex-1 text-left">
                <span class="block truncate font-medium">{{ product.title }}</span>
                <span class="mt-0.5 block text-xs bx-faint">
                  {{ product.min_price != null ? `¥${formatMoney(product.min_price)} 起` : '暂无可售规格' }}
                  <template v-if="lockedFor(product)"> · 仅王牌打手可接</template>
                </span>
              </span>
            </button>
          </li>
        </ul>
        <div v-if="catalogPages > 1" class="mt-3 flex items-center justify-between"><button type="button" class="bx-btn bx-btn-ghost" :disabled="catalogPage <= 1 || catalogLoading" @click="loadCatalog(catalogPage - 1)">上一页</button><span class="text-sm bx-muted">{{ catalogPage }} / {{ catalogPages }}</span><button type="button" class="bx-btn bx-btn-ghost" :disabled="catalogPage >= catalogPages || catalogLoading" @click="loadCatalog(catalogPage + 1)">下一页</button></div>
        <button type="button" class="bx-btn bx-btn-primary mt-5" :disabled="savingProducts || !catalogReady" @click="saveProducts">保存可接服务</button>
      </section>
      <ServiceCardManager />
    </div>
    <div
      v-if="message || error"
      class="fixed bottom-20 right-4 z-40 max-w-sm rounded-2xl border px-4 py-3 shadow-lg md:bottom-6"
      style="background: var(--bx-raised); border-color: var(--bx-line-strong)"
      :role="error ? 'alert' : 'status'"
    >
      <div class="flex items-start gap-3 text-sm">
        <p class="flex-1" :style="{ color: error ? 'var(--bx-danger)' : 'var(--bx-ok)' }">{{ error || message }}</p>
        <button type="button" class="shrink-0 text-xs bx-muted underline" @click="message = ''; error = ''">关闭</button>
      </div>
    </div>
  </BossShell>
</template>

<style scoped>
.panel {
  padding: 22px;
  border-radius: 22px;
  background: var(--bx-surface);
  border: 1px solid var(--bx-line);
}
.opt {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  padding: 14px;
  border-radius: 16px;
  text-align: left;
  border: 1px solid var(--bx-line-strong);
}
.opt--on { border-color: var(--bx-ink); }
.pick {
  display: flex;
  width: 100%;
  align-items: center;
  gap: 12px;
  padding: 12px 14px;
  border-radius: 14px;
  border: 1px solid var(--bx-line);
  transition: border-color 0.2s;
}
.pick:disabled { opacity: 0.45; }
.pick--on { border-color: var(--bx-accent); background: var(--bx-accent-soft); }
.check {
  display: inline-flex;
  height: 20px;
  width: 20px;
  flex-shrink: 0;
  align-items: center;
  justify-content: center;
  border-radius: 6px;
  border: 1px solid var(--bx-line-strong);
  color: #fff;
}
.pick--on .check { background: var(--bx-accent); border-color: transparent; }
</style>
