import { createPinia, setActivePinia } from 'pinia'
import { expect, it, vi } from 'vitest'
import api from '@/utils/api'
import { useServicesStore } from '@/stores/services'

vi.mock('@/utils/api', () => ({ default: { get: vi.fn() } }))

it('retains the current service when the previous detail request returns late', async () => {
  setActivePinia(createPinia())
  const store = useServicesStore()
  const delayed = Promise.withResolvers()
  api.get.mockReturnValueOnce(delayed.promise).mockResolvedValueOnce({ data: { id: 2 } })
  const first = store.fetchService(1)
  await store.fetchService(2)
  delayed.resolve({ data: { id: 1 } })
  expect(await first).toMatchObject({ stale: true })
  expect(store.currentService.id).toBe(2)
})
