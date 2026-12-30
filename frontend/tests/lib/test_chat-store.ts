import { afterEach, test } from 'node:test'
import assert from 'node:assert/strict'
import 'fake-indexeddb/auto'
import { ChatStore, importLegacy, type ChatMessage } from '../../src/lib/chat-store.ts'

const stores: ChatStore[] = []
afterEach(() => { stores.splice(0).forEach(store => store.close()) })
const make = async (name = crypto.randomUUID()) => { const store = new ChatStore(name); stores.push(store); await store.open(); return store }
const user = (threadId = 'A', id = 'u'): ChatMessage => ({ id, threadId, role: 'user', createdAt: new Date().toISOString(), content: [{ type: 'text', text: `request ${id}` }], metadata: { custom: {} } })
const reply = (threadId = 'A', id = 'a'): ChatMessage => ({ ...user(threadId, id), role: 'assistant', metadata: { custom: { status: 'creating', userMessageId: 'u', requestConfig: { modelId: 'model', modeId: 'first', ratio: '16:9', resolution: '360P', duration: 1, width: 640, height: 360, audio: true } } } })

test('test_should_retain_pair_when_reopening_database', async () => {
  const name = crypto.randomUUID(), store = await make(name)
  const input = user()
  input.attachments = [{ id: 'image', type: 'image', name: 'large.png', status: { type: 'complete' }, content: [{ type: 'image', image: `data:image/png;base64,${'a'.repeat(6_000_000)}` }] }]
  await store.appendPair('A', input, reply())
  store.close()
  const restored = await make(name)
  assert.deepEqual(restored.getSnapshot().messages.A, [input, reply()].map((m, index) => ({ ...m, createdAt: restored.getSnapshot().messages.A[index].createdAt })))
  assert.equal((restored.getSnapshot().messages.A[0].attachments![0].content[0] as any).image.length, 6_000_022)
})

test('test_should_append_pairs_when_sending_concurrently', async () => {
  const store = await make()
  await Promise.all(Array.from({ length: 8 }, (_, index) => store.appendPair('A', user('A', `u${index}`), reply('A', `a${index}`))))
  const messages = store.getSnapshot().messages.A
  assert.equal(messages.length, 16)
  assert.equal(new Set(messages.map(m => m.id)).size, 16)
  for (let index = 0; index < messages.length; index += 2) assert.equal(messages[index + 1].id, messages[index].id.replace('u', 'a'))
})

test('test_should_scope_late_results_when_message_ids_collide', async () => {
  const store = await make()
  await store.appendPair('A', user('A'), reply('A'))
  await store.appendPair('B', user('B'), reply('B'))
  await store.updateTask('B', 'a', { id: 'task-B', status: 'completed', video_url: '/B.mp4' })
  await store.updateTask('A', 'a', { id: 'task-A', status: 'completed', video_url: '/A.mp4' })
  await store.updateTask('A', 'a', { id: 'task-B', status: 'failed' })
  await store.updateTask('A', 'a', { id: 'task-A', status: 'in_progress' })
  await store.updateTask('A', 'a', { id: 'task-A', status: 'failed' })
  assert.equal(store.getMessage('A', 'a')!.metadata.custom.videoUrl, '/A.mp4')
  assert.equal(store.getMessage('B', 'a')!.metadata.custom.videoUrl, '/B.mp4')
  assert.equal(store.getMessage('A', 'a')!.metadata.custom.status, 'completed')
})

