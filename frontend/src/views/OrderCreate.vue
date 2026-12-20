<script setup>
import { rawKeyFor } from '@/utils/signedImage'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { useGamesStore } from '@/stores/games'
import { useOrdersStore } from '@/stores/orders'
import { useOrderTemplatesStore } from '@/stores/orderTemplates'
import { useServiceFeeStore } from '@/stores/serviceFee'
import { useAuthStore } from '@/stores/auth'
import { useAppUpdateStore } from '@/stores/appUpdate'
import { useSiteStore } from '@/stores/site'
import BottomSheet from '@/components/boss/BottomSheet.vue'
import BxIcon from '@/components/boss/BxIcon.vue'
import CouponPicker from '@/components/boss/CouponPicker.vue'
import DesignationPicker from '@/components/order/DesignationPicker.vue'
import OrderMemoryControls from '@/components/order/OrderMemoryControls.vue'
import { applyOrderMemory, readOrderMemory, saveOrderMemory } from '@/utils/orderMemory'
import SignedImage from '@/components/SignedImage.vue'
import api from '@/utils/api'
import { DEFAULT_PAYOUT_DELAY_DAYS, formatFeeRate, formatMoneyFixed, parsePayoutDelay, serviceFeeBreakdown } from '@/utils/display'
import { resolveGameVisual } from '@/utils/gameCatalog'
import { getPublishButtonLabel } from '@/utils/humanCopy'
import { cleanTemplatePayload, resetOrderForm } from '@/utils/orderTemplates'
import { measureOrderFlowStage } from '@/utils/orderFlowTiming'
import { completePurchase, usePurchaseIntent } from '@/utils/purchaseIntent'
import { tryDirectImageUpload } from '@/utils/directImageUpload'

const router = useRouter()
const route = useRoute()
const gamesStore = useGamesStore()
const ordersStore = useOrdersStore()
const templatesStore = useOrderTemplatesStore()
const serviceFeeStore = useServiceFeeStore()
const authStore = useAuthStore()
const appUpdateStore = useAppUpdateStore()
const siteStore = useSiteStore()
// 全局服务费设置与逐单开关对任何发布者生效（2026-10-11 修复：此前按管理员
// 身份门禁，普通用户发单既没有逐单选项、也不按全局费率收服务费）
const globalServiceFeeRate = ref(0)
const individualServiceFeeEnabled = ref(false)
const templateSheetOpen = ref(false)
const saveTemplateOpen = ref(false)
const templateName = ref('')
const templateMessage = ref('')
const errorMessage = ref('')
const submitting = ref(false)
const createActionsBar = ref(null)

function templateFields() {
  const fields = cleanTemplatePayload(formData.value)
  delete fields.attachments
  return fields
}

async function saveTemplate() {
  if (!templateName.value.trim()) { templateMessage.value = '请输入模板名称'; return }
  const result = await templatesStore.createTemplate(templateName.value, templateFields())
  if (!result.success) { templateMessage.value = result.error; return }
  saveTemplateOpen.value = false; templateName.value = ''; templateMessage.value = '模板已保存'
}

function applyTemplate(template) {
  formData.value = resetOrderForm({
    game_id: null, game_name: '', title: '', price: '', service_type: '陪玩', notes: '',
    description_raw: '', boss_contact: '', max_claims: 1, compensation_enabled: false,
    compensation_amount: '', payout_delay_days: '', payout_delay_hours: '',
    require_delivery_image: true,
    // 模板不存服务费字段，必须在此补默认值，否则留下 undefined 会被提交校验当成非法费率
    service_fee_enabled: false, service_fee_rate: '',
    attachments: formData.value.attachments,
  }, template)
  handleGameChange()
  // 指定人独立于 formData、不进模板；模板可能带别的 max_claims，指定模式下强制回 1
  if (claimMode.value === 'designated') {
    formData.value.max_claims = 1
  }
  if (individualServiceFeeEnabled.value && globalServiceFeeRate.value > 0) {
    formData.value.service_fee_enabled = true
  }
  templateSheetOpen.value = false
  templateMessage.value = `已应用模板：${template.name}`
}

async function removeTemplate(template) {
  await templatesStore.deleteTemplate(template.id)
}

const successMessage = ref('')
const attachmentTypes = ['image/png', 'image/jpeg', 'image/webp']
const maxAttachmentCount = 5
const maxAttachmentSize = 10 * 1024 * 1024
const uploadProgress = ref('')

// 真正待上传的图片只有 File 对象；从原单带过来的附件是 {url,name,...} 对象，
// 直接进 payload.attachments（OrderCreate schema 本就支持），不再走创建后上传。
function isUploadFile(item) {
  return typeof File !== 'undefined' && item instanceof File
}

// 选图：追加到已有图片后面（原单带入的图片也算名额），不合规的逐张拒绝并提示
function onPickFiles(event) {
  const picked = Array.from(event.target.files || [])
  event.target.value = ''
  if (!picked.length) return
  const current = Array.from(formData.value.attachments || [])
  const room = maxAttachmentCount - current.length
  if (room <= 0) {
    attachmentNotice.value = `最多 ${maxAttachmentCount} 张图片，先删掉一张再添加`
    return
  }
  const accepted = []
  let notice = picked.length > room ? `最多 ${maxAttachmentCount} 张图片，多出的已忽略` : ''
  for (const file of picked.slice(0, room)) {
    const error = validateAttachments([file])
    if (error) notice = error
    else accepted.push(file)
  }
  attachmentNotice.value = notice
  formData.value.attachments = [...current, ...accepted]
}

function removeAttachment(index) {
  const next = Array.from(formData.value.attachments || [])
  const [removed] = next.splice(index, 1)
  if (removed && previewUrls.has(removed)) {
    URL.revokeObjectURL(previewUrls.get(removed))
    previewUrls.delete(removed)
  }
  formData.value.attachments = next
  attachmentNotice.value = ''
}

// File -> 本地预览地址；删除或离开页面时释放
const previewUrls = new Map()
function previewUrlFor(file) {
  if (!previewUrls.has(file) && typeof URL !== 'undefined' && typeof URL.createObjectURL === 'function') {
    previewUrls.set(file, URL.createObjectURL(file))
  }
  return previewUrls.get(file) || ''
}
const attachmentNotice = ref('')
const attachmentItems = computed(() => Array.from(formData.value.attachments || [])
  .map((item, index) => {
    if (isUploadFile(item)) return { index, local: true, url: previewUrlFor(item), name: item.name }
    if (item && typeof item === 'object' && typeof item.url === 'string') return { index, local: false, url: item.url, name: item.name || '' }
    return null
  })
  .filter(Boolean))
onBeforeUnmount(() => {
  previewUrls.forEach((url) => URL.revokeObjectURL(url))
  previewUrls.clear()
})

function validateAttachments(files) {
  const selected = Array.from(files || []).filter(isUploadFile)
  if (selected.length > maxAttachmentCount) return '订单最多上传5张图片'
  const invalid = selected.find((file) => !attachmentTypes.includes((file.type || '').toLowerCase()))
  if (invalid) return `仅支持 PNG、JPEG、WebP 图片：${invalid.name}`
  const oversized = selected.find((file) => file.size > maxAttachmentSize)
  if (oversized) return `单张图片不能超过10MB：${oversized.name}`
  return ''
}

// 从原单带过来的附件条目（非 File）：URL 形状见 schemas/order.py 的 OrderAttachment
// （{url,name,size,content_type}），OrderCreate.attachments 接受的正是这个形态。
function carriedAttachments() {
  return Array.from(formData.value.attachments || [])
    .filter((item) => !isUploadFile(item) && item && typeof item === 'object' && typeof item.url === 'string')
    .map((item) => ({ ...item, url: rawKeyFor(item.url) || item.url }))
}

