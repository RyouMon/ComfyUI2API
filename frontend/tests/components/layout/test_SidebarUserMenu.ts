import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'

test('test_should_render_authenticated_account_card_when_auth_is_required', async () => {
  const { SidebarUserMenu } = await load('components/layout/SidebarUserMenu.tsx')
  const html = render(h(SidebarUserMenu, { authRequired: true }))
  assert.match(html, /aria-label="打开用户菜单"/)
  assert.match(html, /管理员/)
  assert.match(html, /已登录/)
})

test('test_should_show_passwordless_status_when_auth_is_disabled', async () => {
  const { SidebarUserMenu } = await load('components/layout/SidebarUserMenu.tsx')
  const html = render(h(SidebarUserMenu, { authRequired: false }))
  assert.match(html, /免密访问/)
})
