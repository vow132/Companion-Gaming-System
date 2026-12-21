import { readFileSync } from 'node:fs'
import { compileScript, compileTemplate, parse } from '@vue/compiler-sfc'
import * as Vue from 'vue'
import { createRenderer, nextTick, reactive, ssrContextKey } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const fixture = vi.hoisted(() => ({ auth: null, orders: null, api: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() } }))
vi.mock('@/stores/auth', () => ({ useAuthStore: () => fixture.auth }))
vi.mock('@/stores/orders', () => ({ useOrdersStore: () => fixture.orders }))
vi.mock('@/stores/chat', () => ({ useChatStore: () => ({ startConversation: vi.fn() }) }))
vi.mock('@/stores/serviceFee', () => ({ useServiceFeeStore: () => ({ fetchSettings: async () => ({ success: true, data: { service_fee_rate: 0 } }) }) }))
vi.mock('@/utils/api', () => ({ default: fixture.api }))
vi.mock('vue-router', () => ({ useRouter: () => ({ push: vi.fn() }) }))
vi.mock('@/components/Lightbox.vue', () => ({ default: { render: () => null } }))

import AdminDispatchDetail from '../AdminDispatchDetail.vue'

const order = { id: 12, user_id: 4, game_name: '测试游戏', title: '测试订单', status: 'PENDING', claim_status: 'OPEN',
  price: '100', max_claims: 1, claimed_count: 0, attachments: [], notes: '', current_rank: 'A', target_rank: 'B' }
const apps = []

// Compile the shipped client template; the custom host keeps the role UI test
// independent of browser-only globals while preserving actual Vue v-if branches.
function mount(role, isAdmin = true) {
  fixture.auth = reactive({ user: { id: 1, role: isAdmin ? 'ADMIN' : 'USER', admin_role: role }, isAdmin })
  const source = readFileSync(new URL('../AdminDispatchDetail.vue', import.meta.url), 'utf8')
  const { descriptor } = parse(source)
  const script = compileScript(descriptor, { id: 'dispatch-permissions' })
  const compiled = compileTemplate({ source: descriptor.template.content, filename: 'AdminDispatchDetail.vue', id: 'dispatch-permissions',
    compilerOptions: { bindingMetadata: script.bindings } })
  expect(compiled.errors).toEqual([])
  const code = compiled.code.replace(/import \{([^}]+)\} from "vue"/g, (_, bindings) => `const {${bindings.replace(/\bas\b/g, ':')}} = Vue`)
    .replace('export function render', 'function render')
  const component = { ...AdminDispatchDetail, render: new Function('Vue', `${code}; return render`)(Vue) }
  const node = (type, text = '') => ({ type, text, children: [], props: {}, value: '', options: [],
    tagName: type.toUpperCase(), getRootNode: () => null, addEventListener() {}, removeEventListener() {}, setAttribute() {}, removeAttribute() {},
    style: { setProperty() {} }, classList: { add() {}, remove() {} } })
  const root = node('root')
  const body = node('body')
  const renderer = createRenderer({
    createElement: node, createText: text => node('text', text), createComment: text => node('comment', text),
    setText: (target, text) => { target.text = text },
    setElementText: (target, text) => { target.text = text; target.children = [] },
    patchProp: (target, key, previous, value) => { target.props[key] = value },
    insert(target, parent, anchor) {
      if (target.parent) target.parent.children = target.parent.children.filter(child => child !== target)
      target.parent = parent
      const index = parent.children.indexOf(anchor)
      if (index < 0) parent.children.push(target)
      else parent.children.splice(index, 0, target)
    },
    remove(target) { if (target.parent) target.parent.children = target.parent.children.filter(child => child !== target) },
    parentNode: target => target.parent,
    nextSibling: target => target.parent?.children[target.parent.children.indexOf(target) + 1] || null,
    querySelector: selector => selector === 'body' ? body : null,
  })
  const app = renderer.createApp(component, { id: 12 })
  app.provide(ssrContextKey, {})
  app.mount(root)
  apps.push(app)
  const walk = (target, result = []) => { result.push(target); target.children.forEach(child => walk(child, result)); return result }
  return { view: app._instance.setupState, nodes: () => [...walk(root), ...walk(body)] }
}

