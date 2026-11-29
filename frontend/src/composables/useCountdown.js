import { computed, onBeforeUnmount, ref } from 'vue'

/**
 * 秒级倒计时（「重新发送 (59s)」）。按截止时间计算剩余秒数，标签页被挂起
 * 后回来也不会走慢；组件卸载时自动清理定时器。
 */
export function useCountdown() {
  const remaining = ref(0)
  let deadline = 0
  let timer = null

  function tick() {
    remaining.value = Math.max(0, Math.ceil((deadline - Date.now()) / 1000))
    if (remaining.value === 0) stop()
  }

  function stop() {
    if (timer) clearInterval(timer)
    timer = null
  }

  function start(seconds) {
    stop()
    const value = Math.max(0, Math.ceil(Number(seconds) || 0))
    deadline = Date.now() + value * 1000
    remaining.value = value
    if (value > 0) timer = setInterval(tick, 250)
  }

  onBeforeUnmount(stop)

  return { remaining, active: computed(() => remaining.value > 0), start, stop }
}
