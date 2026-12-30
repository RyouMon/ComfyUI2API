import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'

test('test_should_hide_hint_when_trigger_is_idle', async () => {
  const { Tooltip, TooltipTrigger, TooltipProvider } = await load('components/ui/tooltip.tsx')
  const html = render(h(TooltipProvider, {}, h(Tooltip, {}, h(TooltipTrigger, {}, 'Hint'))))
  assert.match(html, /data-state="closed"/)
})
