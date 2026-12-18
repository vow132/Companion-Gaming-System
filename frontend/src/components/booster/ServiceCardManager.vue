<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useServicesStore } from '@/stores/services'
import { useGamesStore } from '@/stores/games'
import { getGameServiceTypes } from '@/utils/gameCatalog'
import { errorText, formatMoney } from '@/api/boss'
import { rawKeyFor } from '@/utils/signedImage'
import api from '@/utils/api'

const store = useServicesStore()
const gamesStore = useGamesStore()
const editingId = ref(null)
const error = ref('')
const message = ref('')
const coverBusy = ref(false)
const editor = ref(null)
const form = reactive({ game_id: '', title: '', description: '', service_type: '', price_per_hour: '', price_unit: 'ORDER', cover_url: '', tags: '' })
const serviceTypes = computed(() => getGameServiceTypes(gamesStore.getGameById(Number(form.game_id))))
function reset() {
  editingId.value = null
  Object.assign(form, { game_id: '', title: '', description: '', service_type: '', price_per_hour: '', price_unit: 'ORDER', cover_url: '', tags: '' })
  editor.value?.reset()
}
function edit(service) {
  if (coverBusy.value) return
  editingId.value = service.id
  Object.assign(form, { ...service, description: service.description || '', tags: (service.tags || []).join('，') })
}
async function load(page = 1) {
  const result = await store.fetchMyServices({ page, pageSize: 12 })
  if (!result.success) error.value = result.error
}
async function uploadCover(event) {
  const input = event.target
  const image = input.files?.[0]
  if (!image || coverBusy.value) return
  if (image.size > 10 * 1024 * 1024) { error.value = '封面请小于10MB'; input.value = ''; return }
  coverBusy.value = true
  error.value = ''
  try {
    const data = new FormData(); data.append('image', image)
    form.cover_url = (await api.post('/services/upload-cover', data)).data.url
  } catch (e) { error.value = errorText(e, '封面上传失败') }
  finally { coverBusy.value = false; input.value = '' }
}
async function save() {
  error.value = ''
  message.value = ''
  const payload = { game_id: Number(form.game_id), title: form.title.trim(), description: form.description.trim() || null, service_type: form.service_type, price_per_hour: Number(form.price_per_hour), price_unit: form.price_unit, cover_url: rawKeyFor(form.cover_url) || form.cover_url || null, tags: form.tags.split(/[，,]/).map(t => t.trim()).filter(Boolean) }
  const result = editingId.value ? await store.updateService(editingId.value, payload) : await store.createService(payload)
  if (!result.success) { error.value = result.error; return }
  message.value = '服务卡已保存'
  reset()
  await load()
}
async function toggle(service) {
  const result = await store.updateService(service.id, { is_available: !service.is_available })
  if (!result.success) error.value = result.error
}
onMounted(async () => { await Promise.all([gamesStore.fetchGames(), load()]) })
</script>

