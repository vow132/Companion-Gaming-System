<script setup>
import { onMounted, ref } from 'vue'
import BossShell from '@/components/boss/BossShell.vue'
import EmptyState from '@/components/boss/EmptyState.vue'
import { errorText } from '@/api/boss'
import api from '@/utils/api'
const items = ref([])
const loading = ref(true)
const error = ref('')
async function load() {
  loading.value = true
  error.value = ''
  try { items.value = (await api.get('/users/me/favorite-boosters')).data.items || [] }
  catch (e) { error.value = errorText(e) }
  finally { loading.value = false }
}
onMounted(load)
</script>
<template>
  <BossShell title="我的关注">
    <section class="bx-container max-w-3xl pt-6 md:pt-12">
      <h1 class="bx-display text-4xl">我的关注</h1>
      <p v-if="loading" class="mt-4 text-sm bx-muted" role="status">正在加载…</p>
      <p v-else-if="error" class="mt-4 text-sm bx-muted" role="alert">{{ error }} <button type="button" class="underline" @click="load">重试</button></p>
      <ul v-else-if="items.length" class="mt-5 space-y-3"><li v-for="booster in items" :key="booster.id"><router-link :to="{ name:'boss-booster',params:{id:booster.id} }" class="bx-card-flat flex min-h-20 items-center gap-4 p-4"><img v-if="booster.avatar_url" :src="booster.avatar_url" class="h-14 w-14 rounded-xl object-cover" alt="" /><div class="min-w-0"><h2 class="font-semibold">{{ booster.username }}</h2><p class="mt-1 line-clamp-2 text-sm bx-muted">{{ booster.bio || '查看达人主页与可接服务' }}</p></div></router-link></li></ul>
      <EmptyState v-else title="还没有关注达人" hint="在达人主页点击关注，方便下次找到他"><router-link :to="{name:'boss-boosters'}" class="bx-btn bx-btn-primary">看看达人</router-link></EmptyState>
    </section>
  </BossShell>
</template>
