import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../support/view.ts'

test('test_should_disable_login_when_password_is_empty', async () => {
  const { LoginScreen } = await load('app/LoginScreen.tsx')
  const html = render(h(LoginScreen, { onLogin: async () => null }))
  assert.match(html, /type="submit"[^>]*disabled=""/)
})
