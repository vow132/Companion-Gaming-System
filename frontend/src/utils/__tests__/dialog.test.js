import { beforeEach, describe, expect, it } from 'vitest'
import {
  cancelDialog,
  confirmDialog,
  dialogState,
  promptDialog,
  promptWithCheckDialog,
  submitDialog,
} from '../dialog'

describe('shared dialog service', () => {
  beforeEach(() => {
    cancelDialog()
  })

  it('resolves confirmDialog true on submit and false on cancel', async () => {
    const first = confirmDialog({ title: '删除确认', message: '确认继续？', tone: 'danger' })
    expect(dialogState.open).toBe(true)
    expect(dialogState.mode).toBe('confirm')
    expect(dialogState.tone).toBe('danger')
    expect(submitDialog()).toBe(true)
    await expect(first).resolves.toBe(true)
    expect(dialogState.open).toBe(false)

    const second = confirmDialog('再次确认')
    cancelDialog()
    await expect(second).resolves.toBe(false)
    expect(dialogState.open).toBe(false)
  })

  it('validates required and maxLength in promptDialog', async () => {
    const pending = promptDialog({
      title: '填写原因',
      required: true,
      maxLength: 5,
    })

    dialogState.value = '   '
    expect(submitDialog()).toBe(false)
    expect(dialogState.error).toBe('请填写内容')
    expect(dialogState.open).toBe(true)

    dialogState.value = '123456'
    expect(submitDialog()).toBe(false)
    expect(dialogState.error).toBe('最多 5 字')
    expect(dialogState.open).toBe(true)

    dialogState.value = '  同意  '
    expect(submitDialog()).toBe(true)
    await expect(pending).resolves.toBe('同意')
    expect(dialogState.open).toBe(false)
  })

  it('returns { value, checked } for promptWithCheckDialog and cancels superseded dialogs', async () => {
    const first = confirmDialog('先打开的弹窗')
    const second = promptWithCheckDialog({
      title: '拒绝指定订单',
      checkboxLabel: '同时屏蔽此老板',
      checkboxDefault: false,
    })

    await expect(first).resolves.toBe(false)
    dialogState.value = '时间冲突'
    dialogState.checked = true
    expect(submitDialog()).toBe(true)
    await expect(second).resolves.toEqual({ value: '时间冲突', checked: true })
  })
})