test('test_should_retain_nullable_progress_when_updating_task', async () => {
  const store = await make()
  await store.appendPair('A', user(), reply())
  await store.updateTask('A', 'a', {
    id: 'task-A',
    status: 'queued',
    stage: 'queued',
    progress: 0,
    version: 2,
    created_at: '2026-11-23T12:00:00Z',
    updated_at: '2026-11-23T12:00:03Z',
  })
  const queued = store.getMessage('A', 'a')!.metadata.custom
  assert.equal(queued.progress, null)
  assert.equal(queued.createdAt, '2026-11-23T12:00:00Z')
  assert.equal(queued.updatedAt, '2026-11-23T12:00:03Z')
  await store.updateTask('A', 'a', {
    id: 'task-A',
    status: 'completed',
    stage: 'finished',
    progress: 100,
    version: 3,
    updated_at: '2026-11-23T12:01:00Z',
    finished_at: '2026-11-23T12:01:00Z',
  })
  const completed = store.getMessage('A', 'a')!.metadata.custom
  assert.equal(completed.progress, 100)
  assert.equal(completed.finishedAt, '2026-11-23T12:01:00Z')
})

test('test_should_roll_back_pair_when_atomic_save_fails', async () => {
  const store = await make()
  const invalid = reply()
  invalid.content = [{ type: 'text', text: () => 'not cloneable' }]
  await assert.rejects(store.appendPair('A', user(), invalid))
  await store.reload()
  assert.equal(store.getSnapshot().threads.length, 0)
  assert.equal(store.getSnapshot().messages.A, undefined)
})

test('test_should_keep_stop_when_acceptance_is_late', async () => {
  const store = await make()
  await store.appendPair('A', user(), reply())
  await store.appendPair('A', user('A', 'u2'), reply('A', 'a2'))
  await store.patchMessage('A', 'a', m => ({ ...m, metadata: { custom: { ...m.metadata.custom, cancelRequested: true } } }))
  await store.updateTask('A', 'a', { id: 'task-A', status: 'queued' })
  assert.equal(store.getMessage('A', 'a')!.metadata.custom.cancelRequested, true)
  assert.equal(store.getMessage('A', 'a2')!.metadata.custom.cancelRequested, undefined)
})

test('test_should_back_up_once_when_migrating_orphans', async () => {
  const prefix = 'media-gateway:assistant-threads:'
  const raw = {
    [`${prefix}threads`]: JSON.stringify([{ id: 'A', title: 'original title' }]),
    [`${prefix}messages:A`]: JSON.stringify({ headId: 'new', messages: [
      { parentId: null, message: user() },
      { parentId: 'u', message: { ...reply(), metadata: { custom: { status: 'failed' } } } },
      { parentId: 'missing-user', message: { ...reply('A', 'new'), metadata: { custom: { taskId: 'success', status: 'completed', videoUrl: '/success.mp4' } } } },
    ] }),
  }
  const imported = importLegacy(raw)
  assert.deepEqual(imported.threads[0].messageIds, ['u', 'a', 'missing-user', 'new'])
  assert.equal(imported.messages.at(-1)!.metadata.custom.taskId, 'success')
  const name = crypto.randomUUID(), store = new ChatStore(name)
  stores.push(store)
  const keys = Object.keys(raw)
  await store.open({ length: keys.length, key: i => keys[i], getItem: key => raw[key as keyof typeof raw] })
  assert.equal(store.getSnapshot().messages.A.length, 4)
  await store.appendPair('A', user('A', 'u3'), reply('A', 'a3'))
  store.close()
  const reopened = new ChatStore(name)
  stores.push(reopened)
  await reopened.open({ length: keys.length, key: i => keys[i], getItem: key => raw[key as keyof typeof raw] })
  assert.equal(reopened.getSnapshot().messages.A.length, 6)
  assert.equal(reopened.getMessage('A', 'new')!.metadata.custom.videoUrl, '/success.mp4')
})

test('test_should_keep_errors_when_migrating_failures', () => {
  const prefix = 'media-gateway:assistant-threads:'
  const raw = { [`${prefix}messages:A`]: JSON.stringify({ messages: [
    { parentId: null, message: user() },
    { parentId: 'u', message: { ...reply(), content: [], metadata: { custom: {} }, status: { type: 'incomplete', reason: 'error', error: { message: '当前模式需要 1 张图片' } } } },
  ] }) }
  const messages = importLegacy(raw).messages
  assert.equal(messages[1].metadata.custom.status, 'failed')
  assert.equal(messages[1].metadata.custom.userMessageId, 'u')
  assert.match(messages[1].content[0].text, /当前模式需要 1 张图片/)
})


