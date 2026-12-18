import { createRenderer, nextTick, reactive, ssrContextKey } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import VoiceProfileEditor from '../VoiceProfileEditor.vue'
const fixture = vi.hoisted(() => ({
  auth: { user: { id: 1, heroes: ['李白'], rank_tags: ['王者'], regular_hours: [], bio: '其他表单未保存简介', work_status: 'AVAILABLE' }, fetchCurrentUser: vi.fn() },
  get: vi.fn(), patch: vi.fn(), post: vi.fn(), delete: vi.fn(), duration: 8,
}))
vi.mock('@/stores/auth', () => ({ useAuthStore: () => fixture.auth }))
vi.mock('@/utils/api', () => ({ default: { get: fixture.get, patch: fixture.patch, post: fixture.post, delete: fixture.delete } }))
let app
function open(props = {}) {
  const renderer = createRenderer({ createComment: () => ({}), insert() {}, remove() {} })
  app = renderer.createApp({ ...VoiceProfileEditor, render: () => null }, props)
  app.provide(ssrContextKey, {})
  app.mount({})
  return app._instance.setupState
}
beforeEach(() => {
  fixture.auth = reactive({ user: { id: 1, heroes: ['李白'], rank_tags: ['王者'], regular_hours: [], bio: '其他表单未保存简介', work_status: 'AVAILABLE', voice_url: '/old.wav', voice_duration_seconds: 4 }, fetchCurrentUser: vi.fn().mockResolvedValue({ success: true }) })
  fixture.auth.accessToken = 'test-token'
  fixture.auth.sessionGeneration = 1
  fixture.auth.getSessionContext = () => ({ userId: fixture.auth.user?.id, generation: fixture.auth.sessionGeneration, token: fixture.auth.accessToken })
  fixture.auth.isCurrentSession = context => context.userId === fixture.auth.user?.id && context.generation === fixture.auth.sessionGeneration && context.token === fixture.auth.accessToken
  fixture.patch.mockReset().mockResolvedValue({ data: {} })
  fixture.get.mockReset().mockImplementation(() => Promise.resolve({ data: { url: fixture.auth.user.voice_url, duration_seconds: fixture.auth.user.voice_duration_seconds, submission: null } }))
  fixture.post.mockReset().mockResolvedValue({ data: { url: '/old.wav', duration_seconds: 4, submission: { id: 2, version: 2, url: '/pending.mp3?review_signature=preview', status: 'PENDING', duration_seconds: 8 } } })
  fixture.delete.mockReset().mockResolvedValue({ status: 204 })
  fixture.duration = 8
  vi.stubGlobal('window', globalThis)
  vi.stubGlobal('Audio', class {
    constructor() { this.duration = fixture.duration }
    set src(value) { if (value) queueMicrotask(() => this.onloadedmetadata?.()) }
    removeAttribute() {}
    load() {}
  })
})
afterEach(() => { app?.unmount(); vi.unstubAllGlobals() })
describe('structured booster details', () => {
  it('saves dedicated fields and an overnight interval without submitting biography, status or signed audio URLs', async () => {
    const view = open()
    view.form.heroes = '李白，露娜，李白'
    view.form.regular_hours = [{ weekday: 0, start: '20:00', end: '01:00' }]
    await view.save()
    expect(fixture.patch).toHaveBeenCalledWith('/boosters/me/profile', { heroes: ['李白', '露娜'], rank_tags: ['王者'], regular_hours: [{ weekday: 0, start: '20:00', end: '01:00' }] })
    expect(fixture.auth.fetchCurrentUser).toHaveBeenCalledOnce()
  })
  it('rejects invalid or zero-length intervals before sending changes', async () => {
    const view = open()
    view.form.regular_hours = [{ weekday: 0, start: '20:00', end: '20:00' }]
    await view.save()
    expect(fixture.patch).not.toHaveBeenCalled()
    expect(view.error).toContain('开始和结束不能相同')
  })
  it.each([
    [[{ weekday: 0, start: '20:00', end: '01:00' }, { weekday: 1, start: '00:30', end: '02:00' }]],
    [[{ weekday: 6, start: '23:00', end: '01:00' }, { weekday: 0, start: '00:30', end: '02:00' }]],
  ])('rejects overlaps across midnight and across the end of the week', async slots => {
    const view = open()
    view.form.regular_hours = slots
    await view.save()
    expect(fixture.patch).not.toHaveBeenCalled()
    expect(view.error).toContain('不能重叠')
  })
  it('allows touching overnight intervals and counts Unicode labels as characters', async () => {
    const view = open()
    view.form.heroes = '🎮'.repeat(40)
    view.form.regular_hours = [{ weekday: 6, start: '23:00', end: '01:00' }, { weekday: 0, start: '01:00', end: '02:00' }]
    await view.save()
    expect(fixture.patch).toHaveBeenCalledOnce()
  })
  it('uploads actual FormData while retaining the approved voice and showing the pending replacement without losing drafts', async () => {
    const view = open()
    view.form.heroes = '尚未保存的英雄'
    view.form.regular_hours = [{ weekday: 1, start: '20:00', end: '01:00' }]
    const audio = new File([new Uint8Array([1, 2, 3])], 'intro.wav', { type: 'audio/wav' })
    const input = { files: [audio], value: 'intro.wav' }
    await view.uploadVoice({ target: input })
    await nextTick()
    const [path, payload] = fixture.post.mock.calls[0]
    expect(path).toBe('/boosters/me/voice')
    expect(payload).toBeInstanceOf(FormData)
    expect(payload.get('audio').size).toBe(3)
    expect(fixture.auth.user.voice_url).toBe('/old.wav')
    expect(fixture.auth.user.voice_duration_seconds).toBe(4)
    expect(view.voiceSubmission.status).toBe('PENDING')
    expect(view.voiceSubmission.url).toContain('review_signature')
    expect(view.audioMessage).toContain('原已通过语音继续展示')
    expect(fixture.auth.user.bio).toBe('其他表单未保存简介')
    expect(view.form.heroes).toBe('尚未保存的英雄')
    expect(view.form.regular_hours).toEqual([{ weekday: 1, start: '20:00', end: '01:00' }])
    expect(fixture.auth.fetchCurrentUser).not.toHaveBeenCalled()
    expect(input.value).toBe('')
  })
  it('removes voice immediately and retains the unsaved structured draft', async () => {
    const view = open()
    view.form.rank_tags = '尚未保存的段位'
    await view.removeVoice()
    await nextTick()
    expect(fixture.delete).toHaveBeenCalledWith('/boosters/me/voice')
    expect(fixture.auth.user.voice_url).toBeNull()
    expect(fixture.auth.user.voice_duration_seconds).toBeNull()
    expect(view.form.rank_tags).toBe('尚未保存的段位')
    expect(fixture.auth.fetchCurrentUser).not.toHaveBeenCalled()
  })
  it('keeps the current voice after a failed replacement and rejects overlong audio before upload', async () => {
    const view = open()
    const audio = new File(['sample'], 'intro.mp3', { type: 'audio/mpeg' })
    fixture.post.mockRejectedValueOnce({ message: '上传失败' })
    await view.uploadVoice({ target: { files: [audio], value: 'intro.mp3' } })
    expect(fixture.auth.user.voice_url).toBe('/old.wav')
    expect(view.audioError).toBe('上传失败')
    fixture.post.mockClear()
    fixture.duration = 61
    await view.uploadVoice({ target: { files: [audio], value: 'intro.mp3' } })
    expect(fixture.post).not.toHaveBeenCalled()
    expect(view.audioError).toContain('不能超过60秒')
    expect(view.audioBusy).toBe(false)
  })
  it('rejects unsupported files and oversize uploads without sending them', async () => {
    const view = open()
    for (const audio of [new File(['sample'], 'intro.ogg'), new File([new Uint8Array(5 * 1024 * 1024 + 1)], 'intro.wav')]) {
      const input = { files: [audio], value: audio.name }
      await view.uploadVoice({ target: input })
      expect(input.value).toBe('')
    }
    expect(fixture.post).not.toHaveBeenCalled()
    expect(view.audioError).toContain('5MB以内')
  })
  it('keeps a first upload private and displays rejection reasons returned by the review state endpoint', async () => {
    const view = open()
    fixture.post.mockResolvedValueOnce({ data: { url: null, duration_seconds: null, submission: { id: 1, version: 1, url: '/pending.mp3?review_signature=preview', status: 'PENDING', duration_seconds: 8 } } })
    await view.uploadVoice({ target: { files: [new File(['sample'], 'intro.mp3')], value: 'intro.mp3' } })
    expect(fixture.auth.user.voice_url).toBeNull()
    expect(view.voiceSubmission.status).toBe('PENDING')
    expect(view.audioMessage).toContain('通过后')
    fixture.get.mockResolvedValueOnce({ data: { url: null, duration_seconds: null, submission: { status: 'REJECTED', review_note: '去除联系方式' } } })
    await view.loadVoiceState()
    expect(view.voiceSubmission.review_note).toBe('去除联系方式')
  })
  it('does not upload a selected file after the signed-in account switches during metadata loading', async () => {
    const view = open()
    const pending = view.uploadVoice({ target: { files: [new File(['sample'], 'intro.mp3')], value: 'intro.mp3' } })
    fixture.auth.user = { id: 2, heroes: [], rank_tags: [], regular_hours: [], voice_url: '/account-two.wav' }
    fixture.auth.sessionGeneration += 1
    await pending
    expect(fixture.post).not.toHaveBeenCalled()
    expect(fixture.auth.user.voice_url).toBe('/account-two.wav')
  })
  it('does not apply a removal response after a session switches but accepts normal token rotation', async () => {
    const view = open()
    let complete
    fixture.delete.mockImplementationOnce(() => new Promise(resolve => { complete = resolve }))
    const pending = view.removeVoice()
    fixture.auth.user = { id: 2, heroes: [], rank_tags: [], regular_hours: [], voice_url: '/account-two.wav' }
    fixture.auth.sessionGeneration += 1
    complete({ status: 204 })
    await pending
    expect(fixture.auth.user.voice_url).toBe('/account-two.wav')
    fixture.delete.mockImplementationOnce(async () => { fixture.auth.accessToken = 'rotated'; return { status: 204 } })
    await view.removeVoice()
    expect(fixture.auth.user.voice_url).toBeNull()
  })
  it('omits regular_hours and skips schedule validation when showSchedule is false', async () => {
    const view = open({ showSchedule: false })
    view.form.heroes = '镜，曜'
    view.form.rank_tags = '荣耀王者'
    view.form.regular_hours = [{ weekday: 0, start: '20:00', end: '20:00' }]
    await view.save()
    expect(fixture.patch).toHaveBeenCalledWith('/boosters/me/profile', { heroes: ['镜', '曜'], rank_tags: ['荣耀王者'] })
    expect(view.error).toBe('')
  })
})
