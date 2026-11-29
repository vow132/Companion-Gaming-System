import { readFileSync } from 'node:fs'

import { compileScript, compileTemplate, parse } from '@vue/compiler-sfc'
import { describe, expect, it } from 'vitest'

function read(relativePath) {
  return readFileSync(new URL(relativePath, import.meta.url), 'utf8')
}

const sources = {
  LoginView: read('../LoginView.vue'),
  RegisterView: read('../RegisterView.vue'),
  AdminMailSettings: read('../../components/admin/AdminMailSettings.vue'),
}

describe('邮箱验证码相关页面', () => {
  for (const [name, source] of Object.entries(sources)) {
    it(`${name} compiles without SFC errors`, () => {
      const { descriptor, errors } = parse(source, { filename: `${name}.vue` })
      expect(errors).toEqual([])
      const script = compileScript(descriptor, { id: name })
      const template = compileTemplate({
        source: descriptor.template.content,
        filename: `${name}.vue`,
        id: name,
        compilerOptions: { bindingMetadata: script.bindings },
      })
      expect(template.errors).toEqual([])
    })
  }

  it('登录页：免登录天数跟随后台设置，验证码步骤可重发', () => {
    const source = sources.LoginView
    expect(source).toMatch(/\{\{ rememberDays \}\} 天内免登录/)
    expect(source).toMatch(/siteStore\.settings\.login_session_days/)
    expect(source).toMatch(/authStore\.login\(email\.value, password\.value, \{ remember: remember\.value \}\)/)
    expect(source).toMatch(/authStore\.verifyLogin\(challenge\.value\.token, code\.value/)
    expect(source).toMatch(/authStore\.resendLoginCode\(challenge\.value\.token\)/)
    expect(source).toMatch(/autocomplete="one-time-code"/)
    // 挑战过期回到密码步骤
    expect(source).toMatch(/result\.code === 'login_challenge_expired'/)
  })

  it('注册页：开启邮箱验证码时提交邮箱码而不是图形码', () => {
    const source = sources.RegisterView
    expect(source).toMatch(/siteStore\.settings\.register_email_code_required === true/)
    expect(source).toMatch(/authStore\.sendRegisterCode\(/)
    expect(source).toMatch(/emailCode: emailCodeRequired\.value \? emailCode\.value : ''/)
    expect(source).toMatch(/获取验证码/)
  })

  it('后台邮件设置：授权码留空保持、测试后才生效', () => {
    const source = sources.AdminMailSettings
    expect(source).toMatch(/api\.put\('\/admin\/mail\/settings', buildPayload\(\)\)/)
    expect(source).toMatch(/api\.post\('\/admin\/mail\/test'\)/)
    expect(source).toMatch(/smtp_password: passwordInput\.value \? passwordInput\.value : null/)
    expect(source).toMatch(/type="password"/)
  })
})