async function uploadAttachments(orderId, files) {
  const selected = Array.from(files || []).filter(isUploadFile)
  for (let index = 0; index < selected.length; index += 1) {
    const file = selected[index]
    submitStage.value = `图片上传中 ${index + 1}/${selected.length}`
    uploadProgress.value = `${index + 1}/${selected.length}（0%）`
    // 优先走 COS 直传（浏览器 -> 对象存储，不经服务器带宽）；
    // 未启用对象存储或直传失败时回退到原来的 multipart 上传。
    const direct = await tryDirectImageUpload(file, {
      scope: 'order_attachment',
      orderId,
      onProgress: (percent) => {
        uploadProgress.value = `${index + 1}/${selected.length}（${percent}%）`
      },
    })
    if (direct) continue
    const body = new FormData()
    body.append('attachment', file)
    await api.post(`/orders/${orderId}/attachments`, body, {
      headers: { 'Content-Type': 'multipart/form-data' },
      onUploadProgress: (event) => {
        const percent = event.total ? Math.round((event.loaded / event.total) * 100) : 0
        uploadProgress.value = `${index + 1}/${selected.length}（${percent}%）`
      },
    })
  }
  uploadProgress.value = ''
}

const formData = ref({
  game_id: null,
  game_name: '',
  title: '',
  price: '',
  service_type: '陪玩',
  notes: '',
  ai_tags: null,
  attachments: null,
  description_raw: '',
  // 老板ID / 炸单赔偿金 / 到账时效 / 最大接单人数
  boss_contact: '',
  max_claims: 1,
  compensation_enabled: false,
  compensation_amount: '',
  // 到账时效：表单保持留空（不预填）。不填时后端按默认 3 天算
  // （老板 2026-10-18），发布人想改再点下面的快捷选项或手填。
  payout_delay_days: '',
  payout_delay_hours: '',
  // 老板开关：必须上传完成截图才能申请结单（默认开启）
  require_delivery_image: true,
  service_fee_enabled: false,
  service_fee_rate: '',
})

// 到账时效快捷选项：点选后填入天/小时输入框
const payoutDelayShortcuts = [
  { label: '1天', days: 1, hours: '' },
  { label: '3天', days: 3, hours: '' },
  { label: '7天', days: 7, hours: '' },
  { label: '12小时', days: '', hours: 12 },
  { label: '1天12小时', days: 1, hours: 12 },
]

function applyPayoutDelayShortcut(shortcut) {
  formData.value.payout_delay_days = shortcut.days
  formData.value.payout_delay_hours = shortcut.hours
}

const serviceFeeShortcuts = [
  { label: '5%', rate: '5' },
  { label: '8%', rate: '8' },
  { label: '10%', rate: '10' },
]

const serviceFeePreview = computed(() => {
  if (!formData.value.service_fee_enabled) return null
  const price = Number(formData.value.price)
  if (!Number.isFinite(price) || price <= 0) return null
  const typed = Number(formData.value.service_fee_rate)
  const rate = formData.value.service_fee_rate === '' ? globalServiceFeeRate.value : typed
  const breakdown = serviceFeeBreakdown(price, Number.isFinite(rate) ? rate : 0)
  return { price, ratePercent: breakdown.ratePercent, fee: breakdown.fee, net: breakdown.net }
})

// 游戏下拉：只列管理员上架的游戏；仅有一个时默认选中
const catalogGames = computed(() => gamesStore.games)
const selectedGame = computed(() => (
  formData.value.game_id ? gamesStore.getGameById(Number(formData.value.game_id)) : null
))
// 发布栏锁 = 发布请求（submitting）+ 原单预填（recycleLoading，见 prefillFromOrder）；
// 不再读 store 的全局 loading——列表刷新/动作请求的 loading 不再误锁本页按钮。
const isSubmitting = computed(() => submitting.value || recycleLoading.value)
const submitStage = ref('')
const createdOrderUploadFailed = ref(false)
const createdOrderId = ref(null)

// ── 费用：发布后冻结 单价 × 接单人数 托管，达人完成、发单人确认后结算 ──
// 管理员发单不冻结余额（后端同口径），不显示余额。
const isAdminPublisher = computed(() => authStore.isAdmin)
const walletBalance = ref(null)
async function loadBalance() {
  if (isAdminPublisher.value) return
  try {
    const response = await api.get('/wallet')
    walletBalance.value = Number(response.data?.available_balance ?? 0)
  } catch {
    // 读不到余额不拦发布：后端发单时仍会校验余额
  }
}
const unitPrice = computed(() => {
  const price = Number(formData.value.price)
  return Number.isFinite(price) && price > 0 ? price : 0
})
const effectiveClaims = computed(() => (
  claimMode.value === 'designated' ? 1 : Math.max(1, Math.trunc(Number(formData.value.max_claims) || 1))
))
const escrowTotal = computed(() => Math.round(unitPrice.value * effectiveClaims.value * 100) / 100)
// 优惠券（自定义发单范围）：平台补贴优惠部分，老板只冻结差价；管理员发单不能用券
const coupon = ref(null)
const couponReady = ref(false)
const couponRevision = ref(0)
const couponDiscount = computed(() => (
  isAdminPublisher.value ? 0 : Math.min(Number(coupon.value?.discount || 0), escrowTotal.value)
))
const payableTotal = computed(() => Math.max(0, Math.round((escrowTotal.value - couponDiscount.value) * 100) / 100))
const balanceShortfall = computed(() => {
  if (isAdminPublisher.value || walletBalance.value == null) return 0
  return Math.max(0, Math.round((payableTotal.value - walletBalance.value) * 100) / 100)
})
// 本单实际服务费率（%）：逐单开关开启时看本单设置，否则按全局费率
const effectiveFeeRate = computed(() => {
  if (!individualServiceFeeEnabled.value) return globalServiceFeeRate.value
  if (!formData.value.service_fee_enabled) return 0
  const typed = Number(formData.value.service_fee_rate)
  return formData.value.service_fee_rate === '' || formData.value.service_fee_rate == null || !Number.isFinite(typed)
    ? globalServiceFeeRate.value
    : typed
})
const talentNet = computed(() => (
  unitPrice.value > 0 && effectiveFeeRate.value > 0
    ? serviceFeeBreakdown(unitPrice.value, effectiveFeeRate.value).net
    : null
))

// 「更多设置」默认收起，折叠时用一行摘要说明当前取值
const advancedOpen = ref(false)
const advancedSummary = computed(() => {
  const parts = []
  const days = Number(formData.value.payout_delay_days)
  const hours = Number(formData.value.payout_delay_hours)
  const delayUnset = (formData.value.payout_delay_days === '' || formData.value.payout_delay_days == null)
    && (formData.value.payout_delay_hours === '' || formData.value.payout_delay_hours == null)
  if (delayUnset) {
    parts.push(`${DEFAULT_PAYOUT_DELAY_DAYS} 天到账`)
  } else {
    const text = `${days > 0 ? `${days}天` : ''}${hours > 0 ? `${hours}小时` : ''}`
    // 后端不接受 0 天 0 小时：摘要直接提示，不要写成「完结即到账」误导发单人
    parts.push(text ? `${text}到账` : '到账时效不能为 0')
  }
  parts.push(formData.value.require_delivery_image ? '结单需截图' : '结单不强制截图')
  const compensation = Number(formData.value.compensation_amount)
  parts.push(formData.value.compensation_enabled && compensation > 0 ? `炸单赔偿 ¥${compensation}` : '无炸单赔偿')
  if (effectiveFeeRate.value > 0) parts.push(`服务费 ${formatFeeRate(effectiveFeeRate.value)}`)
  if (formData.value.notes.trim()) parts.push('有备注')
  return parts.join(' · ')
})

// 发布按钮置灰时告诉用户还差什么（比报错更早、更具体）
const missingItems = computed(() => {
  const items = []
  if (!selectedGame.value || gameOffline.value) items.push('选择游戏')
  if (!formData.value.title.trim()) items.push('填写标题')
  if (!(Number(formData.value.price) > 0)) items.push('填写价格')
  if (claimMode.value === 'designated' && !designatedUser.value) items.push('选择指定达人')
  if (!formData.value.boss_contact.trim()) items.push('填写老板ID')
  return items
})

// 老板ID记在本机（按账号区分），下次发单自动带出
function saveBossContact(value) {
  saveOrderMemory(authStore.user?.id, { ...formData.value, boss_contact: value })
}
const bossContactRemembered = ref(false)
const memoryEnabled = ref(readOrderMemory(authStore.user?.id).enabled)
function clearRememberedFields() {
  if (bossContactRemembered.value) formData.value.boss_contact = ''
  bossContactRemembered.value = false
}

