import { onBeforeUnmount, ref, watch } from 'vue'

/** Reserve the real action-bar height, including wrapping and error messages. */
export function useMobileActionInset(element, initialHeight = 144) {
  const height = ref(initialHeight)
  let observer
  watch(element, (node) => {
    observer?.disconnect()
    if (!node) return
    const update = () => { height.value = Math.ceil(node.getBoundingClientRect().height) }
    update()
    if (typeof ResizeObserver !== 'undefined') {
      observer = new ResizeObserver(update)
      observer.observe(node)
    }
  }, { flush: 'post' })
  onBeforeUnmount(() => observer?.disconnect())
  return height
}
