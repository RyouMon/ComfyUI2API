import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, h, render } from '../../support/view.ts'

test('test_should_signal_dialog_when_trigger_is_closed', async () => {
  const { Dialog, DialogTrigger } = await load('components/ui/dialog.tsx')
  const html = render(h(Dialog, {}, h(DialogTrigger, {}, 'Open')))
  assert.match(html, /aria-haspopup="dialog"[^>]*aria-expanded="false"/)
})
