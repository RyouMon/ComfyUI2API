import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'

test('test_should_activate_default_panel_when_rendering_tabs', async () => {
  const { Tabs, TabsContent } = await load('components/ui/tabs.tsx')
  const html = render(h(Tabs, { defaultValue: 'settings' }, h(TabsContent, { value: 'settings' }, 'Configuration')))
  assert.match(html, /data-state="active"[^>]*>Configuration</)
})
