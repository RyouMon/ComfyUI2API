import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'

test('test_should_preserve_line_breaks_when_rendering_a_prompt', async () => {
  const { Textarea } = await load('components/ui/textarea.tsx')
  const html = render(h(Textarea, { defaultValue: 'first\nsecond' }))
  assert.match(html, /first\nsecond/)
})