// 老板端外壳（App.vue 同口径：非打手、非管理员）：底部 Tab 高度不同，操作栏抬高的距离不同
const inBossShell = computed(() => !authStore.isBooster && !authStore.isAdmin)

// ── 游戏选择：常用的直接点，其余在弹层里搜索 ──
const gamePickerOpen = ref(false)
const gameQuery = ref('')
const featuredGames = computed(() => {
  const list = catalogGames.value.slice(0, 8)
  const selected = selectedGame.value
  if (selected && !list.some((game) => Number(game.id) === Number(selected.id))) {
    return [selected, ...list.slice(0, 7)]
  }
  return list
})
const filteredGames = computed(() => {
  const query = gameQuery.value.trim().toLowerCase()
  if (!query) return catalogGames.value
  return catalogGames.value.filter((game) => String(game.name || '').toLowerCase().includes(query))
})
function selectGame(game) {
  formData.value.game_id = game.id
  handleGameChange()
  gamePickerOpen.value = false
  gameQuery.value = ''
}
function gameIcon(game) {
  return resolveGameVisual(game).icon
}
const titlePlaceholder = computed(() => (
  selectedGame.value ? `例如：${selectedGame.value.name} 上分单` : '例如：三角洲烽火地带上分单'
))

// 接单方式：公开（默认）/ 指定（只有一名指定打手可见可接）。
// 指定人状态独立于 formData，避免被模板/租户字段影响；max_claims 在指定模式下锁定为 1。
const claimMode = ref('public')
const designatedUser = ref(null)

function setClaimMode(mode) {
  claimMode.value = mode === 'designated' ? 'designated' : 'public'
  if (claimMode.value === 'designated') {
    formData.value.max_claims = 1
  }
}

// 指定模式下无论模板/预填把 max_claims 写成多少，都强制回 1（输入框同时 disabled）
watch(() => formData.value.max_claims, (value) => {
  if (claimMode.value === 'designated' && Number(value) !== 1) {
    formData.value.max_claims = 1
  }
})

const canPublish = computed(() => {
  return Boolean(
    selectedGame.value
    && !gameOffline.value
    && (isAdminPublisher.value || couponReady.value)
    && formData.value.title.trim()
    && Number(formData.value.price) > 0
    && (claimMode.value !== 'designated' || Boolean(designatedUser.value))
    && formData.value.boss_contact.trim()
    && balanceShortfall.value === 0
  )
})

function handleGameChange() {
  const game = selectedGame.value
  const types = game?.service_template?.service_types || []
  if (!types.includes(formData.value.service_type)) formData.value.service_type = types[0] || '陪玩'
  formData.value.game_name = game?.name || ''
}

// 发单权限门禁（独立于上面的表单校验 canPublish，现有测试精确断言表单表达式）。
// 无权限时整页只显示阻止卡片，不加载游戏/模板/服务费，也不处理重建预填。
const hasPublishPermission = computed(() => authStore.canPublish)
const publishApplyEnabled = computed(() => siteStore.settings.publish_permission_apply_enabled !== false)

// ── 重建 / 续单预填（URL: /orders/create?recycle=<orderId>&mode=rebuild|repeat）──
// 原游戏已下架时保留 game_id/game_name 并告警，发布被 canPublish 拦截
const recycleOrderId = ref(null)
const sourceOrderId = ref(null)
const recycleMode = ref('')
// 预填是否失败/原单是否有可指定打手：续单失败时绝不能悄悄按公开单发布。
const recyclePrefillFailed = ref(false)
const repeatSourceTargetId = ref(null)
const repeatDispatchHint = computed(() => {
  if (recycleMode.value !== 'repeat') return ''
  if (claimMode.value !== 'designated') {
    return '本次续单按公开单发布，所有符合条件的达人都可以看见并接单。'
  }
  if (!designatedUser.value) {
    return '本次续单为指定接单，请先选择达人；发布后仅指定达人可见并可接单。'
  }
  const username = designatedUser.value.username || '原接单达人'
  return `本次续单指定给 ${username}，仅该达人可见并可接单。`
})
// 预填原单期间的页面本地锁：详情请求现在不写 store 的全局 loading（它归列表
// 请求所有），预填要不要禁用发布栏由本页自己的请求状态决定，互不牵连。
const recycleLoading = ref(false)
const gameOffline = computed(() => (
  Boolean(formData.value.game_id)
  && !catalogGames.value.some((game) => Number(game.id) === Number(formData.value.game_id))
))

async function prefillFromOrder(orderId, mode) {
  sourceOrderId.value = null
  recycleOrderId.value = orderId
  recycleMode.value = mode
  recyclePrefillFailed.value = false
  repeatSourceTargetId.value = null
  recycleLoading.value = true
  try {
    const result = await ordersStore.fetchOrder(orderId)
    const order = result?.success ? result.data : null
    if (!order) {
      recyclePrefillFailed.value = true
      errorMessage.value = result?.error || '原订单读取失败，请手动填写后发布'
      return
    }
    if (Number(order.user_id) !== Number(authStore.user?.id)) {
      recyclePrefillFailed.value = true
      errorMessage.value = '只能续单或重建自己发布的订单'
      return
    }
    sourceOrderId.value = order.id
    const price = order.price != null ? String(order.price) : ''
    const compensation = Number(order.compensation_amount || 0)
    formData.value = {
      ...formData.value,
      game_id: order.game_id ?? null,
      game_name: order.game_name || '',
      service_type: order.service_type || '',
      // 续单：指定同一位打手（标题「指定<打手名>」）；无人接过的单没有打手可指定，
      // 沿用原标题（此时续单与重建等价）；重建一律沿用原标题
      title: mode === 'repeat' && order.booster?.username
        ? `指定${order.booster.username}`
        : (order.title || ''),
      price,
      description_raw: order.description_raw || '',
      notes: order.notes || '',
      boss_contact: order.boss_contact || '',
      max_claims: Number(order.max_claims) || 1,
      compensation_enabled: compensation > 0,
      compensation_amount: compensation > 0 ? String(order.compensation_amount) : '',
      payout_delay_days: order.payout_delay_days ?? '',
      payout_delay_hours: order.payout_delay_hours ?? '',
      require_delivery_image: Boolean(order.require_delivery_image),
      // 原单附件以对象形态直接进 payload.attachments（含 /uploads/orders/ URL），
      // 用户仍可继续选新图一起发布
      attachments: Array.isArray(order.attachments) ? [...order.attachments] : [],
    }
    // 指定接单预填：
    // - 原单本身指定了打手：重建/续单都沿用该指定人；
    // - 普通续单：把原单打手作为指定人，让「续单」真正只给他；
    // - 普通重建：保持公开模式，不擅自指定原打手。
    const designatedPrefill = order.designated_booster
      || (mode === 'repeat' ? order.booster : null)
    if (designatedPrefill?.id != null) {
      claimMode.value = 'designated'
      repeatSourceTargetId.value = mode === 'repeat' ? Number(designatedPrefill.id) : null
      designatedUser.value = {
        id: designatedPrefill.id,
        username: designatedPrefill.username,
        avatar_url: designatedPrefill.avatar_url ?? null,
        ...(designatedPrefill.deposit_balance != null
          ? { deposit_balance: designatedPrefill.deposit_balance }
          : {}),
      }
      formData.value.max_claims = 1
    } else if (mode === 'repeat' && order.booster_id != null) {
      // 原单确实有接单打手，详情却没能给出可指定的目标信息：这是数据/接口
      // 异常，绝不能悄悄按公开单发布（否则全站打手都可见，正是 2026-11-24
      // 反馈的 bug）。直接阻断，让用户重试或改用重建。
      recyclePrefillFailed.value = true
      errorMessage.value = '无法读取原单的接单达人信息，续单可能变成公开单；请重新打开续单或改用「重建订单」'
      claimMode.value = 'public'
      designatedUser.value = null
      return
    } else {
      claimMode.value = 'public'
      designatedUser.value = null
    }
    if (individualServiceFeeEnabled.value) {
      const feeRate = Number(order.service_fee_rate || 0)
      formData.value.service_fee_enabled = feeRate > 0
      formData.value.service_fee_rate = feeRate > 0 ? String(order.service_fee_rate) : ''
    }
    // 游戏仍在架时同步 catalog 里的最新名称；已下架则保留原值并告警
    if (selectedGame.value) {
      handleGameChange()
    }
  } catch (err) {
    recyclePrefillFailed.value = true
    errorMessage.value = err?.message || '原订单读取失败，请稍后重试或改用重建订单'
  } finally {
    // 预填结束（成功、失败、原单不存在）都要解锁发布栏
    recycleLoading.value = false
  }
}

