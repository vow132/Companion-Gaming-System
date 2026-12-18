<script setup>
/**
 * 管理端 · 商品管理（老板端，2026-11-29）：分类维护 + 平台商品与规格的增删改。
 * 第一阶段沿用管理端现有样式（surface-card / input / btn-*），第二阶段统一换新设计。
 */
import { computed, onMounted, reactive, ref } from 'vue'

import { rawKeyFor } from '@/utils/signedImage'
import { adminCatalogApi, errorText, formatMoney } from '@/api/boss'
import { useGamesStore } from '@/stores/games'
import { confirmDialog, promptDialog } from '@/utils/dialog'

const gamesStore = useGamesStore()

const categories = ref([])
const products = ref([])
const total = ref(0)
const loading = ref(false)
const notice = reactive({ type: '', text: '' })
const filterCategory = ref('')
const keyword = ref('')

const newCategory = ref('')
const uploading = ref(false)
const editing = ref(null) // null=关闭；{}=新建；{id,...}=编辑
const saving = ref(false)

const games = computed(() => gamesStore.games || [])

function flash(type, text) {
  notice.type = type
  notice.text = text
  setTimeout(() => { if (notice.text === text) notice.text = '' }, 3000)
}

async function loadCategories() {
  categories.value = await adminCatalogApi.categories()
}

async function loadProducts() {
  loading.value = true
  try {
    const data = await adminCatalogApi.products({ category_id: filterCategory.value || undefined, q: keyword.value || undefined, page_size: 100 })
    products.value = data.items
    total.value = data.total
  } catch (e) {
    flash('error', errorText(e))
  } finally {
    loading.value = false
  }
}

async function addCategory() {
  const name = newCategory.value.trim()
  if (!name) return
  try {
    await adminCatalogApi.createCategory({ name, sort_order: categories.value.length })
    newCategory.value = ''
    await loadCategories()
    flash('success', `已添加分类「${name}」`)
  } catch (e) {
    flash('error', errorText(e))
  }
}

async function toggleCategory(category) {
  await adminCatalogApi.updateCategory(category.id, { is_active: !category.is_active })
  await loadCategories()
}

async function renameCategory(category) {
  const name = await promptDialog({
    title: '重命名分类',
    message: '请输入新的分类名称：',
    defaultValue: category.name,
    placeholder: '分类名称',
    confirmText: '保存',
    required: true,
    maxLength: 50,
  })
  if (!name || name === category.name) return
  await adminCatalogApi.updateCategory(category.id, { name })
  await loadCategories()
}

async function removeCategory(category) {
  if (!await confirmDialog({
    title: '删除分类',
    message: `删除分类「${category.name}」？分类下的商品会变为未分类，不会被删除。`,
    confirmText: '确认删除',
    tone: 'danger',
  })) return
  await adminCatalogApi.deleteCategory(category.id)
  await Promise.all([loadCategories(), loadProducts()])
}

function blankSku() {
  return { id: null, name: '', price: '', required_level: null, is_active: true }
}

function startCreate() {
  editing.value = {
    id: null,
    title: '',
    subtitle: '',
    category_id: categories.value[0]?.id || null,
    game_id: null,
    cover_text: '',
    detail: '',
    tags_text: '',
    sold_count: 0,
    daily_limit: null,
    is_featured: false,
    is_active: true,
    sort_order: 0,
    skus: [blankSku()],
  }
}

async function startEdit(item) {
  const product = await adminCatalogApi.product(item.id)
  editing.value = {
    ...product,
    cover_text: (product.cover_images || []).join('\n'),
    tags_text: (product.tags || []).join('，'),
    skus: product.skus.map((sku) => ({ ...sku, price: String(sku.price) })),
  }
}

function payloadFromForm(form) {
  return {
    title: form.title.trim(),
    subtitle: form.subtitle?.trim() || null,
    category_id: form.category_id || null,
    game_id: form.game_id || null,
    cover_images: coverList(form).map((url) => {
      const key = rawKeyFor(url)
      return key?.startsWith('/uploads/products/') ? key : url
    }),
    detail: form.detail || null,
    tags: form.tags_text.split(/[,，\s]+/).map((s) => s.trim()).filter(Boolean),
    sold_count: Number(form.sold_count) || 0,
    daily_limit: form.daily_limit ? Number(form.daily_limit) : null,
    is_featured: !!form.is_featured,
    is_active: !!form.is_active,
    sort_order: Number(form.sort_order) || 0,
    skus: form.skus
      .filter((sku) => sku.name.trim() && Number(sku.price) > 0)
      .map((sku, index) => ({
        id: sku.id || undefined,
        name: sku.name.trim(),
        price: Number(sku.price).toFixed(2),
        required_level: sku.required_level || null,
        is_active: sku.is_active !== false,
        sort_order: index,
      })),
  }
}

