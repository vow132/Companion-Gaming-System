import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { compileScript, compileTemplate, parse } from '@vue/compiler-sfc'
import { createRenderer, h, nextTick, reactive, ssrContextKey } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import VoicePillPlayer from '../VoicePillPlayer.vue'

const apps = []

function templateComponent(component, path) {
  const descriptor = parse(readFileSync(new URL(path, import.meta.url), 'utf8'), { filename: path }).descriptor
  const bindings = compileScript(descriptor, { id: 'voice-pill-player-test' }).bindings
  const compiled = compileTemplate({
    source: descriptor.template.content,
    filename: path,
    id: 'voice-pill-player-test',
    compilerOptions: { bindingMetadata: bindings },
  })
  expect(compiled.errors).toEqual([])
  const code = compiled.code
    .replace(/^import \{ ([^}]+) \} from "vue"\n/m, (_match, imports) => {
      const mappings = imports.split(', ').map((part) => {
        const [name, alias] = part.split(' as ')
        return alias ? `${name}: ${alias}` : name
      })
      return `const { ${mappings.join(', ')} } = Vue\n`
    })
    .replace('export function render', 'function render')
  return {
    ...component,
    render: new Function('Vue', `${code}; return render`)(createRequire(import.meta.url)('vue')),
  }
}

function mountTemplate(component, props) {
  const all = []
  const ownerDocument = {
    querySelectorAll: () => all.filter(node => node.type === 'audio' && node.props['data-booster-voice'] !== undefined),
  }
  function node(type, text = '') {
    const value = {
      type,
      text,
      children: [],
      parent: null,
      props: {},
      ownerDocument,
      paused: true,
      load: vi.fn(),
      pause: vi.fn(() => { value.paused = true }),
      play: vi.fn().mockResolvedValue(undefined),
    }
    all.push(value)
    return value
  }
  const renderer = createRenderer({
    createElement: type => node(type),
    createText: text => node('#text', text),
    createComment: () => node('#comment'),
    insert(value, parent, anchor = null) {
      if (value.parent) {
        value.parent.children.splice(value.parent.children.indexOf(value), 1)
      }
      value.parent = parent
      const index = anchor ? parent.children.indexOf(anchor) : -1
      if (index >= 0) parent.children.splice(index, 0, value)
      else parent.children.push(value)
    },
    remove(value) {
      if (value.parent) {
        const idx = value.parent.children.indexOf(value)
        if (idx >= 0) value.parent.children.splice(idx, 1)
      }
      value.parent = null
    },
    setText: (value, text) => { value.text = text },
    setElementText: (value, text) => { value.children = text ? [node('#text', text)] : [] },
    patchProp(value, key, _prev, next) {
      if (next === null || next === undefined) delete value.props[key]
      else value.props[key] = next
    },
    parentNode: value => value.parent,
    nextSibling(value) {
      if (!value.parent) return null
      const idx = value.parent.children.indexOf(value)
      return idx >= 0 ? (value.parent.children[idx + 1] ?? null) : null
    },
    createStatic: text => node('#static', text),
  })
  const root = node('root')
  let instance = null
  const Host = {
    setup() {
      return () => h(component, {
        ...props,
        ref: (el) => { instance = el },
      })
    },
  }
  const app = renderer.createApp(Host)
  app.provide(ssrContextKey, {})
  app.mount(root)
  apps.push(app)
  return { root, all, app, get view() { return instance } }
}

function descendants(node, result = []) {
  for (const child of node.children) {
    result.push(child)
    descendants(child, result)
  }
  return result
}

function textOf(node) {
  return descendants(node).filter(item => item.type === '#text').map(item => item.text).join('')
}

function eventOf(node, name) {
  return node.props[`on${name[0].toUpperCase()}${name.slice(1)}`]
}

afterEach(() => {
  apps.splice(0).forEach(app => app.unmount())
})

describe('VoicePillPlayer', () => {
  it('pauses sibling booster voice players, emits errors, retries and resets on src change', async () => {
    const component = templateComponent(VoicePillPlayer, '../VoicePillPlayer.vue')
    const onError = vi.fn()
    const props = reactive({
      src: '/uploads/voices/1/a.mp3',
      durationSeconds: 15,
      allowRetry: true,
      onError,
    })
    const { root, all, app } = mountTemplate(component, props)

    const audio = descendants(root).find(node => node.type === 'audio')
    expect(audio.props.src).toBe('/uploads/voices/1/a.mp3')
    const sibling = {
      type: 'audio',
      props: { 'data-booster-voice': '' },
      paused: false,
      pause: vi.fn(),
    }
    all.push(sibling)

    eventOf(audio, 'play')({ currentTarget: audio })
    expect(sibling.pause).toHaveBeenCalledOnce()
    expect(audio.pause).not.toHaveBeenCalled()

    const errEvt = { type: 'error' }
    eventOf(audio, 'error')(errEvt)
    await nextTick()
    expect(onError).toHaveBeenCalledWith(errEvt)
    expect(textOf(root)).toContain('语音暂时无法播放')

    const retryBtn = descendants(root).find(node => node.type === 'button' && textOf(node).includes('重试'))
    expect(retryBtn).toBeTruthy()
    eventOf(retryBtn, 'click')()
    await nextTick()
    expect(audio.load).toHaveBeenCalledOnce()
    expect(textOf(root)).not.toContain('语音暂时无法播放')

    eventOf(audio, 'error')(errEvt)
    await nextTick()
    expect(textOf(root)).toContain('语音暂时无法播放')

    props.src = '/uploads/voices/1/b.mp3'
    await nextTick()
    expect(textOf(root)).not.toContain('语音暂时无法播放')
    const latestAudio = descendants(root).find(node => node.type === 'audio')
    expect(latestAudio.props.src).toBe('/uploads/voices/1/b.mp3')

    app.unmount()
    expect(latestAudio.pause).toHaveBeenCalledOnce()
  })
})