async function publishOrder() {
  if (submitting.value) return
  if (!isAdminPublisher.value && !couponReady.value) return
  // 发版后长驻旧页面的入口：旧代码可能不认识指定派单，先要求刷新再发单。
  if (appUpdateStore.available) {
    errorMessage.value = '系统已更新，请刷新页面后再发布订单'
    return
  }
  // 续单必须确认原单/指定人：预填失败时默认 public 会悄悄把指定单发成公开单。
  if (recycleMode.value === 'repeat' && recyclePrefillFailed.value) {
    errorMessage.value = '原订单读取失败，无法确认指定达人；请重新打开续单或改用重建订单'
    return
  }
  if (recycleMode.value === 'repeat' && repeatSourceTargetId.value && claimMode.value !== 'designated') {
    errorMessage.value = '原单有接单达人，续单默认指定该达人；如确需公开，请改用「重建订单」'
    return
  }
  if (claimMode.value === 'designated' && !designatedUser.value) {
    errorMessage.value = '请选择指定达人'
    return
  }
  if (!canPublish.value) {
    errorMessage.value = balanceShortfall.value > 0
      ? `余额还差 ${formatMoneyFixed(balanceShortfall.value)}，充值后再发布`
      : `还差：${missingItems.value.join('、') || '必填项'}`
    return
  }

  const buyerId = authStore.user.id
  const session = authStore.getSessionContext()
  submitting.value = true
  errorMessage.value = ''
  submitStage.value = '创建订单中'
  const attachmentCount = Array.from(formData.value.attachments || []).filter(isUploadFile).length
  try {
    await measureOrderFlowStage('order_publish', 'publish_total', async () => {
      uploadProgress.value = ''

      const attachmentError = validateAttachments(formData.value.attachments)
      if (attachmentError) {
        errorMessage.value = attachmentError
        return
      }

      const bossContact = formData.value.boss_contact.trim()
      // 老板 2026-10-05 拍板：老板ID必填（打手接单后凭此添加老板好友）
      if (!bossContact) {
        errorMessage.value = '请填写老板ID'
        return
      }
      if (bossContact.length > 64) {
        errorMessage.value = '老板ID不能超过 64 个字符'
        return
      }

      let compensationAmount = null
      if (formData.value.compensation_enabled) {
        compensationAmount = Number(formData.value.compensation_amount)
        if (!Number.isFinite(compensationAmount) || compensationAmount <= 0) {
          errorMessage.value = '炸单赔偿金需为大于 0 的金额'
          advancedOpen.value = true
          return
        }
      }

      const payoutDelay = parsePayoutDelay(formData.value.payout_delay_days, formData.value.payout_delay_hours)
      if (payoutDelay.error) {
        errorMessage.value = payoutDelay.error
        advancedOpen.value = true
        return
      }

      // 指定单只能 1 人接：即使 formData 被模板/旧值污染，也按 1 提交
      const maxClaims = claimMode.value === 'designated'
        ? 1
        : Number(formData.value.max_claims)
      if (!Number.isInteger(maxClaims) || maxClaims < 1 || maxClaims > 100) {
        errorMessage.value = '最大接单人数需为 1-100 的整数'
        return
      }

      let serviceFeeRate = null
      // null/undefined 视同留空（走全局费率），只有显式填了值才校验
      if (individualServiceFeeEnabled.value && formData.value.service_fee_enabled && formData.value.service_fee_rate != null && formData.value.service_fee_rate !== '') {
        serviceFeeRate = Number(formData.value.service_fee_rate)
        if (!Number.isFinite(serviceFeeRate) || serviceFeeRate < 0 || serviceFeeRate > 100) {
          errorMessage.value = '服务费费率需为 0-100 之间的数值'
          advancedOpen.value = true
          return
        }
      }

      const title = formData.value.title.trim()
      // 标题必填（2026-10-19 老板拍板）：这里再拦一道，后端同样强制
      if (!title) {
        errorMessage.value = '请填写订单标题'
        return
      }
      const payload = {
        checkout: usePurchaseIntent(buyerId, 'custom', 0, unitPrice.value, isAdminPublisher.value ? 0 : payableTotal.value),
        source_order_id: sourceOrderId.value,
        game_id: selectedGame.value.id,
        game_name: selectedGame.value.name,
        title,
        price: Number(formData.value.price),
        // 需求描述改为可选：留空就不传，后端归一为 NULL，列表会自动回退到标题/AI 摘要
        description_raw: formData.value.description_raw.trim() || null,
        service_type: formData.value.service_type,
        notes: formData.value.notes.trim() || null,
        boss_contact: bossContact || null,
        max_claims: maxClaims,
        // 指定模式带指定人 id；公开模式显式传 null，避免旧值残留
        designated_booster_id: claimMode.value === 'designated'
          ? (designatedUser.value?.id ?? null)
          : null,
        payout_delay_days: payoutDelay.days,
        payout_delay_hours: payoutDelay.hours,
        require_delivery_image: formData.value.require_delivery_image,
      }
      if (compensationAmount != null) {
        payload.compensation_amount = compensationAmount
      }
      // 从原单带过来的附件（URL 条目）直接进 payload；File 仍走创建后上传
      if (individualServiceFeeEnabled.value) {
        payload.service_fee_enabled = formData.value.service_fee_enabled
        if (serviceFeeRate != null) payload.service_fee_rate = serviceFeeRate
      }
      if (!isAdminPublisher.value && coupon.value?.id) {
        payload.coupon_id = coupon.value.id
      }
      const keptAttachments = carriedAttachments()
      if (keptAttachments.length) {
        payload.attachments = keptAttachments
      }

      submitStage.value = '创建订单中'
      const result = await measureOrderFlowStage(
        'order_publish',
        'create_api',
        () => ordersStore.createOrder(payload),
        attachmentCount,
      )
      if (!authStore.isCurrentSession(session, { requireSameToken: false })) return
      if (!result.success) {
        if (result.detail?.code === 'checkout_changed' && result.detail.order_id) {
          completePurchase(buyerId, 'custom', 0)
          await router.replace({ name: 'order-detail', params: { id: result.detail.order_id } })
          return
        }
        if (result.detail?.code === 'quote_changed') {
          couponReady.value = false
          couponRevision.value += 1
        }
        errorMessage.value = result.error
        return
      }
      createdOrderId.value = result.data.id
      completePurchase(buyerId, 'custom', 0)
      saveBossContact(bossContact)

      try {
        await measureOrderFlowStage(
          'order_publish',
          'attachment_uploads',
          () => uploadAttachments(result.data.id, formData.value.attachments),
          attachmentCount,
        )
      } catch (error) {
        uploadProgress.value = ''
        createdOrderUploadFailed.value = true
        errorMessage.value = `订单已创建，但图片上传失败：${error.message || '请稍后重试'}。请勿重新发布同一订单，附件仍保留在表单中。`
        return
      }

      successMessage.value = '需求发出去了，等达人接单。'
      submitStage.value = '即将跳转'
      await new Promise((resolve) => window.setTimeout(resolve, 900))
      await router.push(inBossShell.value
        ? { name: 'order-detail', params: { id: result.data.id } }
        : { name: 'orders' })
    }, attachmentCount)
  } finally {
    submitting.value = false
    submitStage.value = ''
  }
}

watch(() => authStore.user?.id, () => {
  formData.value.boss_contact = ''; formData.value.description_raw = ''; formData.value.notes = ''
  formData.value.attachments = []; formData.value.game_id = null; formData.value.game_name = ''
  sourceOrderId.value = null
  bossContactRemembered.value = false
  memoryEnabled.value = readOrderMemory(authStore.user?.id).enabled
  if (recycleOrderId.value) recyclePrefillFailed.value = true
})

watch(
  catalogGames,
  (games) => {
    if (formData.value.game_id == null && games.length === 1) {
      formData.value.game_id = games[0].id
      handleGameChange()
    }
  },
  { immediate: true }
)