function coverList(form) {
  return form.cover_text.split(/\s+/).map((item) => item.trim()).filter(Boolean)
}

async function uploadCovers(event) {
  const files = [...(event.target.files || [])]
  event.target.value = ''
  if (!files.length || !editing.value) return
  uploading.value = true
  try {
    for (const file of files) {
      const url = await adminCatalogApi.uploadProductImage(file)
      editing.value.cover_text = [...coverList(editing.value), url].join('\n')
    }
  } catch (e) {
    flash('error', errorText(e, '图片上传失败'))
  } finally {
    uploading.value = false
  }
}

function removeCover(index) {
  const list = coverList(editing.value)
  list.splice(index, 1)
  editing.value.cover_text = list.join('\n')
}

function moveCoverFirst(index) {
  const list = coverList(editing.value)
  const [item] = list.splice(index, 1)
  editing.value.cover_text = [item, ...list].join('\n')
}

async function save() {
  const form = editing.value
  const payload = payloadFromForm(form)
  if (!payload.title) return flash('error', '请填写商品标题')
  if (!payload.skus.length) return flash('error', '至少需要一个有效规格（名称 + 价格）')
  saving.value = true
  try {
    if (form.id) await adminCatalogApi.updateProduct(form.id, payload)
    else await adminCatalogApi.createProduct(payload)
    editing.value = null
    flash('success', '商品已保存')
    await Promise.all([loadProducts(), loadCategories()])
  } catch (e) {
    flash('error', errorText(e))
  } finally {
    saving.value = false
  }
}

async function toggleActive(item) {
  await adminCatalogApi.updateProduct(item.id, { is_active: !item.is_active })
  await loadProducts()
}

onMounted(async () => {
  if (!games.value.length && gamesStore.fetchGames) gamesStore.fetchGames().catch(() => {})
  await loadCategories()
  await loadProducts()
})
</script>

