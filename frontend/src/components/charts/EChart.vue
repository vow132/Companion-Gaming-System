<script setup>
/**
 * Reusable ECharts wrapper component.
 * Handles init, resize, dispose lifecycle — and follows the html.dark theme
 * (re-init with echarts dark/light theme when the class flips).
 */
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'

// 静态具名导入仅用到的图表与组件，再整体异步懒加载，确保 Rollup 能正确 tree-shake
// 并避免把地图解析/动画等无用模块打进产物。
let echartsPromise = null
function loadEcharts() {
  if (!echartsPromise) {
    echartsPromise = import('./echartsBundle')
      .then((m) => m.default)
      .catch((err) => {
        echartsPromise = null
        throw err
      })
  }
  return echartsPromise
}

const props = defineProps({
  option: { type: Object, required: true },
  height: { type: String, default: '320px' },
})

const chartRef = ref(null)
let chartInstance = null
let themeObserver = null
let resizeObserver = null
let initSeq = 0
let lastDark = false
let disposed = false

function isDark() {
  return typeof document !== 'undefined'
    && document.documentElement.classList.contains('dark')
}

async function initChart() {
  if (!chartRef.value) return
  const seq = ++initSeq
  const echarts = await loadEcharts()
  // 异步加载期间组件可能已卸载或有更新的初始化请求
  if (disposed || !chartRef.value || seq !== initSeq) return
  chartInstance?.dispose()
  chartInstance = echarts.init(chartRef.value, isDark() ? 'dark' : undefined)
  chartInstance.setOption(props.option)
}

function handleResize() {
  chartInstance?.resize()
}

watch(
  () => props.option,
  (next) => {
    if (chartInstance) {
      chartInstance.setOption(next, { notMerge: true })
    }
  },
  { deep: true }
)

onMounted(() => {
  lastDark = isDark()
  initChart()
  if (typeof ResizeObserver !== 'undefined' && chartRef.value) {
    resizeObserver = new ResizeObserver(() => {
      handleResize()
    })
    resizeObserver.observe(chartRef.value)
  } else {
    window.addEventListener('resize', handleResize)
  }

  // 跟随主题切换重建图表；等待 nextTick 让父组件依赖主题变量的 option 先更新，避免旧色闪烁与竞态
  if (typeof MutationObserver !== 'undefined') {
    themeObserver = new MutationObserver(async () => {
      const nextDark = isDark()
      if (nextDark === lastDark) return
      lastDark = nextDark
      await nextTick()
      if (!disposed && chartRef.value) {
        initChart()
      }
    })
    themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['class'] })
  }
})

onBeforeUnmount(() => {
  disposed = true
  initSeq += 1
  resizeObserver?.disconnect()
  resizeObserver = null
  window.removeEventListener('resize', handleResize)
  themeObserver?.disconnect()
  themeObserver = null
  chartInstance?.dispose()
  chartInstance = null
})
</script>

<template>
  <div ref="chartRef" :style="{ width: '100%', height }" />
</template>