onMounted(async () => {
  // 无发单权限：不请求游戏目录/模板/服务费，也不处理 recycle 预填，直接展示阻止卡片
  if (!hasPublishPermission.value) return
  window.addEventListener('focus', loadBalance)
  await Promise.all([gamesStore.ensureCatalog(), templatesStore.fetchTemplates(), loadBalance()])
  // 全局服务费设置任何发布者都要读：总开关关闭时本单按全局费率烙盘
  // （表单给一句说明），开启时才渲染逐单「本单服务费」区块。
  const feeResult = await serviceFeeStore.fetchSettings(true)
  if (feeResult.success) {
    globalServiceFeeRate.value = Number(feeResult.data?.service_fee_rate ?? 0)
    individualServiceFeeEnabled.value = authStore.isAdmin && Boolean(feeResult.data?.individual_service_fee_enabled)
    if (individualServiceFeeEnabled.value && globalServiceFeeRate.value > 0) {
      formData.value.service_fee_enabled = true
    }
  }
  // 续单/重建前主动核对一次构建版本：长驻旧页面（微信 XWEB）里跑的旧代码
  // 不认识指定派单，会把续单发成公开单（2026-11-24 线上反馈）。
  const recycleId = Number(route.query.recycle)
  const wantsRecycle = Number.isInteger(recycleId) && recycleId > 0
  if (!wantsRecycle && !formData.value.boss_contact) {
    applyOrderMemory(authStore.user?.id, formData.value)
    const rememberedType = readOrderMemory(authStore.user?.id).fields.service_type
    if (rememberedType) formData.value.service_type = rememberedType
    if (selectedGame.value) handleGameChange()
    const saved = readOrderMemory(authStore.user?.id).fields.boss_contact || ''
    if (saved) {
      formData.value.boss_contact = saved
      bossContactRemembered.value = true
    }
  }
  if (wantsRecycle) {
    await appUpdateStore.checkNow()
    if (appUpdateStore.available) {
      recyclePrefillFailed.value = true
      errorMessage.value = '系统已更新，请刷新页面后再续单（当前页面运行的是旧版本）'
      return
    }
  }
  // 重建 / 续单：等 catalog 就绪后再拉原单，避免游戏下拉还没渲染
  if (wantsRecycle) {
    const mode = route.query.mode === 'repeat' ? 'repeat' : 'rebuild'
    await prefillFromOrder(recycleId, mode)
    if (mode === 'rebuild' && !errorMessage.value) {
      await nextTick()
      window.requestAnimationFrame(() => {
        createActionsBar.value?.scrollIntoView({ behavior: 'smooth', block: 'end' })
      })
    }
  }
})

// 取消：有站内历史就返回上一页，否则回订单列表（直接打开链接时 back 会离开站点）
function goBack() {
  if (window.history.state?.back) router.back()
  else router.push({ name: 'orders' })
}

// 去充值后切回本页时刷新余额（focus 监听在 onMounted 里注册）
onBeforeUnmount(() => window.removeEventListener('focus', loadBalance))
</script>

