import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'

test('test_should_label_trigger_when_theme_menu_closed', async () => {
  const { ThemeToggle } = await load('components/layout/ThemeToggle.tsx')
  const { TooltipProvider } = await load('components/ui/tooltip.tsx')
  const html = render(h(TooltipProvider, {}, h(ThemeToggle)))
  assert.match(html, /aria-label="主题设置"/)
})
