/**
 * v-reveal：元素进入视口时加 is-visible，配合 .bx-reveal 做渐显。
 * 用法：<div v-reveal class="bx-reveal" style="--bx-delay: 120ms">
 * 系统开启「减少动态效果」时 CSS 直接显示，不依赖这里。
 */
let observer = null

function getObserver() {
  if (observer || typeof IntersectionObserver === 'undefined') return observer
  observer = new IntersectionObserver(
    (entries) => {
      for (const entry of entries) {
        if (entry.isIntersecting) {
          entry.target.classList.add('is-visible')
          observer.unobserve(entry.target)
        }
      }
    },
    { rootMargin: '0px 0px -8% 0px', threshold: 0.08 },
  )
  return observer
}

export const vReveal = {
  mounted(el) {
    const io = getObserver()
    if (!io) {
      el.classList.add('is-visible')
      return
    }
    io.observe(el)
  },
  unmounted(el) {
    observer?.unobserve(el)
  },
}