<template>
  <div class="create-page" :class="{ bx: !inBossShell, 'create-page--boss': inBossShell }">
    <div :class="inBossShell ? 'bx-container pb-6 pt-4 md:pb-16 md:pt-10' : 'page-shell page-shell--create'">
      <template v-if="hasPublishPermission">
        <header class="max-w-3xl">
          <p class="bx-eyebrow">自定义发单</p>
          <h1 class="bx-display mt-2 text-4xl md:text-5xl">发布需求</h1>
          <p class="mt-3 text-sm leading-6 bx-muted md:text-[15px]">
            写清楚想要什么、愿意出多少钱，发布后达人在大厅接单。钱先托管在平台，达人完成、你确认后才结算。
          </p>
        </header>

        <!-- 重建 / 续单：按原单预填后的提示横幅 -->
        <div v-if="recycleOrderId" class="notice mt-5">
          <p>已根据订单 #{{ recycleOrderId }} 预填（{{ recycleMode === 'repeat' ? '续单' : '重建' }}），可修改后发布</p>
          <p v-if="repeatDispatchHint" class="mt-1">{{ repeatDispatchHint }}</p>
        </div>

        <div class="create-grid mt-6">
          <div class="min-w-0 space-y-3">
            <!-- 模板 -->
            <section class="panel panel--compact">
              <div class="flex flex-wrap items-center gap-2">
                <span class="mr-1 text-sm font-semibold">常用模板</span>
                <button
                  v-for="template in templatesStore.templates.slice(0, 6)"
                  :key="template.id"
                  type="button"
                  class="bx-chip"
                  @click="applyTemplate(template)"
                >{{ template.name }}</button>
                <span v-if="!templatesStore.hasTemplates" class="hidden text-xs bx-faint sm:inline">把常发的订单存成模板，下次一键带出</span>
                <span class="ml-auto flex gap-2">
                  <button v-if="templatesStore.hasTemplates" type="button" class="bx-btn bx-btn-ghost bx-btn-sm" @click="templateSheetOpen = true">管理</button>
                  <button type="button" class="bx-btn bx-btn-ghost bx-btn-sm" @click="saveTemplateOpen = true; templateMessage = ''">存为模板</button>
                </span>
              </div>
              <p v-if="templateMessage" class="mt-2 text-xs bx-muted">{{ templateMessage }}</p>
            </section>

            <!-- 1. 游戏 -->
            <section class="panel">
              <p class="bx-eyebrow">游戏 <span class="req">*</span></p>
              <div class="mt-3 flex flex-wrap gap-2" role="group" aria-label="选择游戏">
                <button
                  v-for="game in featuredGames"
                  :key="game.id"
                  type="button"
                  class="game-chip"
                  :class="{ 'game-chip--active': Number(formData.game_id) === Number(game.id), 'game-chip--plain': !gameIcon(game) }"
                  :aria-pressed="Number(formData.game_id) === Number(game.id)"
                  @click="selectGame(game)"
                >
                  <img v-if="gameIcon(game)" :src="gameIcon(game)" alt="" class="game-chip__icon" loading="lazy" />
                  <span class="truncate">{{ game.name }}</span>
                </button>
                <button
                  v-if="catalogGames.length > featuredGames.length"
                  type="button"
                  class="game-chip game-chip--more"
                  @click="gamePickerOpen = true"
                >
                  <BxIcon name="search" :size="15" />全部 {{ catalogGames.length }} 款
                </button>
              </div>
              <label v-if="selectedGame?.service_template?.service_types?.length" class="mt-3 block">
                <span class="bx-field-label">服务类型</span>
                <select v-model="formData.service_type" class="bx-input">
                  <option v-for="type in selectedGame.service_template.service_types" :key="type" :value="type">{{ type }}</option>
                </select>
              </label>
              <p v-if="!catalogGames.length" class="mt-2 text-xs bx-faint">暂无可选游戏，请联系管理员上架</p>
              <!-- 原单游戏已被下架：保留原值但禁止发布，逼用户重新选 -->
              <p v-if="gameOffline" class="mt-2 text-xs font-semibold warn-text">原游戏「{{ formData.game_name }}」已下架，请重新选择</p>
            </section>

            <!-- 2. 需求 -->
            <section class="panel space-y-4">
              <p class="bx-eyebrow">需求</p>
              <div>
                <label class="bx-field-label" for="create-title">订单标题 <span class="req">*</span></label>
                <input id="create-title" v-model="formData.title" type="text" maxlength="200" class="bx-input" :placeholder="titlePlaceholder" />
              </div>
              <div>
                <label class="bx-field-label" for="create-description">需求描述（可选）</label>
                <textarea
                  id="create-description"
                  v-model="formData.description_raw"
                  rows="4"
                  class="bx-input resize-none"
                  placeholder="段位、目标、时间安排、位置要求……写得越清楚，接单越快"
                ></textarea>
              </div>
              <div>
                <p class="bx-field-label">图片（可选，最多 {{ maxAttachmentCount }} 张）</p>
                <div class="flex flex-wrap gap-2">
                  <div v-for="item in attachmentItems" :key="`${item.local ? 'f' : 'u'}-${item.index}`" class="thumb">
                    <img v-if="item.local" :src="item.url" :alt="item.name || '订单图片'" class="h-full w-full object-cover" />
                    <SignedImage v-else :raw-url="item.url" :alt="item.name || '订单图片'" class="h-full w-full object-cover" />
                    <button type="button" class="thumb__remove" :aria-label="`删除图片 ${item.name || ''}`" @click="removeAttachment(item.index)">
                      <BxIcon name="close" :size="12" />
                    </button>
                  </div>
                  <label v-if="attachmentItems.length < maxAttachmentCount" class="thumb thumb--add" for="create-attachments">
                    <BxIcon name="plus" :size="20" />
                    <span class="text-[11px]">添加图片</span>
                  </label>
                  <input id="create-attachments" type="file" accept="image/png,image/jpeg,image/webp" multiple class="sr-only" @change="onPickFiles" />
                </div>
                <p class="mt-2 text-xs bx-faint">支持 PNG、JPEG、WebP，单张不超过 10MB；可放段位截图、战绩等。</p>
                <p v-if="attachmentNotice" class="mt-1 text-xs warn-text">{{ attachmentNotice }}</p>
                <p v-if="uploadProgress" class="mt-1 text-xs bx-muted">图片上传中：{{ uploadProgress }}</p>
              </div>
            </section>

            <!-- 3. 价格与接单 -->
            <section class="panel space-y-4">
              <p class="bx-eyebrow">价格与接单</p>
              <div class="grid gap-4 sm:grid-cols-2">
                <div>
                  <label class="bx-field-label" for="create-price">每人价格 <span class="req">*</span></label>
                  <div class="price-input">
                    <span class="price-input__unit">¥</span>
                    <input id="create-price" v-model="formData.price" type="number" inputmode="decimal" min="0.01" step="0.01" class="bx-input bx-num" placeholder="例如：88" />
                  </div>
                </div>
                <div>
                  <label class="bx-field-label" for="create-max-claims">需要几位达人</label>
                  <div class="stepper" :class="{ 'stepper--disabled': claimMode === 'designated' }">
                    <button type="button" aria-label="减少" :disabled="claimMode === 'designated' || effectiveClaims <= 1" @click="formData.max_claims = effectiveClaims - 1">−</button>
                    <input
                      id="create-max-claims"
                      v-model="formData.max_claims"
                      type="number"
                      min="1"
                      max="100"
                      step="1"
                      class="stepper__input bx-num"
                      placeholder="1"
                      :disabled="claimMode === 'designated'"
                    />
                    <button type="button" aria-label="增加" :disabled="claimMode === 'designated' || effectiveClaims >= 100" @click="formData.max_claims = effectiveClaims + 1">+</button>
                  </div>
                  <p class="mt-1 text-xs bx-faint">{{ claimMode === 'designated' ? '指定单固定 1 人接单' : '每位达人都按上面的价格结算' }}</p>
                </div>
              </div>

              <!-- 接单方式：公开 → 全大厅可接；指定 → 仅指定达人可见可接（固定 1 人） -->
              <div>
                <p class="bx-field-label">接单方式</p>
                <div class="seg" role="group" aria-label="接单方式">
                  <button
                    type="button"
                    class="seg__item"
                    :class="{ 'seg__item--active': claimMode === 'public' }"
                    :aria-pressed="claimMode === 'public'"
                    @click="setClaimMode('public')"
                  >
                    <span class="font-semibold">公开接单</span>
                    <span class="text-xs bx-muted">大厅里符合条件的达人都能接</span>
                  </button>
                  <button
                    type="button"
                    class="seg__item"
                    :class="{ 'seg__item--active': claimMode === 'designated' }"
                    :aria-pressed="claimMode === 'designated'"
                    @click="setClaimMode('designated')"
                  >
                    <span class="font-semibold">指定接单</span>
                    <span class="text-xs bx-muted">只给你选的那位达人</span>
                  </button>
                </div>
                <template v-if="claimMode === 'designated'">
                  <p class="mt-3 text-xs font-semibold accent-text">指定单仅 1 人接单，其他达人看不到也接不了</p>
                  <div class="mt-3">
                    <DesignationPicker v-model="designatedUser" />
                  </div>
                </template>
              </div>
            </section>

            <!-- 4. 联系方式 -->
            <section class="panel">
              <p class="bx-eyebrow">联系方式</p>
              <label class="bx-field-label mt-3" for="create-boss-contact">老板ID <span class="req">*</span></label>
              <input
                id="create-boss-contact"
                v-model="formData.boss_contact"
                type="text"
                class="bx-input"
                maxlength="64"
                placeholder="游戏 ID / 微信号，达人接单后加你好友"
                @input="bossContactRemembered = false"
              />
              <p class="mt-1 text-xs bx-faint">
                {{ bossContactRemembered ? '已自动填入你上次用的老板ID' : '只有接单的达人能看到' }}
              </p>
              <OrderMemoryControls v-model="memoryEnabled" :user-id="authStore.user?.id || 0" @cleared="clearRememberedFields" />
            </section>

            <!-- 5. 更多设置（默认收起） -->
            <section class="panel panel--compact">
              <button
                type="button"
                class="flex w-full items-center justify-between gap-3 text-left"
                :aria-expanded="advancedOpen"
                aria-controls="create-advanced"
                @click="advancedOpen = !advancedOpen"
              >
                <span class="min-w-0">
                  <span class="block text-sm font-semibold">更多设置</span>
                  <span class="mt-0.5 block truncate text-xs bx-muted">{{ advancedSummary }}</span>
                </span>
                <span class="chev" :class="{ 'chev--open': advancedOpen }"><BxIcon name="chevron" :size="16" /></span>
              </button>

              <div v-show="advancedOpen" id="create-advanced" class="mt-4 space-y-5 border-t pt-4 line-top">
                <div>
                  <label class="bx-field-label" for="create-payout-delay-days">到账时效（不填按默认 {{ DEFAULT_PAYOUT_DELAY_DAYS }} 天）</label>
                  <p class="-mt-1 mb-2 text-xs bx-faint">你确认完成后，过多久把钱结算给达人；期间可发起售后。</p>
                  <div class="flex items-center gap-2">
                    <input id="create-payout-delay-days" v-model="formData.payout_delay_days" type="number" min="0" max="30" step="1" class="bx-input" placeholder="天（0-30）" />
                    <span class="shrink-0 text-sm bx-muted">天</span>
                    <input id="create-payout-delay-hours" v-model="formData.payout_delay_hours" type="number" min="0" max="23" step="1" class="bx-input" placeholder="小时（0-23）" />
                    <span class="shrink-0 text-sm bx-muted">小时</span>
                  </div>
                  <div class="mt-2 flex flex-wrap gap-2">
                    <button v-for="shortcut in payoutDelayShortcuts" :key="shortcut.label" type="button" class="bx-chip" @click="applyPayoutDelayShortcut(shortcut)">
                      {{ shortcut.label }}
                    </button>
                  </div>
                </div>

                <!-- 结单必须上传截图：默认开启 -->
                <div class="toggle-row">
                  <div>
                    <p class="text-sm font-semibold">结单必须上传完成截图</p>
                    <p class="mt-0.5 text-xs leading-5 bx-muted">达人要先上传至少 1 张完成截图才能申请结单，方便你核对。</p>
                  </div>
                  <button
                    type="button"
                    class="switch"
                    role="switch"
                    :aria-checked="formData.require_delivery_image"
                    aria-label="结单必须上传完成截图"
                    @click="formData.require_delivery_image = !formData.require_delivery_image"
                  ><span /></button>
                </div>

                <!-- 炸单赔偿金：开关默认关，开启后填写金额（>0） -->
                <div>
                  <div class="toggle-row">
                    <div>
                      <p class="text-sm font-semibold">炸单赔偿金</p>
                      <p class="mt-0.5 text-xs leading-5 bx-muted">达人接单时冻结这笔钱，订单完结自动退还；炸单时你可在审核时要求扣除。</p>
                    </div>
                    <button
                      type="button"
                      class="switch"
                      role="switch"
                      :aria-checked="formData.compensation_enabled"
                      aria-label="炸单赔偿金"
                      @click="formData.compensation_enabled = !formData.compensation_enabled"
                    ><span /></button>
                  </div>
                  <div v-if="formData.compensation_enabled" class="mt-3">
                    <label class="bx-field-label" for="create-compensation">赔偿金额（元）</label>
                    <input id="create-compensation" v-model="formData.compensation_amount" type="number" min="0.01" step="0.01" class="bx-input" placeholder="例如：50" />
                  </div>
                </div>

                <!-- 逐单服务费由后台总开关控制（任何发布者一致） -->
                <div v-if="individualServiceFeeEnabled">
                  <div class="toggle-row">
                    <div>
                      <p class="text-sm font-semibold">本单服务费</p>
                      <p class="mt-0.5 text-xs leading-5 bx-muted">
                        从达人收入中扣除，不额外向你收费。<template v-if="globalServiceFeeRate > 0">默认 {{ globalServiceFeeRate }}%，可自定义或关闭。</template><template v-else>后台默认 0%，如需收取请填写费率。</template>
                      </p>
                    </div>
                    <button
                      type="button"
                      class="switch"
                      role="switch"
                      :aria-checked="formData.service_fee_enabled"
                      aria-label="本单服务费"
                      @click="formData.service_fee_enabled = !formData.service_fee_enabled"
                    ><span /></button>
                  </div>
                  <div v-if="formData.service_fee_enabled" class="mt-3">
                    <label class="bx-field-label" for="create-service-fee-rate">自定义费率（%，留空 = 按默认）</label>
                    <div class="flex flex-wrap items-center gap-2">
                      <input id="create-service-fee-rate" v-model="formData.service_fee_rate" type="number" min="0" max="100" step="0.1" class="bx-input max-w-[140px]" placeholder="例如：8" />
                      <button v-for="shortcut in serviceFeeShortcuts" :key="shortcut.label" type="button" class="bx-chip" @click="formData.service_fee_rate = shortcut.rate">
                        {{ shortcut.label }}
                      </button>
                    </div>
                    <p v-if="serviceFeePreview" class="mt-2 text-xs leading-5 bx-muted">
                      每人 {{ formatMoneyFixed(serviceFeePreview.price) }} · 服务费 {{ formatFeeRate(serviceFeePreview.ratePercent) }} -{{ formatMoneyFixed(serviceFeePreview.fee) }} · 达人实得 <span class="font-semibold accent-text">{{ formatMoneyFixed(serviceFeePreview.net) }}</span>
                    </p>
                  </div>
                </div>

                <div>
                  <label class="bx-field-label" for="create-notes">备注（可选）</label>
                  <textarea id="create-notes" v-model="formData.notes" rows="3" class="bx-input resize-none" placeholder="例如：希望晚上 8 点后开打，全程语音沟通。"></textarea>
                </div>
              </div>
            </section>
          </div>

          <!-- 费用与发布：桌面右侧吸顶，手机吸底（抬到底部 Tab 上方） -->
          <aside ref="createActionsBar" class="summary" :class="{ 'summary--boss': inBossShell }">
            <div class="summary-detail">
              <p class="bx-eyebrow">费用</p>
              <div class="mt-3 flex items-center justify-between text-sm">
                <span class="bx-muted">每人价格</span>
                <span class="bx-num">{{ unitPrice > 0 ? formatMoneyFixed(unitPrice) : '—' }} × {{ effectiveClaims }} 人</span>
              </div>
              <div v-if="talentNet != null" class="mt-2 flex items-center justify-between text-sm">
                <span class="bx-muted">达人实得（扣 {{ formatFeeRate(effectiveFeeRate) }} 服务费）</span>
                <span class="bx-num">{{ formatMoneyFixed(talentNet) }} / 人</span>
              </div>
              <div v-if="!isAdminPublisher && walletBalance != null" class="mt-2 flex items-center justify-between text-sm">
                <span class="bx-muted">账户余额</span>
                <span class="bx-num">{{ formatMoneyFixed(walletBalance) }}</span>
              </div>
            </div>

            <div v-if="!isAdminPublisher" class="summary-coupon">
              <CouponPicker :key="couponRevision" v-model="coupon" scope="CUSTOM" :total="escrowTotal" @ready="couponReady = $event" />
            </div>

            <div class="summary-total">
              <div class="min-w-0 flex-1">
                <p class="text-xs bx-faint">
                  {{ isAdminPublisher ? '订单金额（管理员发单不冻结余额）' : '实付托管' }}<template v-if="couponDiscount > 0"> · 已优惠 ¥{{ couponDiscount.toFixed(2) }}</template>
                </p>
                <p class="flex items-baseline gap-0.5"><span class="bx-price text-lg">¥</span><span class="bx-price text-3xl md:text-4xl">{{ payableTotal.toFixed(2) }}</span></p>
              </div>
              <div class="flex shrink-0 gap-2">
                <button v-if="createdOrderUploadFailed" type="button" class="bx-btn bx-btn-ghost" @click="router.push({ name: 'order-detail', params: { id: createdOrderId } })">查看已创建订单</button>
                <button v-else type="button" class="bx-btn bx-btn-ghost hidden md:inline-flex" :disabled="isSubmitting" @click="goBack">取消</button>
                <button type="button" class="bx-btn bx-btn-primary min-w-[128px]" :disabled="isSubmitting || !canPublish || createdOrderUploadFailed" @click="publishOrder">
                  {{ isSubmitting ? `${submitStage || '正在发布...'}` : (createdOrderUploadFailed ? '订单已创建' : getPublishButtonLabel(formData.service_type)) }}
                </button>
              </div>
            </div>

            <div v-if="balanceShortfall > 0" class="warn mt-3">
              <span>余额还差 {{ formatMoneyFixed(balanceShortfall) }}</span>
              <router-link :to="{ name: 'wallet', query: { recharge: '1', amount: Math.ceil(balanceShortfall) } }" class="bx-btn bx-btn-accent bx-btn-sm">去充值</router-link>
            </div>
            <p v-else-if="missingItems.length && !errorMessage && !successMessage" class="mt-2 text-xs bx-faint">还差：{{ missingItems.join('、') }}</p>
            <p v-if="errorMessage" class="alert mt-3" role="alert">{{ errorMessage }}</p>
            <p v-if="successMessage" class="ok mt-3" role="status">{{ successMessage }}</p>
            <p class="summary-detail mt-3 text-xs leading-5 bx-faint">
              {{ isAdminPublisher ? '发布后订单进入大厅，达人完成后由你审核。' : '发布即冻结托管金额；达人完成、你确认后才结算，无人接单时可取消退回。' }}
            </p>
          </aside>
        </div>

        <BottomSheet :open="gamePickerOpen" title="选择游戏" @close="gamePickerOpen = false">
          <input v-model="gameQuery" type="search" class="bx-input" placeholder="搜索游戏名" aria-label="搜索游戏名" />
          <ul class="mt-3 grid grid-cols-2 gap-2">
            <li v-for="game in filteredGames" :key="game.id">
              <button
                type="button"
                class="game-chip w-full"
                :class="{ 'game-chip--active': Number(formData.game_id) === Number(game.id), 'game-chip--plain': !gameIcon(game) }"
                @click="selectGame(game)"
              >
                <img v-if="gameIcon(game)" :src="gameIcon(game)" alt="" class="game-chip__icon" loading="lazy" />
                <span class="truncate">{{ game.name }}</span>
              </button>
            </li>
          </ul>
          <p v-if="!filteredGames.length" class="py-8 text-center text-sm bx-muted">没有找到「{{ gameQuery }}」</p>
        </BottomSheet>

        <BottomSheet :open="templateSheetOpen" title="订单模板" @close="templateSheetOpen = false">
          <p v-if="!templatesStore.hasTemplates" class="py-8 text-center text-sm bx-muted">暂无模板</p>
          <ul v-else>
            <li v-for="template in templatesStore.templates" :key="template.id" class="flex items-center justify-between gap-3 border-b py-3 line-top">
              <button type="button" class="min-w-0 truncate text-left text-sm font-semibold" @click="applyTemplate(template)">{{ template.name }}</button>
              <button type="button" class="shrink-0 text-xs danger-text" @click="removeTemplate(template)">删除</button>
            </li>
          </ul>
        </BottomSheet>

        <BottomSheet :open="saveTemplateOpen" title="保存为模板" @close="saveTemplateOpen = false">
          <p class="mb-3 text-xs bx-muted">保存游戏、标题、价格、接单人数等字段，图片不会保存。</p>
          <input v-model="templateName" class="bx-input" maxlength="50" placeholder="模板名称，例如：三角洲日常单" aria-label="模板名称" @keyup.enter="saveTemplate" />
          <p v-if="templateMessage" class="mt-2 text-xs danger-text">{{ templateMessage }}</p>
          <template #footer>
            <button type="button" class="bx-btn bx-btn-primary bx-btn-block" @click="saveTemplate">保存</button>
          </template>
        </BottomSheet>
      </template>

      <section v-else class="panel mx-auto max-w-2xl text-center md:mt-10">
        <!-- 无发单权限：不渲染表单，避免留下任何可用入口；给出申请或联系管理员路径 -->
        <p class="bx-eyebrow">自定义发单</p>
        <h1 class="bx-display mt-2 text-4xl">暂无发单权限</h1>
        <p class="mt-3 text-sm leading-6 bx-muted">
          当前账号还没有发单权限，暂时不能发布订单。管理员发单不受此限制；如果你需要发单，可按下方方式开通。
        </p>
        <div class="mt-6 flex flex-wrap items-center justify-center gap-3">
          <router-link
            v-if="publishApplyEnabled"
            :to="{ name: 'publish-permission' }"
            class="bx-btn bx-btn-primary"
          >申请发单权限</router-link>
          <p v-else class="warn !justify-center">未开启自助申请，请联系管理员开通发单权限。</p>
          <router-link :to="{ name: 'orders' }" class="bx-btn bx-btn-ghost">查看我的订单</router-link>
        </div>
      </section>
    </div>
  </div>
