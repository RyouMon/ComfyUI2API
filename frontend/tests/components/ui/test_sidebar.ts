import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'

test('test_should_expose_collapsed_state_when_default_closed', async () => {
  const { SidebarProvider, Sidebar } = await load('components/ui/sidebar.tsx')
  const html = render(h(SidebarProvider, { defaultOpen: false }, h(Sidebar)))
  assert.match(html, /data-state="collapsed"/)
})