test('test_should_restore_ir_variant_when_updating_history', async () => {
  const name=crypto.randomUUID(), store=await make(name)
  const response=reply()
  response.metadata.custom.requestConfig={...response.metadata.custom.requestConfig!,irProviderId:'local',apiModelId:'model:ir:local'}
  await store.appendPair('A',user(),response)
  store.close()
  const restored=await make(name)
  const config=restored.getSnapshot().messages.A[1].metadata.custom.requestConfig!
  assert.equal(config.irProviderId,'local')
  assert.equal(config.apiModelId,'model:ir:local')
})


test('test_should_skip_publish_when_snapshot_is_unchanged', async () => {
  const originalFetch = globalThis.fetch
  const payload = JSON.stringify({ threads: [{ id: 'T1', title: 'demo', status: 'regular', createdAt: '2026-11-24T00:00:00Z', updatedAt: '2026-11-24T00:00:00Z', messageIds: [] }], messages: [] })
  globalThis.fetch = (async () => new Response(payload, { status: 200, headers: { 'Content-Type': 'application/json' } })) as typeof fetch
  try {
    const store = new ChatStore('remote-dedupe-test', { remote: true })
    stores.push(store)
    let notifications = 0
    store.subscribe(() => { notifications += 1 })
    await store.open()
    const firstSnapshot = store.getSnapshot()
    assert.equal(notifications, 1)
    await store.reload()
    assert.equal(notifications, 1)
    assert.equal(store.getSnapshot(), firstSnapshot)
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('test_should_advance_retry_when_version_increases', async () => {
  const store = await make()
  await store.appendPair('A', user(), reply())
  await store.updateTask('A', 'a', {
    id: 'task-retry',
    status: 'failed',
    stage: 'finished',
    version: 4,
    error: { code: 'COMFYUI_UNAVAILABLE', message: '无法连接 ComfyUI', retryable: true },
    finished_at: '2026-12-05T10:00:00Z',
    updated_at: '2026-12-05T10:00:00Z',
  })
  assert.equal(store.getMessage('A', 'a')!.metadata.custom.status, 'failed')
  assert.equal(store.getMessage('A', 'a')!.metadata.custom.error, '无法连接 ComfyUI')

  // Stale response with same/older version cannot overwrite the failure.
  await store.updateTask('A', 'a', { id: 'task-retry', status: 'running', stage: 'generating', version: 4 })
  assert.equal(store.getMessage('A', 'a')!.metadata.custom.status, 'failed')

  // Retry advances server version -> clears failure & resumes tracking.
  await store.updateTask('A', 'a', {
    id: 'task-retry',
    status: 'queued',
    stage: 'queued',
    version: 5,
    progress: null,
    finished_at: null,
    error: null,
    updated_at: '2026-12-05T10:01:00Z',
  })
  const resumed = store.getMessage('A', 'a')!.metadata.custom
  assert.equal(resumed.status, 'queued')
  assert.equal(resumed.version, 5)
  assert.equal(resumed.error, undefined)
  assert.equal(resumed.finishedAt, undefined)

  await store.updateTask('A', 'a', {
    id: 'task-retry',
    status: 'completed',
    stage: 'finished',
    progress: 100,
    version: 6,
    outputs: [{ id: 'output-1', type: 'image', url: '/v1/tasks/task-retry/outputs/output-1', filename: 'out.png' }],
    finished_at: '2026-12-05T10:01:15Z',
    updated_at: '2026-12-05T10:01:15Z',
  })
  const done = store.getMessage('A', 'a')!.metadata.custom
  assert.equal(done.status, 'completed')
  assert.equal(done.outputs?.length, 1)
})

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

test('test_should_ignore_stale_read_when_patch_completes', async t => {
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

test('test_should_ignore_old_errors_when_new_snapshot_arrives', async t => {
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

test('test_should_clear_sync_error_when_content_unchanged', async t => {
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
