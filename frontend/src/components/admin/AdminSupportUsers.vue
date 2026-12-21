<script setup>
import { onMounted, ref } from 'vue'
import api from '@/utils/api'
const query = ref(''), items = ref([]), error = ref(''), page = ref(1), pages = ref(0)
async function load(next = 1) {
  error.value = ''
  try { const { data } = await api.get('/admin/users', { params: { query: query.value, page: next, page_size: 20 } }); items.value = data.items; page.value = data.page; pages.value = data.pages }
  catch (e) { error.value = e.message || '用户查询失败' }
}
onMounted(() => load())
</script>
<template><section class="surface-card p-5 sm:p-8"><h2 class="text-2xl font-semibold">用户基础查询</h2><form class="mt-5 flex gap-3" @submit.prevent="load(1)"><input v-model="query" class="input" placeholder="用户名或邮箱" aria-label="查询用户" /><button class="btn-primary">查询</button></form><p v-if="error" class="message-error mt-3">{{ error }}</p><div class="mt-5 space-y-3"><article v-for="user in items" :key="user.id" class="info-tile p-4"><p class="font-semibold">{{ user.username }} · #{{ user.id }}</p><p class="mt-1 text-sm text-ink-2">{{ user.email }} · {{ user.role }} · {{ user.is_active ? '启用' : '停用' }}</p></article></div><div class="mt-5 flex justify-between"><button class="btn-secondary" :disabled="page <= 1" @click="load(page - 1)">上一页</button><span>第 {{ page }} 页</span><button class="btn-secondary" :disabled="page >= pages" @click="load(page + 1)">下一页</button></div></section></template>
