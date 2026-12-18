import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { setImmediate as settle } from 'node:timers/promises'
import { compileScript, compileTemplate, parse } from '@vue/compiler-sfc'
import { createRenderer, h, nextTick, reactive, ssrContextKey } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import AdminModeration from '../../components/admin/AdminModeration.vue'
import BossBoostersView from '../boss/BossBoostersView.vue'
import BoosterCard from '../../components/boss/BoosterCard.vue'

const fixture = vi.hoisted(() => ({
  route: { query: {} },
  router: { replace: vi.fn() },
  api: { get: vi.fn(), patch: vi.fn(), delete: vi.fn() },
  boss: { boosters: vi.fn(), categories: vi.fn(), product: vi.fn() },
  confirm: vi.fn(), prompt: vi.fn(),
}))
vi.mock('vue-router', () => ({ useRoute: () => fixture.route, useRouter: () => fixture.router }))
vi.mock('@/utils/api', () => ({ default: fixture.api }))
vi.mock('@/api/boss', async importOriginal => ({ ...await importOriginal(), bossApi: fixture.boss }))
vi.mock('@/components/boss/BxIcon.vue', () => ({ default: { render: () => null } }))

const apps = []
function deferred() {
  let resolve, reject
  const promise = new Promise((yes, no) => { resolve = yes; reject = no })
  return { promise, resolve, reject }
}

function open(component) {
  const renderer = createRenderer({ createComment: () => ({}), insert() {}, remove() {} })
  const app = renderer.createApp({ ...component, render: () => null })
  app.provide(ssrContextKey, {})
  app.mount({})
  apps.push(app)
  return { view: app._instance.setupState, unmount: () => app.unmount() }
}

// Reuse actual script setup and compile the real template, as in SignedImage.test.js.
function templateComponent(component, path) {
  const descriptor = parse(readFileSync(new URL(path, import.meta.url), 'utf8'), { filename: path }).descriptor
  const bindings = compileScript(descriptor, { id: 'booster-review-test' }).bindings
  const compiled = compileTemplate({ source: descriptor.template.content, filename: path, id: 'booster-review-test', compilerOptions: { bindingMetadata: bindings } })
  expect(compiled.errors).toEqual([])
  const code = compiled.code.replace(/^import \{ ([^}]+) \} from "vue"\n/m, (_match, imports) => {
    const mappings = imports.split(', ').map(part => { const [name, alias] = part.split(' as '); return alias ? `${name}: ${alias}` : name })
    return `const { ${mappings.join(', ')} } = Vue\n`
  }).replace('export function render', 'function render')
  return { ...component, render: new Function('Vue', `${code}; return render`)(createRequire(import.meta.url)('vue')) }
}

function mountTemplate(component, props = {}) {
  const all = []
  const ownerDocument = { querySelectorAll: () => all.filter(node => node.type === 'audio' && node.props['data-booster-voice'] !== undefined) }
  function node(type, text = '') {
    const value = { type, text, children: [], parent: null, props: {}, ownerDocument, paused: true, load: vi.fn(), pause: vi.fn(), addEventListener(name, handler) { this.props[`native:${name}`] = handler }, removeEventListener(name) { delete this.props[`native:${name}`] } }
    value.pause.mockImplementation(() => { value.paused = true })
    all.push(value)
    return value
  }
  const renderer = createRenderer({
    createElement: type => node(type), createText: text => node('#text', text), createComment: text => node('#comment', text),
    insert(value, parent, anchor = null) {
      if (value.parent) value.parent.children.splice(value.parent.children.indexOf(value), 1)
      const index = anchor ? parent.children.indexOf(anchor) : -1
      if (index < 0) parent.children.push(value); else parent.children.splice(index, 0, value)
      value.parent = parent
    },
    remove(value) { if (value.parent) value.parent.children.splice(value.parent.children.indexOf(value), 1); value.parent = null },
    setText(value, text) { value.text = text }, setElementText(value, text) { value.text = text; value.children = [] },
    parentNode: value => value.parent, nextSibling: value => value.parent?.children[value.parent.children.indexOf(value) + 1] || null,
    patchProp(value, key, previous, next) { value.props[key] = next },
  })
  const app = renderer.createApp(component, props)
  app.component('router-link', { props: ['to'], setup(_props, { slots }) { return () => h('a', slots.default?.()) } })
  app.provide(ssrContextKey, {})
  const root = node('root')
  app.mount(root)
  apps.push(app)
  return { root, all, view: app._instance.setupState, unmount: () => app.unmount() }
}
function descendants(value) { return [value, ...value.children.flatMap(descendants)] }
function textOf(value) { return value.text + value.children.map(textOf).join('') }
function event(value, name) { return value.props[`native:${name}`] || value.props[`on${name[0].toUpperCase()}${name.slice(1)}`] }