</template>

<style scoped>
/* 打手 / 管理员在工作台外壳里打开时根节点自带 .bx：只借用设计变量，不要整页底色和最小高度 */
.create-page.bx { min-height: 0; background: transparent; }

.create-grid { display: grid; gap: 12px; }
@media (min-width: 1024px) {
  .create-grid { grid-template-columns: minmax(0, 1fr) 360px; gap: 20px; align-items: start; }
}

.panel {
  padding: 20px;
  border-radius: 22px;
  background: var(--bx-surface);
  border: 1px solid var(--bx-line);
}
.panel--compact { padding: 14px 20px; }
.req { color: var(--bx-accent); }
.line-top { border-color: var(--bx-line); }
.accent-text { color: var(--bx-accent); }
.warn-text { color: var(--bx-busy); }
.danger-text { color: var(--bx-danger); }

.notice {
  padding: 12px 16px;
  border-radius: 16px;
  font-size: 13px;
  line-height: 1.6;
  color: var(--bx-ink-2);
  background: var(--bx-surface-2);
  border: 1px solid var(--bx-line);
}

.game-chip {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  max-width: 100%;
  min-height: 44px;
  padding: 0 14px 0 6px;
  border-radius: 14px;
  border: 1px solid var(--bx-line-strong);
  font-size: 14px;
  font-weight: 500;
  color: var(--bx-ink);
  transition: border-color 0.2s, background 0.2s;
}
.game-chip:hover { border-color: var(--bx-ink-3); }
.game-chip--active { border-color: var(--bx-accent); background: var(--bx-accent-soft); }
.game-chip--plain { padding: 0 14px; }
.game-chip--more { padding: 0 14px; gap: 6px; color: var(--bx-ink-2); border-style: dashed; }
.game-chip__icon { width: 32px; height: 32px; flex-shrink: 0; border-radius: 9px; object-fit: cover; }