<template>
  <section id="services" class="mt-6 rounded-[22px] border bx-hairline p-5" style="background:var(--bx-surface)">
    <h2 class="text-xl font-semibold">我的个人服务卡</h2>
    <p class="mt-1 text-sm bx-muted">按单或按小时报价。老板下单后等待你确认，30分钟未接将自动退单。</p>
    <p v-if="error" role="alert" class="message-error mt-3">{{ error }} <button class="underline" type="button" @click="load()">重试</button></p>
    <p v-if="message" role="status" class="message-success mt-3">{{ message }}</p>
    <ul class="mt-4 space-y-3">
      <li v-for="service in store.myServices" :key="service.id" class="rounded-xl border bx-hairline p-4">
        <div class="flex items-center gap-3"><img v-if="service.cover_url" :src="service.cover_url" alt="" class="h-14 w-14 rounded-lg object-cover" /><div class="min-w-0 flex-1"><p class="truncate font-medium">{{ service.title }}</p><p class="text-sm bx-muted">¥{{ formatMoney(service.price_per_hour) }}/{{ service.price_unit === 'ORDER' ? '单' : '小时' }} · {{ service.is_available ? '已上架' : '已下架' }}</p></div></div>
        <div class="mt-3 flex gap-2"><button type="button" class="bx-btn bx-btn-ghost bx-btn-sm" :disabled="coverBusy" @click="edit(service)">编辑</button><button type="button" class="bx-btn bx-btn-ghost bx-btn-sm" :disabled="store.submitting" @click="toggle(service)">{{ service.is_available ? '下架' : '上架' }}</button></div>
      </li>
    </ul>
    <div v-if="store.myPagination.pages > 1" class="mt-3 flex items-center justify-between"><button type="button" class="bx-btn bx-btn-ghost" :disabled="store.myPagination.page <= 1" @click="load(store.myPagination.page - 1)">上一页</button><span class="text-sm">{{ store.myPagination.page }} / {{ store.myPagination.pages }}</span><button type="button" class="bx-btn bx-btn-ghost" :disabled="store.myPagination.page >= store.myPagination.pages" @click="load(store.myPagination.page + 1)">下一页</button></div>
    <form ref="editor" class="mt-6 space-y-4 border-t bx-hairline pt-5" @submit.prevent="save">
      <h3 class="font-semibold">{{ editingId ? '编辑服务卡' : '新增服务卡' }}</h3>
      <div class="block"><label for="service-card-game" class="bx-field-label">游戏</label><select id="service-card-game" v-model="form.game_id" class="bx-input" required @change="form.service_type = ''"><option value="">请选择游戏</option><option v-for="game in gamesStore.catalogGames" :key="game.id" :value="game.id">{{ game.name }}</option></select></div>
      <div class="block"><label for="service-card-type" class="bx-field-label">服务类型</label><select id="service-card-type" v-model="form.service_type" class="bx-input" required><option value="">请选择类型</option><option v-for="type in serviceTypes" :key="type" :value="type">{{ type }}</option></select></div>
      <label class="block"><span class="bx-field-label">标题</span><input v-model="form.title" class="bx-input" maxlength="150" required /></label>
      <label class="block"><span class="bx-field-label">服务说明</span><textarea v-model="form.description" class="bx-input min-h-24" maxlength="2000" /></label>
      <div class="grid grid-cols-2 gap-3"><div><label for="service-card-unit" class="bx-field-label">计价方式</label><select id="service-card-unit" v-model="form.price_unit" class="bx-input"><option value="ORDER">按单</option><option value="HOUR">按小时</option></select></div><label><span class="bx-field-label">单价（元）</span><input v-model="form.price_per_hour" type="number" step="0.01" min="0.01" max="100000" class="bx-input" required /></label></div>
      <div>
        <span class="bx-field-label">封面</span>
        <div class="flex flex-wrap items-center gap-3">
          <label class="bx-btn bx-btn-ghost cursor-pointer min-h-[44px]" :class="{ 'pointer-events-none opacity-45': coverBusy }">
            <span>{{ coverBusy ? '上传中…' : (form.cover_url ? '更换封面' : '选择封面图片') }}</span>
            <input type="file" accept="image/png,image/jpeg,image/webp" :disabled="coverBusy" class="sr-only" @change="uploadCover" />
          </label>
          <button v-if="form.cover_url" type="button" class="bx-btn bx-btn-ghost bx-btn-sm" :disabled="coverBusy" @click="form.cover_url = ''">
            移除封面
          </button>
        </div>
        <img v-if="form.cover_url" :src="form.cover_url" alt="封面预览" class="mt-3 h-24 rounded-lg object-cover" />
      </div>
      <label class="block"><span class="bx-field-label">服务标签（逗号分隔）</span><input v-model="form.tags" class="bx-input" maxlength="500" /></label>
      <div class="flex gap-3"><button type="submit" class="bx-btn bx-btn-primary" :disabled="store.submitting || coverBusy">{{ store.submitting ? '保存中…' : '保存服务卡' }}</button><button v-if="editingId" type="button" class="bx-btn bx-btn-ghost" :disabled="coverBusy" @click="reset">取消编辑</button></div>
    </form>
  </section>
</template>
