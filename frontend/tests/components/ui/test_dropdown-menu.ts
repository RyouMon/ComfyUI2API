import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'

test('test_should_signal_menu_when_trigger_is_closed', async () => {
  const { DropdownMenu, DropdownMenuTrigger } = await load('components/ui/dropdown-menu.tsx')
  const html = render(h(DropdownMenu, {}, h(DropdownMenuTrigger, {}, 'Open')))
  assert.match(html, /aria-haspopup="menu"[^>]*aria-expanded="false"/)
})