.thumb {
  position: relative;
  width: 76px;
  height: 76px;
  overflow: hidden;
  border-radius: 14px;
  border: 1px solid var(--bx-line);
  background: var(--bx-surface-2);
}
.thumb--add {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 2px;
  cursor: pointer;
  color: var(--bx-ink-2);
  border: 1px dashed var(--bx-line-strong);
}
.thumb--add:hover { color: var(--bx-ink); border-color: var(--bx-ink-3); }
.thumb__remove {
  position: absolute;
  top: 4px;
  right: 4px;
  display: inline-flex;
  width: 22px;
  height: 22px;
  align-items: center;
  justify-content: center;
  border-radius: 999px;
  color: #fff;
  background: rgba(10, 10, 12, 0.6);
}

.price-input { position: relative; }
.price-input__unit {
  position: absolute;
  left: 16px;
  top: 50%;
  transform: translateY(-50%);
  font-weight: 600;
  color: var(--bx-ink-2);
  pointer-events: none;
}
.price-input .bx-input { padding-left: 34px; font-size: 18px; font-weight: 600; }

.stepper {
  display: flex;
  align-items: center;
  height: 48px;
  border-radius: 14px;
  border: 1px solid var(--bx-line-strong);
  background: var(--bx-surface-2);
}
.stepper button { width: 48px; height: 46px; flex-shrink: 0; font-size: 20px; color: var(--bx-ink-2); }
.stepper button:disabled { opacity: 0.3; }
.stepper__input {
  min-width: 0;
  flex: 1;
  height: 46px;
  text-align: center;
  font-size: 16px;
  font-weight: 600;
  background: transparent;
  color: var(--bx-ink);
  -moz-appearance: textfield;
}
.stepper__input::-webkit-outer-spin-button,
.stepper__input::-webkit-inner-spin-button { -webkit-appearance: none; margin: 0; }
.stepper--disabled { opacity: 0.6; }

.seg { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.seg__item {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
  padding: 12px 14px;
  border-radius: 14px;
  border: 1px solid var(--bx-line-strong);
  text-align: left;
  font-size: 14px;
  transition: border-color 0.2s, background 0.2s;
}
.seg__item--active { border-color: var(--bx-accent); background: var(--bx-accent-soft); }

.chev { color: var(--bx-ink-3); transition: transform 0.2s var(--bx-ease); }
.chev--open { transform: rotate(90deg); }

.toggle-row { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; }
.switch {
  position: relative;
  width: 46px;
  height: 28px;
  flex-shrink: 0;
  border-radius: 999px;
  background: var(--bx-line-strong);
  transition: background 0.2s;
}
.switch span {
  position: absolute;
  top: 3px;
  left: 3px;
  width: 22px;
  height: 22px;
  border-radius: 999px;
  background: #fff;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.25);
  transition: transform 0.2s var(--bx-ease);
}
.switch[aria-checked='true'] { background: var(--bx-accent); }
.switch[aria-checked='true'] span { transform: translateX(18px); }

.summary {
  position: sticky;
  z-index: 30;
  /* 手机：吸底并抬到底部 Tab 上方（工作台 Tab 56px；老板端 Tab 约 64px） */
  bottom: calc(56px + env(safe-area-inset-bottom));
  margin: 0 -16px;
  padding: 12px 16px;
  background: var(--bx-glass);
  backdrop-filter: blur(18px);
  -webkit-backdrop-filter: blur(18px);
  border-top: 1px solid var(--bx-line);
}
.summary--boss { bottom: calc(64px + env(safe-area-inset-bottom)); }
.summary-total { display: flex; align-items: center; gap: 12px; }
.summary-coupon { margin-bottom: 8px; }
@media (min-width: 1024px) {
  .summary-coupon { margin: 12px 0 0; }
}
.summary-detail { display: none; }
@media (min-width: 768px) {
  .summary { bottom: 16px; margin: 0; padding: 20px; border-radius: 22px; border: 1px solid var(--bx-line); }
  .summary--boss { bottom: 16px; }
}
@media (min-width: 1024px) {
  .summary { top: 88px; bottom: auto; background: var(--bx-surface); backdrop-filter: none; -webkit-backdrop-filter: none; }
  .summary-detail { display: block; }
  .summary-total { flex-wrap: wrap; margin-top: 16px; padding-top: 16px; border-top: 1px solid var(--bx-line); }
  .summary-total > div:last-child { width: 100%; }
  .summary-total > div:last-child .bx-btn { flex: 1; }
}

.warn {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 12px;
  border-radius: 14px;
  font-size: 13px;
  color: var(--bx-accent);
  background: var(--bx-accent-soft);
}
.alert {
  padding: 10px 12px;
  border-radius: 14px;
  font-size: 13px;
  line-height: 1.5;
  color: var(--bx-danger);
  background: var(--bx-accent-soft);
}
.ok {
  padding: 10px 12px;
  border-radius: 14px;
  font-size: 13px;
  color: var(--bx-ok);
  background: var(--bx-ok-soft);
}
</style>
