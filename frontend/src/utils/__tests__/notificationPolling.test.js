import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { createNotificationPoller } from '../notificationPolling'

beforeEach(() => { vi.useFakeTimers(); vi.setSystemTime(0) })
afterEach(() => { vi.useRealTimers() })

function setup(overrides = {}) {
  const run = vi.fn().mockResolvedValue(undefined)
  const poller = createNotificationPoller({
    run, random: () => 0.5,
    isVisible: () => true,
    setTimer: setTimeout, clearTimer: clearTimeout,
    ...overrides,
  })
  return { poller, run }
}

describe('adaptive notification polling', () => {
  it.each([500, 429])('backs off a %s failure up to 30 seconds', async (status) => {
    const run = vi.fn().mockRejectedValue({ status })
    const { poller } = setup({ run })
    await poller.start()
    expect(poller.interval).toBe(4_000)
    await vi.advanceTimersByTimeAsync(4_000)
    expect(poller.interval).toBe(8_000)
    await vi.advanceTimersByTimeAsync(8_000 + 16_000 + 30_000)
    expect(poller.interval).toBe(30_000)
    poller.stop()
  })

  it('recognizes handled HTTP failures returned by App.vue', async () => {
    const { poller } = setup({ run: async () => ({ failed: true }) })
    await poller.start()
    expect(poller.interval).toBe(4_000)
    poller.stop()
  })

  it('preserves backoff when an immediate reconciliation is already in flight', async () => {
    const run = vi.fn().mockResolvedValueOnce({ failed: true }).mockResolvedValue({ skipped: true })
    const { poller } = setup({ run })
    await poller.start()
    await vi.advanceTimersByTimeAsync(4_000)
    expect(poller.interval).toBe(4_000)
    poller.stop()
  })

  it('backs off responses taking at least 2.5 seconds and recovers on fast success', async () => {
    const run = vi.fn().mockImplementationOnce(() => new Promise((resolve) => setTimeout(resolve, 2_500)))
    const { poller } = setup({ run })
    const starting = poller.start()
    await vi.advanceTimersByTimeAsync(2_500)
    await starting
    expect(poller.interval).toBe(4_000)
    await vi.advanceTimersByTimeAsync(4_000)
    expect(poller.interval).toBe(2_000)
    poller.stop()
  })

  it('never starts overlapping requests and waits after completion', async () => {
    let release
    const run = vi.fn().mockImplementationOnce(() => new Promise((resolve) => { release = resolve }))
    const { poller } = setup({ run })
    const starting = poller.start()
    await vi.advanceTimersByTimeAsync(20_000)
    poller.resume()
    expect(run).toHaveBeenCalledTimes(1)
    expect(vi.getTimerCount()).toBe(0)
    release()
    await starting
    expect(vi.getTimerCount()).toBe(1)
    await vi.advanceTimersByTimeAsync(3_999)
    expect(run).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(1)
    expect(run).toHaveBeenCalledTimes(2)
    poller.stop()
  })

  it('pauses hidden pages and resumes without a timer backlog', async () => {
    let visible = true
    const { poller, run } = setup({ isVisible: () => visible })
    await poller.start()
    visible = false
    poller.pause()
    await vi.advanceTimersByTimeAsync(60_000)
    expect(run).toHaveBeenCalledTimes(1)
    expect(vi.getTimerCount()).toBe(0)
    visible = true
    poller.resume()
    await vi.advanceTimersByTimeAsync(2_000)
    expect(run).toHaveBeenCalledTimes(2)
    poller.stop()
  })

  it.each([[0, 1_600], [1, 2_400]])('spreads retries with ±20%% jitter (%s)', async (random, delay) => {
    const { poller, run } = setup({ random: () => random })
    await poller.start()
    await vi.advanceTimersByTimeAsync(delay - 1)
    expect(run).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(1)
    expect(run).toHaveBeenCalledTimes(2)
    poller.stop()
  })

  it('keeps connected reconciliation at a slow interval', async () => {
    const { poller, run } = setup({ isConnected: () => true })
    await poller.start()
    await vi.advanceTimersByTimeAsync(29_999)
    expect(run).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(1)
    expect(run).toHaveBeenCalledTimes(2)
    poller.stop()
  })
})