beforeEach(() => {
  fixture.orders = reactive({ claims: [], claimsLoading: false,
    fetchOrder: vi.fn().mockResolvedValue({ success: true, data: { ...order } }),
    fetchClaims: vi.fn().mockResolvedValue({ success: true, data: [] }),
    editOrder: vi.fn().mockResolvedValue({ success: true, data: { ...order } }),
  })
  for (const call of Object.values(fixture.api)) call.mockReset()
  vi.stubGlobal('document', { addEventListener: vi.fn(), removeEventListener: vi.fn(),
    getElementById: () => ({ scrollIntoView: vi.fn() }), body: { style: {} } })
  vi.stubGlobal('Document', class {})
  vi.stubGlobal('ShadowRoot', class {})
})
afterEach(() => { apps.splice(0).forEach(app => app.unmount()); vi.unstubAllGlobals() })

describe('admin dispatch editing permissions', () => {
  it.each(['SUPPORT', 'OPERATOR', undefined])('keeps %s on read-only order details and claim navigation', async role => {
    const { view, nodes } = mount(role)
    await vi.waitFor(() => expect(view.loading).toBe(false))
    expect(view.canEditOrder).toBe(false)
    expect(view.primaryActionLabel).toBe('查看接单名单')
    expect(nodes().some(node => node.type === 'button' && node.text === '编辑订单')).toBe(false)
    view.openEditPanel()
    expect(view.editPanel).toBeNull()
    await view.openPrimaryAction()
    expect(view.detailTab).toBe('claims')
    view.editPanel = { submitting: false, removingIndex: -1 }
    await view.submitEdit()
    await view.removeEditAttachment(0)
    expect(fixture.orders.editOrder).not.toHaveBeenCalled()
    expect(fixture.api.delete).not.toHaveBeenCalled()
  })

  it.each(['SUPER_ADMIN', 'FINANCE'])('allows %s to open the actual editor and submit a pending order', async role => {
    const { view, nodes } = mount(role)
    await vi.waitFor(() => expect(view.loading).toBe(false))
    expect(view.canEditOrder).toBe(true)
    expect(view.primaryActionLabel).toBe('编辑订单')
    expect(nodes().some(node => node.type === 'button' && node.text === '编辑订单')).toBe(true)
    await view.openPrimaryAction()
    await nextTick()
    expect(nodes().some(node => node.props.id === 'edit-title')).toBe(true)
    view.editPanel.price = '150'
    await view.submitEdit()
    expect(fixture.orders.editOrder).toHaveBeenCalledWith(12, expect.objectContaining({ price: 150 }))
    expect(view.editPanel).toBeNull()
  })

  it('hides a stale editor immediately when the admin loses the financial role', async () => {
    const { view, nodes } = mount('SUPER_ADMIN')
    await vi.waitFor(() => expect(view.loading).toBe(false))
    view.openEditPanel()
    await nextTick()
    expect(nodes().some(node => node.props.id === 'edit-title')).toBe(true)
    fixture.auth.user.admin_role = 'SUPPORT'
    await nextTick()
    expect(nodes().some(node => node.props.id === 'edit-title')).toBe(false)
    await view.submitEdit()
    expect(fixture.orders.editOrder).not.toHaveBeenCalled()
  })

  it('does not grant a non-admin editing rights from an incidental admin_role field', async () => {
    const { view } = mount('FINANCE', false)
    await vi.waitFor(() => expect(view.loading).toBe(false))
    expect(view.canEditOrder).toBe(false)
    view.openEditPanel()
    expect(view.editPanel).toBeNull()
  })
})
