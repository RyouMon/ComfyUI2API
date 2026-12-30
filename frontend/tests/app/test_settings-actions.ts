import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load } from '../support/view.ts'

test('test_should_cancel_removal_when_confirmation_declined', async (t) => {
  const { settingsActions } = await load('app/settings-actions.ts')
  const request = t.mock.method(globalThis, 'fetch', async () => Response.json({}))
  const actions = settingsActions(
    async () => assert.fail('unexpected refresh'),
    async () => false,
  )
  assert.equal(await actions.remove('/admin/models', 'one', 'First'), false)
  assert.equal(request.mock.callCount(), 0)
})
