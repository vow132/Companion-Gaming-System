import { readFileSync } from 'node:fs'
import { compileScript, compileTemplate, parse } from '@vue/compiler-sfc'
import * as Vue from 'vue'
import { createRenderer, nextTick, reactive, ref, ssrContextKey } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'

import AdminAfterSalesPanel from '../AdminAfterSalesPanel.vue'
import { useAdminAfterSales } from '../../../composables/admin/useAdminAfterSales'

const REFUND_PERMISSION_DETAIL = '售后退款划账仅限财务或超级管理员处理'
const apps = []

function mountPanel(initialRole) {
  const role = ref(initialRole)
  const item = { id: 8, order_id: 5, status: 'PENDING', amount: '100.00', reason: '服务未完成', created_at: '2026-12-21' }
  const context = reactive({
    // A stale broad flag must never give SUPPORT the refund action.
    canManageFunds: true,
    afterSalesStore: { adminAfterSales: [item], adminAfterSalesLoading: false, submitting: false, adminAfterSalesPagination: { pages: 1 } },
    afterSaleOrderId: '', afterSaleSearch: '', afterSaleStatus: 'PENDING', afterSaleReasonDetail: null,
    AFTER_SALE_STATUS_OPTIONS: [{ value: 'PENDING', label: '待处理' }],
    afterSaleOrderLabel: () => ({ id: 5, title: '陪玩订单' }), getAfterSaleStatusTagClass: () => '',
    getAfterSaleStatusLabel: () => '待处理', afterSaleBossName: () => '老板', afterSaleBoosterName: () => '打手',
    formatDateTime: value => value, formatPrice: value => value, afterSaleImageList: () => [],
    fetchAfterSales: vi.fn(), openAfterSaleLightbox: vi.fn(), openAfterSaleApproveModal: vi.fn(),
    openAfterSaleRejectModal: vi.fn(), openAfterSaleCloseModal: vi.fn(),
  })
  const filename = new URL('../AdminAfterSalesPanel.vue', import.meta.url)
  const { descriptor } = parse(readFileSync(filename, 'utf8'))
  const script = compileScript(descriptor, { id: 'after-sale-permissions' })
  const compiled = compileTemplate({ source: descriptor.template.content, filename: filename.pathname, id: 'after-sale-permissions',
    compilerOptions: { bindingMetadata: script.bindings } })
  expect(compiled.errors).toEqual([])
  const code = compiled.code.replace(/import \{([^}]+)\} from "vue"/g, (_, bindings) => `const {${bindings.replace(/\bas\b/g, ':')}} = Vue`)
    .replace('export function render', 'function render')
  const component = { ...AdminAfterSalesPanel, render: new Function('Vue', `${code}; return render`)(Vue) }
  const node = (type, text = '') => ({ type, text, children: [], props: {}, tagName: type.toUpperCase(), value: '', options: [],
    addEventListener() {}, removeEventListener() {}, setAttribute() {}, removeAttribute() {} })
  const root = node('root')
  const renderer = createRenderer({
    createElement: node, createText: text => node('text', text), createComment: text => node('comment', text),
    setText: (target, text) => { target.text = text }, setElementText: (target, text) => { target.text = text; target.children = [] },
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
  })
  const app = renderer.createApp(component)
  app.provide('admin-panel-context', context)
  app.provide('admin-current-role', role)
  app.provide(ssrContextKey, {})
  app.mount(root)
  apps.push(app)
  const walk = (target, result = []) => { result.push(target); target.children.forEach(child => walk(child, result)); return result }
  const nodes = () => walk(root)
  return { role, context, item, nodes, buttons: () => nodes().filter(target => target.type === 'button'),
    text: () => nodes().filter(target => target.type !== 'comment').map(target => target.text).join(' ') }
}

function controller(role) {
  const context = { authStore: reactive({ isAdmin: true, user: { role: 'ADMIN', admin_role: role } }),
    afterSalesStore: { reviewAfterSale: vi.fn().mockResolvedValue({ success: true }), fetchAdminAfterSales: vi.fn(), adminAfterSalesPagination: { page: 1 } },
    modal: ref(null), message: ref(null), orderLightbox: ref(null) }
  return { context, actions: useAdminAfterSales(context) }
}

afterEach(() => apps.splice(0).forEach(app => app.unmount()))

