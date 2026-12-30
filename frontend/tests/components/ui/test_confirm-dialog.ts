import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, probe } from '../../support/view.ts'

test('test_should_decline_superseded_confirmation_when_another_request_arrives', async () => {
  const { useConfirm } = await load('components/ui/confirm-dialog.tsx')
  const { confirm } = probe(useConfirm)
  const first = confirm({ title: 'First', description: 'Remove' })
  void confirm({ title: 'Second', description: 'Save' })
  assert.equal(await first, false)
})
