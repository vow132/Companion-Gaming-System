import { createRenderer, nextTick, reactive, ssrContextKey } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import BossApplyView from '../boss/BossApplyView.vue'
import AdminBoosterApplications from '../../components/admin/AdminBoosterApplications.vue'
import AdminModeration from '../../components/admin/AdminModeration.vue'

const fixture = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), delete: vi.fn(), application: vi.fn(), submit: vi.fn(), boosters: vi.fn(), auth: null, promptDialog: vi.fn(), confirmDialog: vi.fn() }))
vi.mock('vue-router', () => ({ useRoute: () => ({ query: {} }) }))
vi.mock('@/utils/api', () => ({ default: { get: fixture.get, post: fixture.post, delete: fixture.delete } }))
vi.mock('@/utils/dialog', () => ({ promptDialog: fixture.promptDialog, confirmDialog: fixture.confirmDialog }))
vi.mock('@/stores/auth', () => ({ useAuthStore: () => fixture.auth }))
vi.mock('@/api/boss', async load => ({ ...await load(), bossApi: { boosterApplication: fixture.application, submitBoosterApplication: fixture.submit, boosters: fixture.boosters } }))
const apps = []
function open(component) {
  const app = createRenderer({ createComment: () => ({}), insert() {}, remove() {} }).createApp({ ...component, render: () => null })
  app.provide(ssrContextKey, {})
  app.mount({})
  apps.push(app)
  return app._instance.setupState
}
beforeEach(() => {
  fixture.auth = reactive({ user: { id: 1 }, accessToken: 'token', isBooster: false, sessionGeneration: 1 })
  fixture.auth.getSessionContext = () => ({ userId: fixture.auth.user?.id, generation: fixture.auth.sessionGeneration, token: fixture.auth.accessToken })
  fixture.auth.isCurrentSession = context => context.userId === fixture.auth.user?.id && context.generation === fixture.auth.sessionGeneration && context.token === fixture.auth.accessToken
  fixture.get.mockReset().mockResolvedValue({ data: { items: [], total: 0 } })
  fixture.post.mockReset().mockResolvedValue({ data: {} })
  fixture.delete.mockReset().mockResolvedValue({ data: { application_trial_retained: true, message: '已移除公开语音，申请试音保留仅本人和审核者可见' } })
  fixture.application.mockReset().mockResolvedValue({ status: 'NONE' })
  fixture.submit.mockReset().mockResolvedValue({ id: 3, version: 3, status: 'PENDING' })
  fixture.boosters.mockReset().mockResolvedValue({ items: [] })
  fixture.promptDialog.mockReset().mockResolvedValue('审核原因')
  fixture.confirmDialog.mockReset().mockResolvedValue(true)
  vi.stubGlobal('window', { prompt: vi.fn().mockReturnValue('审核原因'), confirm: vi.fn().mockReturnValue(true), setTimeout, clearTimeout })
})
afterEach(() => { apps.splice(0).forEach(app => app.unmount()); vi.unstubAllGlobals() })