describe('after-sale refund permissions', () => {
  it('keeps SUPPORT refund-free while allowing reject and close', () => {
    const panel = mountPanel('SUPPORT')
    expect(panel.buttons().some(button => button.text.includes('售后成功'))).toBe(false)
    expect(panel.text()).toContain(REFUND_PERMISSION_DETAIL)
    for (const [label, call] of [['驳回', 'openAfterSaleRejectModal'], ['取消售后', 'openAfterSaleCloseModal']]) {
      const button = panel.buttons().find(button => button.text.trim() === label)
      expect(button).toBeDefined()
      button.props.onClick()
      expect(panel.context[call]).toHaveBeenCalledWith(panel.item)
    }
    expect(panel.context.openAfterSaleApproveModal).not.toHaveBeenCalled()
  })

  it.each(['FINANCE', 'SUPER_ADMIN'])('keeps %s refund approval available', role => {
    const panel = mountPanel(role)
    const button = panel.buttons().find(button => button.text.includes('售后成功'))
    expect(button).toBeDefined()
    button.props.onClick()
    expect(panel.context.openAfterSaleApproveModal).toHaveBeenCalledWith(panel.item)
  })

  it('keeps OPERATOR read-only even when an old funds flag remains true', () => {
    const panel = mountPanel('OPERATOR')
    for (const label of ['售后成功', '驳回', '取消售后']) {
      expect(panel.buttons().some(button => button.text.trim() === label)).toBe(false)
    }
    expect(panel.text()).toContain('待财务审核')
  })

  it('removes refund approval immediately after a role change to SUPPORT', async () => {
    const panel = mountPanel('FINANCE')
    expect(panel.buttons().some(button => button.text.includes('售后成功'))).toBe(true)
    panel.role.value = 'SUPPORT'
    await nextTick()
    expect(panel.buttons().some(button => button.text.includes('售后成功'))).toBe(false)
    expect(panel.buttons().some(button => button.text.trim() === '驳回')).toBe(true)
  })

  it('blocks opening and submitting a refund for SUPPORT, including a stale modal', async () => {
    const { context, actions } = controller('SUPPORT')
    actions.openAfterSaleApproveModal({ id: 8, amount: '100' })
    expect(context.modal.value).toBeNull()
    expect(context.message.value.text).toBe(REFUND_PERMISSION_DETAIL)
    const stale = { type: 'after-sale-approve', afterSaleId: 8, amount: '100', appliedAmount: '100', reason: '', submitting: false }
    expect(await actions.submitAfterSaleDecision(stale)).toBe(false)
    expect(stale.error).toBe(REFUND_PERMISSION_DETAIL)
    expect(context.afterSalesStore.reviewAfterSale).not.toHaveBeenCalled()
  })

  it.each(['FINANCE', 'SUPER_ADMIN'])('rechecks %s approval authority after the modal opens', async role => {
    const { context, actions } = controller(role)
    actions.openAfterSaleApproveModal({ id: 8, amount: '100' })
    expect(context.modal.value.type).toBe('after-sale-approve')
    context.authStore.user.admin_role = 'SUPPORT'
    expect(await actions.submitAfterSaleDecision(context.modal.value)).toBe(false)
    expect(context.afterSalesStore.reviewAfterSale).not.toHaveBeenCalled()
  })

  it('preserves SUPPORT nonfinancial decisions and OPERATOR cannot submit them', async () => {
    const { context, actions } = controller('SUPPORT')
    actions.openAfterSaleRejectModal({ id: 8, amount: '100' })
    context.modal.value.reason = '凭证不足'
    expect(await actions.submitAfterSaleDecision(context.modal.value)).toBe(true)
    expect(context.afterSalesStore.reviewAfterSale).toHaveBeenCalledWith(8, { action: 'reject', reason: '凭证不足' })
    actions.openAfterSaleCloseModal({ id: 8, amount: '100' })
    context.modal.value.reason = '双方和解'
    expect(await actions.submitAfterSaleDecision(context.modal.value)).toBe(true)
    expect(context.afterSalesStore.reviewAfterSale).toHaveBeenCalledWith(8, { action: 'close', reason: '双方和解' })
    context.authStore.user.admin_role = 'OPERATOR'
    expect(await actions.submitAfterSaleDecision(context.modal.value)).toBe(false)
    expect(context.afterSalesStore.reviewAfterSale).toHaveBeenCalledTimes(2)
  })
})
