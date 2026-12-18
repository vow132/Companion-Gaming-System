import { createRenderer, ssrContextKey } from 'vue'
import { afterEach, describe, expect, it } from 'vitest'
import TagInput from '../TagInput.vue'

let app
function open(props = {}) {
  const emitted = []
  const renderer = createRenderer({ createComment: () => ({}), insert() {}, remove() {} })
  app = renderer.createApp({
    ...TagInput,
    render: () => null,
  }, {
    ...props,
    'onUpdate:modelValue': value => emitted.push(value),
  })
  app.provide(ssrContextKey, {})
  app.mount({})
  return { view: app._instance.setupState, emitted }
}

afterEach(() => { app?.unmount() })

describe('TagInput', () => {
  it('parses, deduplicates, adds, and removes comma-separated tags', () => {
    const { view, emitted } = open({ modelValue: '李白, 露娜，李白' })
    expect(view.tags).toEqual(['李白', '露娜'])

    view.addFromText('镜，韩信, 露娜')
    expect(emitted.at(-1)).toBe('李白，露娜，镜，韩信')

    view.removeTag(0)
    expect(emitted.at(-1)).toBe('露娜')
  })

  it('rejects overly long items and enforces maxItems limit', () => {
    const { view, emitted } = open({ modelValue: '一，二', maxItems: 2, maxItemLength: 4 })
    view.addFromText('超长标签内容')
    expect(view.hint).toContain('不超过 4 字')
    expect(emitted).toHaveLength(0)

    view.addFromText('三')
    expect(view.hint).toContain('最多添加 2 项')
    expect(emitted).toHaveLength(0)
  })

  it('ignores Enter during IME composition', () => {
    const { view, emitted } = open({ modelValue: '' })
    view.draft = 'libai'
    let prevented = false
    view.onKeydown({ key: 'Enter', isComposing: true, preventDefault() { prevented = true } })
    expect(prevented).toBe(false)
    expect(emitted).toHaveLength(0)
    expect(view.draft).toBe('libai')
  })
})
