import { reactive } from 'vue'

const INITIAL_STATE = {
  open: false,
  mode: 'confirm',
  title: '',
  message: '',
  placeholder: '',
  value: '',
  checkboxLabel: '',
  checked: false,
  confirmText: '确认',
  cancelText: '取消',
  tone: 'default',
  required: true,
  maxLength: 200,
  error: '',
}

export const dialogState = reactive({ ...INITIAL_STATE })

let activeResolve = null
let activeCancelValue = false

function resetState() {
  Object.assign(dialogState, INITIAL_STATE)
  activeResolve = null
  activeCancelValue = false
}

function openDialog(mode, options, cancelValue) {
  if (activeResolve) {
    const previousResolve = activeResolve
    const previousCancel = activeCancelValue
    resetState()
    previousResolve(previousCancel)
  }

  return new Promise((resolve) => {
    activeResolve = resolve
    activeCancelValue = cancelValue
    Object.assign(dialogState, {
      ...INITIAL_STATE,
      open: true,
      mode,
      title: options.title ?? (mode === 'confirm' ? '请确认' : '请填写'),
      message: options.message ?? '',
      placeholder: options.placeholder ?? '',
      value: options.defaultValue ?? '',
      checkboxLabel: options.checkboxLabel ?? '',
      checked: Boolean(options.checkboxDefault),
      confirmText: options.confirmText ?? '确认',
      cancelText: options.cancelText ?? '取消',
      tone: options.tone ?? 'default',
      required: options.required ?? true,
      maxLength: options.maxLength ?? 200,
      error: '',
    })
  })
}

export function confirmDialog(options) {
  const normalized = typeof options === 'string' ? { message: options } : (options || {})
  return openDialog('confirm', normalized, false)
}

export function promptDialog(options) {
  const normalized = typeof options === 'string' ? { message: options } : (options || {})
  return openDialog('prompt', normalized, null)
}

export function promptWithCheckDialog(options) {
  return openDialog('prompt-check', options || {}, null)
}

export function cancelDialog() {
  if (!activeResolve) {
    resetState()
    return
  }
  const resolve = activeResolve
  const cancelValue = activeCancelValue
  resetState()
  resolve(cancelValue)
}

export function submitDialog() {
  if (!activeResolve) {
    resetState()
    return true
  }

  if (dialogState.mode === 'confirm') {
    const resolve = activeResolve
    resetState()
    resolve(true)
    return true
  }

  const trimmed = String(dialogState.value || '').trim()
  if (dialogState.required && !trimmed) {
    dialogState.error = '请填写内容'
    return false
  }
  if (dialogState.maxLength && trimmed.length > dialogState.maxLength) {
    dialogState.error = `最多 ${dialogState.maxLength} 字`
    return false
  }

  const result = dialogState.mode === 'prompt-check'
    ? { value: trimmed, checked: Boolean(dialogState.checked) }
    : trimmed

  const resolve = activeResolve
  resetState()
  resolve(result)
  return true
}