const booster = () => ({ id: 9, username: '测试达人', bio: '简介', voice_url: '/uploads/voices/9/original.mp3?signature=old', voice_duration_seconds: 8, heroes: ['李白'], rank_tags: ['王者'], regular_hours: [{ weekday: 6, start: '23:00', end: '02:00' }], profile_hidden: false })
async function openModeration() {
  const result = open(AdminModeration)
  await settle()
  result.view.tab = 'boosters'
  await settle()
  result.view.reasons[9] = '  违规内容  '
  result.view.confirmations[9] = true
  return result
}

beforeEach(() => {
  vi.resetAllMocks()
  fixture.route = reactive({ query: {} })
  fixture.router.replace.mockImplementation(({ query }) => {
    fixture.route.query = Object.fromEntries(Object.entries(query).filter(([, value]) => value !== undefined))
    return Promise.resolve()
  })
  fixture.boss.boosters.mockResolvedValue({ items: [], total: 0, pages: 1 })
  fixture.boss.categories.mockResolvedValue([])
  fixture.boss.product.mockResolvedValue({ title: '服务' })
  fixture.api.get.mockImplementation(path => Promise.resolve({ data: { items: path.endsWith('/boosters') ? [booster()] : [], total: path.endsWith('/boosters') ? 1 : 0 } }))
  fixture.api.patch.mockResolvedValue({ data: {} })
  fixture.api.delete.mockResolvedValue({ data: { id: 9, voice_url: null } })
  fixture.confirm.mockReturnValue(true)
  fixture.prompt.mockReturnValue('  违规内容  ')
  vi.stubGlobal('window', { confirm: fixture.confirm, prompt: fixture.prompt })
})
afterEach(() => { apps.splice(0).forEach(app => { if (app._instance) app.unmount() }); vi.unstubAllGlobals() })