<template>
  <section class="surface-card p-4 sm:p-6">
    <header class="flex flex-wrap items-end justify-between gap-3">
      <div>
        <h2 class="text-2xl font-semibold text-ink-1">商品管理</h2>
        <p class="mt-1 text-sm text-ink-2">老板端展示的平台商品。价格由规格决定；下架的规格不会删除，历史订单仍可查看。</p>
      </div>
      <button type="button" class="btn-primary min-h-[44px] !px-5" @click="startCreate">新建商品</button>
    </header>

    <div v-if="notice.text" class="mt-4" :class="notice.type === 'error' ? 'message-error' : 'message-success'">{{ notice.text }}</div>

    <!-- 分类 -->
    <div class="mt-6 rounded-card border border-line-1 p-4">
      <h3 class="font-semibold text-ink-1">分类</h3>
      <div class="mt-3 flex flex-wrap gap-2">
        <span v-for="category in categories" :key="category.id" class="tag inline-flex items-center gap-2" :class="{ 'opacity-50': !category.is_active }">
          {{ category.name }}（{{ category.product_count }}）
          <button type="button" class="text-xs text-primary" @click="renameCategory(category)">改名</button>
          <button type="button" class="text-xs text-ink-2" @click="toggleCategory(category)">{{ category.is_active ? '隐藏' : '显示' }}</button>
          <button type="button" class="text-xs text-danger" @click="removeCategory(category)">删除</button>
        </span>
      </div>
      <form class="mt-3 flex gap-2" @submit.prevent="addCategory">
        <input v-model="newCategory" class="input min-h-[40px] max-w-xs" maxlength="50" placeholder="新分类名称，例如：PC大神" />
        <button type="submit" class="btn-secondary min-h-[40px] !px-4">添加</button>
      </form>
    </div>

    <!-- 筛选 -->
    <div class="mt-5 flex flex-col gap-3 sm:flex-row sm:items-center">
      <input v-model="keyword" type="search" class="input min-h-[44px] sm:max-w-xs" placeholder="搜索商品标题" @keyup.enter="loadProducts" />
      <select v-model="filterCategory" class="input min-h-[44px] sm:max-w-[180px]" @change="loadProducts">
        <option value="">全部分类</option>
        <option v-for="category in categories" :key="category.id" :value="category.id">{{ category.name }}</option>
      </select>
      <button type="button" class="btn-secondary min-h-[44px] !px-4" @click="loadProducts">筛选</button>
      <span class="text-sm text-ink-3">共 {{ total }} 个</span>
    </div>

    <!-- 列表 -->
    <div v-if="loading" class="mt-5 space-y-3"><div v-for="n in 3" :key="n" class="skeleton h-20 !rounded-card" /></div>
    <div v-else-if="!products.length" class="empty-state mt-6">
      <h3 class="empty-state__title">还没有商品</h3>
      <p class="empty-state__copy">点击右上角「新建商品」上架第一个平台商品。</p>
    </div>
    <div v-else class="mt-5 overflow-x-auto">
      <table class="w-full min-w-[720px] text-sm">
        <thead class="text-left text-ink-3">
          <tr class="border-b border-line-1">
            <th class="py-2 pr-3">商品</th>
            <th class="py-2 pr-3">分类</th>
            <th class="py-2 pr-3">起价</th>
            <th class="py-2 pr-3">已售</th>
            <th class="py-2 pr-3">状态</th>
            <th class="py-2 text-right">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in products" :key="item.id" class="border-b border-line-1">
            <td class="py-3 pr-3">
              <p class="font-medium text-ink-1">{{ item.title }}</p>
              <p class="mt-0.5 text-xs text-ink-3">#{{ item.id }}<span v-if="item.is_featured"> · 精选</span><span v-if="item.daily_limit"> · 每日限购 {{ item.daily_limit }}</span></p>
            </td>
            <td class="py-3 pr-3 text-ink-2">{{ item.category_name || '未分类' }}</td>
            <td class="py-3 pr-3 text-price">¥{{ formatMoney(item.min_price) }}</td>
            <td class="py-3 pr-3 text-ink-2">{{ item.sold_count }}</td>
            <td class="py-3 pr-3"><span class="tag" :class="item.is_active ? '!bg-success-soft !text-success' : ''">{{ item.is_active ? '上架中' : '已下架' }}</span></td>
            <td class="py-3 text-right">
              <button type="button" class="btn-ghost !px-3 text-sm" @click="startEdit(item)">编辑</button>
              <button type="button" class="btn-ghost !px-3 text-sm" @click="toggleActive(item)">{{ item.is_active ? '下架' : '上架' }}</button>
              <a :href="`/products/${item.id}`" target="_blank" rel="noopener" class="btn-ghost !px-3 text-sm">预览</a>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- 编辑弹窗 -->
    <teleport to="body">
      <div v-if="editing" class="fixed inset-0 z-[70] flex items-end justify-center bg-black/50 sm:items-center" @click.self="editing = null">
        <div class="max-h-[92vh] w-full max-w-2xl overflow-y-auto rounded-t-panel bg-elevated p-5 shadow-pop sm:rounded-panel sm:p-7">
          <h3 class="text-xl font-semibold text-ink-1">{{ editing.id ? '编辑商品' : '新建商品' }}</h3>
          <div class="mt-5 grid gap-4">
            <label class="block"><span class="text-sm text-ink-2">标题 *</span><input v-model="editing.title" class="input mt-1 min-h-[44px]" maxlength="150" /></label>
            <label class="block"><span class="text-sm text-ink-2">副标题</span><input v-model="editing.subtitle" class="input mt-1 min-h-[44px]" maxlength="255" /></label>
            <div class="grid gap-4 sm:grid-cols-2">
              <label class="block"><span class="text-sm text-ink-2">分类</span>
                <select v-model="editing.category_id" class="input mt-1 min-h-[44px]">
                  <option :value="null">未分类</option>
                  <option v-for="category in categories" :key="category.id" :value="category.id">{{ category.name }}</option>
                </select>
              </label>
              <label class="block"><span class="text-sm text-ink-2">游戏</span>
                <select v-model="editing.game_id" class="input mt-1 min-h-[44px]">
                  <option :value="null">不限</option>
                  <option v-for="game in games" :key="game.id" :value="game.id">{{ game.name }}</option>
                </select>
              </label>
            </div>

            <div>
              <div class="flex items-center justify-between">
                <span class="text-sm text-ink-2">规格 *（至少一个）</span>
                <button type="button" class="text-sm text-primary" @click="editing.skus.push(blankSku())">+ 添加规格</button>
              </div>
              <div v-for="(sku, index) in editing.skus" :key="index" class="mt-2 grid grid-cols-[1fr_100px_120px_auto] items-center gap-2" :class="{ 'opacity-50': sku.is_active === false }">
                <input v-model="sku.name" class="input min-h-[40px]" placeholder="规格名，如 王牌打手" maxlength="50" />
                <input v-model="sku.price" type="number" min="0.01" step="0.01" class="input min-h-[40px]" placeholder="价格" />
                <select v-model="sku.required_level" class="input min-h-[40px]">
                  <option :value="null">所有打手</option>
                  <option value="ACE">仅王牌打手</option>
                </select>
                <button v-if="sku.id" type="button" class="text-xs text-ink-2" @click="sku.is_active = sku.is_active === false">{{ sku.is_active === false ? '启用' : '停用' }}</button>
                <button v-else type="button" class="text-xs text-danger" @click="editing.skus.splice(index, 1)">移除</button>
              </div>
            </div>

            <div>
              <div class="flex items-center justify-between">
                <span class="text-sm text-ink-2">封面图（第一张作为列表封面，最多 9 张）</span>
                <label class="cursor-pointer text-sm text-primary" :class="{ 'pointer-events-none opacity-50': uploading }">
                  {{ uploading ? '上传中…' : '+ 上传图片' }}
                  <input type="file" accept="image/png,image/jpeg,image/webp" multiple class="sr-only" @change="uploadCovers" />
                </label>
              </div>
              <div v-if="coverList(editing).length" class="mt-2 flex flex-wrap gap-2">
                <div v-for="(url, index) in coverList(editing)" :key="url" class="relative h-20 w-20 overflow-hidden rounded-tile border border-line-1">
                  <img :src="url" alt="" class="h-full w-full object-cover" />
                  <span v-if="index === 0" class="absolute left-1 top-1 rounded bg-black/60 px-1 text-[10px] text-white">封面</span>
                  <div class="absolute inset-x-0 bottom-0 flex justify-between bg-black/55 px-1 text-[10px] text-white">
                    <button v-if="index > 0" type="button" @click="moveCoverFirst(index)">设为封面</button>
                    <button type="button" class="ml-auto" @click="removeCover(index)">删除</button>
                  </div>
                </div>
              </div>
              <details class="mt-2 text-xs text-ink-3">
                <summary class="cursor-pointer">手动填写图片地址</summary>
                <textarea v-model="editing.cover_text" class="input mt-1 min-h-[64px] text-xs" placeholder="每行一个图片 URL" />
              </details>
            </div>
            <label class="block"><span class="text-sm text-ink-2">标签（逗号分隔，如：体验单，新人特惠）</span><input v-model="editing.tags_text" class="input mt-1 min-h-[44px]" /></label>
            <label class="block"><span class="text-sm text-ink-2">服务详情（支持简单 HTML，如 &lt;p&gt;、&lt;strong&gt;）</span><textarea v-model="editing.detail" class="input mt-1 min-h-[140px] font-mono text-xs" /></label>
            <div class="grid gap-4 sm:grid-cols-3">
              <label class="block"><span class="text-sm text-ink-2">已售（初始值）</span><input v-model="editing.sold_count" type="number" min="0" class="input mt-1 min-h-[44px]" /></label>
              <label class="block"><span class="text-sm text-ink-2">每日限购（空=不限）</span><input v-model="editing.daily_limit" type="number" min="1" class="input mt-1 min-h-[44px]" /></label>
              <label class="block"><span class="text-sm text-ink-2">排序（小的在前）</span><input v-model="editing.sort_order" type="number" class="input mt-1 min-h-[44px]" /></label>
            </div>
            <div class="flex gap-6 text-sm text-ink-1">
              <label class="inline-flex items-center gap-2"><input v-model="editing.is_featured" type="checkbox" /> 首页精选</label>
              <label class="inline-flex items-center gap-2"><input v-model="editing.is_active" type="checkbox" /> 上架</label>
            </div>
          </div>
          <div class="mt-6 flex justify-end gap-3">
            <button type="button" class="btn-ghost min-h-[44px] !px-5" @click="editing = null">取消</button>
            <button type="button" class="btn-primary min-h-[44px] !px-6" :disabled="saving" @click="save">{{ saving ? '保存中…' : '保存' }}</button>
          </div>
        </div>
      </div>
    </teleport>
  </section>
</template>
