<script setup>
/**
 * 首页主视觉：WebGL 流体渐变（域扭曲噪声）+ 颗粒。参考 Unicorn Studio。
 * - 只渲染半分辨率并限制 DPR，离开视口自动暂停
 * - 无 WebGL / 系统「减少动态效果」：渲染一帧静态画面或退回 CSS 渐变
 */
import { onBeforeUnmount, onMounted, ref } from 'vue'

const props = defineProps({
  // 暗色 / 亮色两套配色由父组件按主题传入
  dark: { type: Boolean, default: true },
})

const canvas = ref(null)
const fallback = ref(false)
let gl = null
let program = null
let frame = 0
let running = false
let visible = true
let io = null
let start = 0
let uniforms = {}

const VERT = `attribute vec2 p; void main(){ gl_Position = vec4(p, 0.0, 1.0); }`
const FRAG = `
precision mediump float;
uniform vec2 r; uniform float t; uniform float dark;
float h(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float n(vec2 p){ vec2 i=floor(p), f=fract(p); vec2 u=f*f*(3.0-2.0*f);
  return mix(mix(h(i),h(i+vec2(1,0)),u.x), mix(h(i+vec2(0,1)),h(i+vec2(1,1)),u.x), u.y); }
float fbm(vec2 p){ float v=0.0, a=0.5; for(int i=0;i<5;i++){ v+=a*n(p); p*=2.02; a*=0.5; } return v; }
void main(){
  vec2 uv = gl_FragCoord.xy / r.xy;
  vec2 p = uv * vec2(r.x / r.y, 1.0) * 1.6;
  float tt = t * 0.045;
  vec2 q = vec2(fbm(p + tt), fbm(p + vec2(5.2, 1.3) - tt));
  vec2 w = vec2(fbm(p + 3.0 * q + vec2(1.7, 9.2) + tt * 1.3), fbm(p + 3.0 * q + vec2(8.3, 2.8) - tt));
  float f = fbm(p + 2.6 * w);
  // 暗色：墨黑底上流过珊瑚 / 靛蓝 / 暖白；亮色：米白底上的淡彩
  vec3 base  = mix(vec3(0.95, 0.94, 0.92), vec3(0.04, 0.04, 0.05), dark);
  vec3 coral = mix(vec3(0.98, 0.62, 0.48), vec3(1.00, 0.45, 0.30), dark);
  vec3 indigo= mix(vec3(0.66, 0.70, 0.96), vec3(0.22, 0.25, 0.62), dark);
  vec3 cream = mix(vec3(1.00, 0.97, 0.92), vec3(0.96, 0.90, 0.82), dark);
  vec3 col = base;
  col = mix(col, indigo, smoothstep(0.25, 0.85, length(q)) * 0.85);
  col = mix(col, coral, smoothstep(0.45, 0.95, f) * 0.9);
  col = mix(col, cream, smoothstep(0.78, 1.05, w.x * f * 1.6) * 0.75);
  // 下缘淡出到页面底色，便于和内容衔接
  col = mix(base, col, smoothstep(0.0, 0.45, uv.y));
  // 颗粒
  col += (h(gl_FragCoord.xy + fract(t)) - 0.5) * 0.045;
  gl_FragColor = vec4(col, 1.0);
}`

function compile(type, src) {
  const shader = gl.createShader(type)
  gl.shaderSource(shader, src)
  gl.compileShader(shader)
  return gl.getShaderParameter(shader, gl.COMPILE_STATUS) ? shader : null
}

function resize() {
  const el = canvas.value
  if (!el || !gl) return
  const scale = Math.min(window.devicePixelRatio || 1, 1.5) * 0.5
  el.width = Math.max(1, Math.floor(el.clientWidth * scale))
  el.height = Math.max(1, Math.floor(el.clientHeight * scale))
  gl.viewport(0, 0, el.width, el.height)
}

function draw(now) {
  gl.uniform2f(uniforms.r, canvas.value.width, canvas.value.height)
  gl.uniform1f(uniforms.t, (now - start) / 1000 + 12.0)
  gl.uniform1f(uniforms.dark, props.dark ? 1 : 0)
  gl.drawArrays(gl.TRIANGLES, 0, 6)
}

function loop(now) {
  if (!running) return
  if (visible) draw(now)
  frame = requestAnimationFrame(loop)
}

onMounted(() => {
  const el = canvas.value
  gl = el?.getContext('webgl', { antialias: false, premultipliedAlpha: false })
  if (!gl) { fallback.value = true; return }
  const vs = compile(gl.VERTEX_SHADER, VERT)
  const fs = compile(gl.FRAGMENT_SHADER, FRAG)
  if (!vs || !fs) { fallback.value = true; return }
  program = gl.createProgram()
  gl.attachShader(program, vs)
  gl.attachShader(program, fs)
  gl.linkProgram(program)
  gl.useProgram(program)
  const buf = gl.createBuffer()
  gl.bindBuffer(gl.ARRAY_BUFFER, buf)
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, -1, 1, 1, -1, 1, 1]), gl.STATIC_DRAW)
  const loc = gl.getAttribLocation(program, 'p')
  gl.enableVertexAttribArray(loc)
  gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0)
  uniforms = {
    r: gl.getUniformLocation(program, 'r'),
    t: gl.getUniformLocation(program, 't'),
    dark: gl.getUniformLocation(program, 'dark'),
  }
  resize()
  window.addEventListener('resize', resize)
  start = performance.now()

  const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
  if (reduced) { draw(start); return }

  io = new IntersectionObserver(([entry]) => { visible = entry.isIntersecting }, { threshold: 0 })
  io.observe(el)
  running = true
  frame = requestAnimationFrame(loop)
})

onBeforeUnmount(() => {
  running = false
  cancelAnimationFrame(frame)
  window.removeEventListener('resize', resize)
  io?.disconnect()
  gl?.getExtension('WEBGL_lose_context')?.loseContext()
})
</script>

<template>
  <div class="fluid-hero" aria-hidden="true">
    <canvas v-show="!fallback" ref="canvas" class="fluid-hero__canvas" />
    <div v-if="fallback" class="fluid-hero__fallback" />
    <div class="bx-grain" />
  </div>
</template>

<style scoped>
.fluid-hero { position: absolute; inset: 0; overflow: hidden; background: var(--bx-bg); }
.fluid-hero__canvas { width: 100%; height: 100%; display: block; }
.fluid-hero__fallback {
  position: absolute; inset: -20%;
  background:
    radial-gradient(40% 50% at 70% 35%, rgb(var(--bx-accent-rgb) / 0.55), transparent 70%),
    radial-gradient(45% 55% at 25% 30%, rgba(80, 90, 200, 0.45), transparent 70%),
    var(--bx-bg);
  filter: blur(40px);
}
</style>