describe('booster discovery structured filters', () => {
  it('restores exact tags and explicit false filters from URL and passes actual booleans to the API', async () => {
    fixture.route.query = { hero: '李白', rank_tag: '王者', has_voice: 'false', available_now: 'false', status: 'AVAILABLE', level: 'ACE', category: '3', product: '7', q: '9' }
    const { view } = open(BossBoostersView)
    await settle()
    expect(view.hasVoice).toBe('false')
    expect(fixture.boss.boosters).toHaveBeenCalledWith(expect.objectContaining({ hero: '李白', rank_tag: '王者', has_voice: false, available_now: false, category_id: 3, product_id: '7', work_status: 'AVAILABLE', level: 'ACE', q: '9', page: 1 }))
  })
  it('writes trimmed structured filters and false to URL, reloads first page and clears all constraints', async () => {
    const { view } = open(BossBoostersView)
    await settle()
    view.hero = ' 李白 '
    view.rankTag = ' 王者 '
    view.hasVoice = 'false'
    view.availableNow = 'true'
    view.q = '  9  '
    await view.search()
    await settle()
    expect(fixture.router.replace).toHaveBeenLastCalledWith(expect.objectContaining({ query: expect.objectContaining({ hero: '李白', rank_tag: '王者', has_voice: 'false', available_now: 'true', q: '9' }) }))
    expect(fixture.boss.boosters).toHaveBeenLastCalledWith(expect.objectContaining({ hero: '李白', has_voice: false, available_now: true, page: 1 }))
    await view.clearFilters()
    await settle()
    expect(view.hero).toBe('')
    expect(view.hasVoice).toBe('')
    expect(fixture.boss.boosters).toHaveBeenLastCalledWith(expect.objectContaining({ hero: undefined, has_voice: undefined, available_now: undefined, category_id: null, product_id: '', q: '', page: 1 }))
  })
  it('keeps filters when appending a page and rejects a stale append after URL changes', async () => {
    fixture.route.query = { hero: '李白' }
    fixture.boss.boosters.mockResolvedValueOnce({ items: [{ id: 1 }], total: 3, pages: 2 })
    const old = deferred()
    const { view } = open(BossBoostersView)
    await settle()
    fixture.boss.boosters.mockReturnValueOnce(old.promise).mockResolvedValueOnce({ items: [{ id: 3 }], total: 1, pages: 1 })
    const pending = view.load(false)
    expect(fixture.boss.boosters).toHaveBeenLastCalledWith(expect.objectContaining({ hero: '李白', page: 2 }))
    fixture.route.query = { hero: '露娜' }
    await settle()
    old.resolve({ items: [{ id: 2 }], total: 3, pages: 2 })
    await pending
    expect(view.boosters).toEqual([{ id: 3 }])
    expect(view.page).toBe(1)
    expect(view.moreBusy).toBe(false)
  })
  it('does not let an old rejected request end the new filter load or inject an error', async () => {
    const old = deferred(), latest = deferred()
    fixture.boss.boosters.mockReturnValueOnce(old.promise).mockReturnValueOnce(latest.promise)
    const { view } = open(BossBoostersView)
    fixture.route.query = { has_voice: 'true' }
    await nextTick()
    old.reject(new Error('old failure'))
    await settle()
    expect(view.loading).toBe(true)
    expect(view.listError).toBe('')
    latest.resolve({ items: [{ id: 3 }], total: 1, pages: 1 })
    await settle()
    expect(view.loading).toBe(false)
    expect(view.boosters).toEqual([{ id: 3 }])
  })
  it('rejects overlong search and tags and ignores malformed boolean/array URL values', async () => {
    fixture.route.query = { hero: ['李白', '露娜'], has_voice: 'yes', available_now: '0' }
    const { view } = open(BossBoostersView)
    await settle()
    expect(fixture.boss.boosters).toHaveBeenLastCalledWith(expect.objectContaining({ hero: undefined, has_voice: undefined, available_now: undefined }))
    view.q = 'q'.repeat(51)
    await view.search()
    expect(view.listError).toContain('50字')
    view.q = ''
    view.hero = '字'.repeat(41)
    await view.search()
    expect(view.listError).toContain('40字')
    expect(fixture.router.replace).not.toHaveBeenCalled()
  })
  it('ignores list, category and product label responses after unmount', async () => {
    const list = deferred(), category = deferred(), product = deferred()
    fixture.route.query = { product: '7' }
    fixture.boss.boosters.mockReturnValue(list.promise)
    fixture.boss.categories.mockReturnValue(category.promise)
    fixture.boss.product.mockReturnValue(product.promise)
    const { view, unmount } = open(BossBoostersView)
    unmount()
    list.resolve({ items: [{ id: 1 }], total: 1, pages: 1 })
    category.resolve([{ id: 2 }])
    product.resolve({ title: 'late' })
    await settle()
    expect(view.boosters).toEqual([])
    expect(view.categories).toEqual([])
    expect(view.productTitle).toBe('')
  })
})