describe('onboarding snapshots and review versions', () => {
  it('blocks a pending application from being submitted again, even with a complete form', async () => {
    fixture.application.mockResolvedValueOnce({ status: 'PENDING' })
    const view = open(BossApplyView)
    await nextTick(); await nextTick()
    Object.assign(view.form, { game_name: '王者荣耀', current_rank: '钻石', target_rank: '王者', heroes: '李白', proof: new File(['image'], 'proof.png'), trial: new File(['voice'], 'trial.mp3') })
    expect(view.canSubmit).toBeFalsy()
    await view.submit()
    expect(fixture.submit).not.toHaveBeenCalled()
  })
  it('requires proof, heroes and trial; submits normalized labels with the same application FormData', async () => {
    const view = open(BossApplyView)
    view.form.game_name = '王者荣耀'
    view.form.current_rank = '钻石'
    view.form.target_rank = '王者'
    view.form.heroes = '李白，露娜，李白'
    view.form.proof = new File(['image'], 'proof.png', { type: 'image/png' })
    expect(view.canSubmit).toBeFalsy()
    view.form.trial = new File(['voice'], 'trial.mp3', { type: 'audio/mpeg' })
    await view.submit()
    const data = fixture.submit.mock.calls[0][0]
    expect(data).toBeInstanceOf(FormData)
    expect(JSON.parse(data.get('heroes'))).toEqual(['李白', '露娜'])
    expect(data.get('trial_audio').name).toBe('trial.mp3')
    expect(data.get('proof_image').name).toBe('proof.png')
    expect(view.application.status).toBe('PENDING')
  })
  it('preserves each history version and refuses invalid trial files before selecting them', async () => {
    const view = open(BossApplyView)
    view.onTrial({ target: { files: [new File(['voice'], 'trial.ogg')], value: 'trial.ogg' } })
    expect(view.form.trial).toBeNull()
    expect(view.error).toContain('MP3')
    fixture.get.mockResolvedValueOnce({ data: { items: [{ version: 2, heroes: ['露娜'], review_note: '补充证明' }, { version: 1, heroes: ['李白'] }] } })
    await view.loadHistory()
    expect(view.history.map(row => row.heroes)).toEqual([['露娜'], ['李白']])
  })
  it('does not apply a submission response after the account changes', async () => {
    const view = open(BossApplyView)
    await nextTick()
    Object.assign(view.form, { game_name: '王者荣耀', current_rank: '钻石', target_rank: '王者', heroes: '李白', proof: new File(['image'], 'proof.png'), trial: new File(['voice'], 'trial.mp3') })
    let finish
    fixture.submit.mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    const pending = view.submit()
    fixture.auth.user = { id: 2 }
    fixture.auth.sessionGeneration += 1
    finish({ version: 99, status: 'PENDING' })
    await pending
    expect(view.application.version).not.toBe(99)
  })
  it('reviews the displayed immutable application id and version and supports per-user history', async () => {
    const view = open(AdminBoosterApplications)
    await nextTick()
    await nextTick()
    await view.review({ id: 7, user_id: 1, version: 2, username: '达人' }, false)
    expect(fixture.promptDialog).toHaveBeenCalledOnce()
    expect(fixture.post).toHaveBeenCalledWith('/admin/moderation/applications/7/review', { approve: false, version: 2, review_note: '审核原因' })
    view.showHistory({ user_id: 1 })
    await nextTick()
    expect(fixture.get).toHaveBeenLastCalledWith('/admin/moderation/applications', { params: { status: '', user_id: 1, page: 1, page_size: 20 } })
  })
  it('requires a reason for voice approval and keeps a stale-review conflict visible', async () => {
    const view = open(AdminModeration)
    view.tab = 'voices'
    await nextTick()
    await nextTick()
    view.reasons[8] = '审核原因'
    fixture.post.mockRejectedValueOnce({ message: '语音版本已变更，请刷新' })
    await view.reviewVoice({ id: 8, version: 3, status: 'PENDING' }, true)
    expect(fixture.post).toHaveBeenCalledWith('/admin/moderation/voices/8/review', { version: 3, approve: true, reason: '审核原因' })
    expect(view.error).toContain('版本已变更')
    view.reasons[8] = ''
    fixture.post.mockClear()
    await view.reviewVoice({ id: 8, version: 3, status: 'PENDING' }, false)
    expect(fixture.post).not.toHaveBeenCalled()
  })
  it('explains that removing public audio retains the private application trial and submits the displayed identity', async () => {
    const view = open(AdminModeration)
    view.tab = 'boosters'
    await nextTick()
    await nextTick()
    const voiceUrl = '/uploads/voices/3/trial.mp3?review_expires=123&review_signature=signed'
    view.reasons[3] = '审核原因'
    view.confirmations[3] = true
    await view.removeVoice({ id: 3, username: '达人', voice_url: voiceUrl })
    expect(window.confirm).not.toHaveBeenCalled()
    expect(fixture.delete).toHaveBeenCalledWith('/admin/moderation/boosters/3/voice', { data: { reason: '审核原因', expected_voice_url: voiceUrl } })
    expect(view.message).toContain('申请试音保留仅本人和审核者可见')
  })
})
