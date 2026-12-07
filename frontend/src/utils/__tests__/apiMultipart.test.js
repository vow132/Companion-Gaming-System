import { describe, expect, it, vi } from 'vitest'
vi.mock('@/stores/auth', () => ({ useAuthStore: () => ({ accessToken: 'test-token', sessionGeneration: 1 }) }))
vi.mock('@/router', () => ({ default: { push: vi.fn(), currentRoute: { value: { fullPath: '/' } } } }))
import api from '../api'
describe('API file transport', () => {
  it('keeps uploaded file bytes in FormData instead of serializing them as JSON', async () => {
    const payload = new FormData()
    payload.append('audio', new Blob([new Uint8Array([1, 2, 3])], { type: 'audio/wav' }), 'sample.wav')
    let sent
    api.defaults.adapter = async config => {
      sent = config
      return { data: { ok: true }, status: 200, statusText: 'OK', headers: {}, config }
    }
    await api.post('/boosters/me/voice', payload)
    expect(sent.data).toBe(payload)
    expect(sent.data.get('audio').size).toBe(3)
    expect(sent.headers.get('Content-Type')).not.toContain('application/json')
  })
  it('continues serializing ordinary API payloads as JSON', async () => {
    let sent
    api.defaults.adapter = async config => {
      sent = config
      return { data: {}, status: 200, statusText: 'OK', headers: {}, config }
    }
    await api.post('/orders/create', { title: '测试' })
    expect(JSON.parse(sent.data)).toEqual({ title: '测试' })
    expect(sent.headers.get('Content-Type')).toBe('application/json')
  })
})