describe('admin booster moderation', () => {
  it('deletes only the reviewed voice with its expected URL and a trimmed reason, then reloads', async () => {
    const { view } = await openModeration()
    await view.removeVoice(view.items[0])
    expect(fixture.confirm).not.toHaveBeenCalled()
    expect(fixture.api.delete).toHaveBeenCalledWith('/admin/moderation/boosters/9/voice', { data: { reason: '违规内容', expected_voice_url: booster().voice_url } })
    expect(fixture.api.patch).not.toHaveBeenCalled()
    expect(fixture.api.get).toHaveBeenLastCalledWith('/admin/moderation/boosters', expect.objectContaining({ params: expect.objectContaining({ page: 1 }) }))
  })
  it.each(['heroes', 'rank_tags', 'regular_hours'])('clears only the %s group and preserves profile visibility', async field => {
    const { view } = await openModeration()
    await view.clearDetails(view.items[0], field)
    expect(fixture.api.patch).toHaveBeenCalledWith('/admin/moderation/boosters/9/details', { [field]: [], reason: '违规内容' })
    expect(fixture.api.delete).not.toHaveBeenCalled()
  })
  it('keeps the voice after a failure, releases action lock and permits a deliberate retry', async () => {
    const { view } = await openModeration()
    fixture.api.delete.mockRejectedValueOnce(new Error('delete failed'))
    const entry = view.items[0]
    await view.removeVoice(entry)
    expect(view.error).toBe('delete failed')
    expect(view.items[0].voice_url).toBe(entry.voice_url)
    expect(view.rowBusy(entry)).toBe(false)
    await view.removeVoice(entry)
    expect(fixture.api.delete).toHaveBeenCalledTimes(2)
    expect(view.error).toBe('')
  })
  it('does not automatically retry a stale voice conflict and submits the newly refreshed voice only after confirmation', async () => {
    const { view } = await openModeration()
    fixture.api.delete.mockRejectedValueOnce({ message: '语音已更新，请刷新后重试' })
    await view.removeVoice(view.items[0])
    expect(fixture.api.delete).toHaveBeenCalledOnce()
    expect(view.error).toContain('语音已更新')
    const updated = { ...booster(), voice_url: '/uploads/voices/9/new.mp3?signature=fresh' }
    fixture.api.get.mockResolvedValueOnce({ data: { items: [updated], total: 1 } })
    await view.retryVoice()
    view.confirmations[9] = true
    await view.removeVoice(view.items[0])
    expect(fixture.api.delete).toHaveBeenLastCalledWith('/admin/moderation/boosters/9/voice', { data: { reason: '违规内容', expected_voice_url: updated.voice_url } })
    expect(fixture.confirm).not.toHaveBeenCalled()
  })
  it('does not duplicate an in-flight deletion and ignores its late error after switching tab', async () => {
    const { view } = await openModeration()
    const pending = deferred()
    fixture.api.delete.mockReturnValue(pending.promise)
    const entry = view.items[0]
    const removal = view.removeVoice(entry)
    await view.removeVoice(entry)
    expect(fixture.api.delete).toHaveBeenCalledOnce()
    view.tab = 'reviews'
    await settle()
    pending.reject(new Error('stale delete failure'))
    await removal
    expect(view.error).toBe('')
    expect(fixture.api.get).toHaveBeenLastCalledWith('/admin/moderation/reviews', expect.anything())
  })
  it('requires explicit confirmation and a valid reason for destructive actions', async () => {
    const { view } = await openModeration()
    view.confirmations[9] = false
    await view.removeVoice(view.items[0])
    view.confirmations[9] = true
    view.reasons[9] = ' '
    await view.clearDetails(view.items[0], 'heroes')
    view.reasons[9] = 'x'.repeat(501)
    await view.removeVoice(view.items[0])
    expect(view.error).toContain('500字')
    expect(fixture.api.delete).not.toHaveBeenCalled()
    expect(fixture.api.patch).not.toHaveBeenCalled()
  })
  it('renders structured data and a non-preloading preview; refreshing an expired URL fetches a new address', async () => {
    const component = templateComponent(AdminModeration, '../../components/admin/AdminModeration.vue')
    const { root, view } = mountTemplate(component)
    await settle()
    view.tab = 'boosters'
    await settle()
    const audio = descendants(root).find(value => value.type === 'audio')
    expect(audio.props.preload).toBe('none')
    expect(textOf(root)).toContain('李白')
    expect(textOf(root)).toContain('王者')
    expect(textOf(root)).toContain('周日 23:00–次日 02:00')
    event(audio, 'error')()
    await nextTick()
    const refresh = descendants(root).find(value => value.type === 'button' && textOf(value) === '刷新播放地址')
    expect(refresh).toBeTruthy()
    const fresh = { ...booster(), voice_url: '/uploads/voices/9/original.mp3?signature=fresh' }
    fixture.api.get.mockResolvedValueOnce({ data: { items: [fresh], total: 1 } })
    await event(refresh, 'click')()
    await settle()
    expect(descendants(root).find(value => value.type === 'audio').props.src).toBe(fresh.voice_url)
    expect(view.voiceErrors.size).toBe(0)
    expect(audio.load).not.toHaveBeenCalled()
    expect(fixture.api.patch).not.toHaveBeenCalled()
    expect(fixture.api.delete).not.toHaveBeenCalled()
  })
  it('does not let a stale booster list replace a newer review page', async () => {
    const { view } = await openModeration()
    const old = deferred()
    fixture.api.get.mockReturnValueOnce(old.promise).mockResolvedValueOnce({ data: { items: [{ id: 14, content: '最新评价' }], total: 1 } })
    const pending = view.load(2)
    view.tab = 'reviews'
    await settle()
    old.resolve({ data: { items: [booster()], total: 30 } })
    await pending
    expect(view.items).toEqual([{ id: 14, content: '最新评价' }])
    expect(view.page).toBe(1)
    expect(view.busy).toBe(false)
  })
  it('does not apply pending deletion results after unmount', async () => {
    const { view, unmount } = await openModeration()
    const removal = deferred()
    fixture.api.delete.mockReturnValueOnce(removal.promise)
    const pending = view.removeVoice(view.items[0])
    const reads = fixture.api.get.mock.calls.length
    unmount()
    removal.resolve({ data: { id: 9 } })
    await pending
    expect(fixture.api.get).toHaveBeenCalledTimes(reads)
    expect(view.error).toBe('')
  })
  it('does not populate a pending booster list after unmount', async () => {
    const { view, unmount } = await openModeration()
    const late = deferred()
    fixture.api.get.mockReturnValueOnce(late.promise)
    const pending = view.load(2)
    unmount()
    late.resolve({ data: { items: [booster()], total: 30 } })
    await pending
    expect(view.items).toEqual([])
    expect(view.page).toBe(1)
  })
})

