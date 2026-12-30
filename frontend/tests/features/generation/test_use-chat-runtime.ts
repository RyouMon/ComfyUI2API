import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load, probe, stub } from '../../support/view.ts'

test('test_should_fall_back_to_empty_thread_when_storage_is_inaccessible', async (t) => {
  const { useChatThreads } = await load('features/generation/use-chat-runtime.ts')
  stub(t, 'window', {
    get sessionStorage() {
      throw Error('storage disabled')
    },
  })
  const result = probe(() => useChatThreads([], 1024))
  assert.equal(result.threadId, '')
  assert.match(result.makeDraftThread(), /^chat_/)
})
