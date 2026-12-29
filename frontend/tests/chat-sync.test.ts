import assert from 'node:assert/strict'
import { test } from 'node:test'
import { ChatStore } from '../src/lib/chat-store.ts'

function snapshot(status: string, version: number) {
  return {
    threads: [{ id: 'thread', messageIds: ['reply'] }],
    messages: [{
      id: 'reply',
      threadId: 'thread',
      role: 'assistant',
      metadata: { custom: { taskId: 't', status, version } },
    }],
  }
}

test('a slow background read cannot undo a completed task after a PATCH and refresh', async t => {
  const store = new ChatStore('shared', { remote: true })
  t.after(() => store.close())
  const running = snapshot('running', 2)
  const completed = snapshot('completed', 3)
  let server = running
  let finishBackgroundRead!: (response: Response) => void
  const delayed = new Promise<Response>(resolve => { finishBackgroundRead = resolve })
  let holdNext = false
  t.mock.method(globalThis, 'fetch', async (path: string, init?: RequestInit) => {
    if (init?.method === 'PATCH') {
      assert.equal(path, '/admin/chat/sessions/thread/messages/reply')
      assert.equal(JSON.parse(String(init.body)).message.metadata.custom.status, 'completed')
      server = completed
      return Response.json({ message: server.messages[0] })
    }
    assert.equal(path, '/admin/chat/state')
    if (holdNext) {
      holdNext = false
      return delayed
    }
    return Response.json(server)
  })
  await store.open()
  holdNext = true
  const pending = store.reload()
  await store.updateTask('thread', 'reply', { id: 't', status: 'completed', version: 3 })
  assert.equal(store.getMessage('thread', 'reply')?.metadata.custom.status, 'completed')
  finishBackgroundRead(Response.json(running))
  await pending
  assert.equal(store.getMessage('thread', 'reply')?.metadata.custom.status, 'completed')
})

test('a superseded failed read cannot mark a freshly synced store as offline', async t => {
  const store = new ChatStore('shared', { remote: true })
  t.after(() => store.close())
  let rejectRead!: (error: Error) => void
  const delayed = new Promise<Response>((_, reject) => { rejectRead = reject })
  let calls = 0
  t.mock.method(globalThis, 'fetch', async () => {
    calls++
    return calls === 2 ? delayed : Response.json(snapshot('running', calls))
  })
  await store.open()
  const pending = store.reload()
  await store.reload(true)
  rejectRead(new Error('temporary network failure'))
  await pending
  assert.equal(store.getSnapshot().error, undefined)
  assert.equal(store.getMessage('thread', 'reply')?.metadata.custom.version, 3)
})

test('a successful refresh clears a previous sync error even if the payload is unchanged', async t => {
  const store = new ChatStore('shared', { remote: true })
  t.after(() => store.close())
  let offline = false
  t.mock.method(globalThis, 'fetch', async () => {
    if (offline) throw new Error('offline')
    return Response.json(snapshot('running', 1))
  })
  await store.open()
  offline = true
  await assert.rejects(store.reload(), /offline/)
  assert.match(store.getSnapshot().error ?? '', /offline/)
  offline = false
  await store.reload()
  assert.equal(store.getSnapshot().error, undefined)
  assert.equal(store.getMessage('thread', 'reply')?.metadata.custom.version, 1)
})