describe('booster card voice preview', () => {
  it('keeps the player outside navigation, disables preloading, pauses other players and retries playback errors', async () => {
    const component = templateComponent(BoosterCard, '../../components/boss/BoosterCard.vue')
    const props = reactive({ booster: { ...booster(), booster_level: 'NORMAL', work_status: 'AVAILABLE', services: [], completed_orders: 0 } })
    const { root, all, view, unmount } = mountTemplate(component, props)
    const audio = descendants(root).find(value => value.type === 'audio')
    expect(audio.props.preload).toBe('none')
    expect(audio.props.src).toBe(booster().voice_url)
    let ancestor = audio.parent
    while (ancestor) { expect(ancestor.type).not.toBe('a'); ancestor = ancestor.parent }
    const other = { type: 'audio', props: { 'data-booster-voice': '' }, paused: false, pause: vi.fn() }
    all.push(other)
    event(audio, 'play')({ currentTarget: audio })
    expect(other.pause).toHaveBeenCalledOnce()
    expect(audio.pause).not.toHaveBeenCalled()
    event(audio, 'error')()
    await nextTick()
    expect(textOf(root)).toContain('语音暂时无法播放')
    const retry = descendants(root).find(value => value.type === 'button' && textOf(value) === '重试')
    event(retry, 'click')()
    expect(audio.load).toHaveBeenCalledOnce()
    expect(view.voiceFailed).toBe(false)
    unmount()
    expect(audio.pause).toHaveBeenCalledOnce()
  })
  it('clears an old URL failure when the card receives a new voice and omits absent audio', async () => {
    const component = templateComponent(BoosterCard, '../../components/boss/BoosterCard.vue')
    const props = reactive({ booster: { ...booster(), booster_level: 'NORMAL', work_status: 'AVAILABLE', services: [], completed_orders: 0 } })
    const { root, view } = mountTemplate(component, props)
    event(descendants(root).find(value => value.type === 'audio'), 'error')()
    await nextTick()
    props.booster.voice_url = '/uploads/voices/9/new.mp3'
    await nextTick()
    expect(view.voiceFailed).toBe(false)
    expect(descendants(root).find(value => value.type === 'audio').props.src).toBe('/uploads/voices/9/new.mp3')
    props.booster.voice_url = null
    await nextTick()
    expect(descendants(root).some(value => value.type === 'audio')).toBe(false)
  })
  it('truncates card hero/rank tags beyond five and renders the overflow counter', () => {
    const component = templateComponent(BoosterCard, '../../components/boss/BoosterCard.vue')
    const props = reactive({
      booster: {
        ...booster(),
        booster_level: 'ACE',
        work_status: 'AVAILABLE',
        heroes: ['李白', '露娜', '镜', '澜'],
        rank_tags: ['王者', '荣耀', '巅峰赛'],
        services: [],
        completed_orders: 12,
      },
    })
    const { root } = mountTemplate(component, props)
    const renderedText = textOf(root)
    expect(renderedText).toContain('李白')
    expect(renderedText).toContain('王者')
    expect(renderedText).toContain('+2')
    expect(renderedText).not.toContain('巅峰赛')
  })
})
