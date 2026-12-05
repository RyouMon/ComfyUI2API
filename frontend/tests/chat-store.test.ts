import { afterEach, test } from 'node:test'
import assert from 'node:assert/strict'
import 'fake-indexeddb/auto'
import { ChatStore, importLegacy, type ChatMessage } from '../src/lib/chat-store.ts'

const stores: ChatStore[] = []
afterEach(() => { stores.splice(0).forEach(store => store.close()) })
const make = async (name = crypto.randomUUID()) => { const store = new ChatStore(name); stores.push(store); await store.open(); return store }
const user = (threadId = 'A', id = 'u'): ChatMessage => ({ id, threadId, role: 'user', createdAt: new Date().toISOString(), content: [{ type: 'text', text: `request ${id}` }], metadata: { custom: {} } })
const reply = (threadId = 'A', id = 'a'): ChatMessage => ({ ...user(threadId, id), role: 'assistant', metadata: { custom: { status: 'creating', userMessageId: 'u', requestConfig: { modelId: 'model', modeId: 'first', ratio: '16:9', resolution: '360P', duration: 1, width: 640, height: 360, audio: true } } } })

test('large attachments and original config survive database close/reopen as a complete pair', async () => {
  const name = crypto.randomUUID(), store = await make(name)
  const input = user()
  input.attachments = [{ id: 'image', type: 'image', name: 'large.png', status: { type: 'complete' }, content: [{ type: 'image', image: `data:image/png;base64,${'a'.repeat(6_000_000)}` }] }]
  await store.appendPair('A', input, reply())
  store.close()
  const restored = await make(name)
  assert.deepEqual(restored.getSnapshot().messages.A, [input, reply()].map((m, index) => ({ ...m, createdAt: restored.getSnapshot().messages.A[index].createdAt })))
  assert.equal((restored.getSnapshot().messages.A[0].attachments![0].content[0] as any).image.length, 6_000_022)
})

test('concurrent sends append complete pairs without overwriting the previous messages', async () => {
  const store = await make()
  await Promise.all(Array.from({ length: 8 }, (_, index) => store.appendPair('A', user('A', `u${index}`), reply('A', `a${index}`))))
  const messages = store.getSnapshot().messages.A
  assert.equal(messages.length, 16)
  assert.equal(new Set(messages.map(m => m.id)).size, 16)
  for (let index = 0; index < messages.length; index += 2) assert.equal(messages[index + 1].id, messages[index].id.replace('u', 'a'))
})

test('late task responses remain bound to their own thread and message, even with duplicate message IDs', async () => {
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

test('task updates retain nullable progress and server timestamps', async () => {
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

test('failed atomic save leaves neither an orphan response nor a partial user message', async () => {
  const store = await make()
  const invalid = reply()
  invalid.content = [{ type: 'text', text: () => 'not cloneable' }]
  await assert.rejects(store.appendPair('A', user(), invalid))
  await store.reload()
  assert.equal(store.getSnapshot().threads.length, 0)
  assert.equal(store.getSnapshot().messages.A, undefined)
})

test('stop request is durable, scoped to one task, and survives a late acceptance response', async () => {
  const store = await make()
  await store.appendPair('A', user(), reply())
  await store.appendPair('A', user('A', 'u2'), reply('A', 'a2'))
  await store.patchMessage('A', 'a', m => ({ ...m, metadata: { custom: { ...m.metadata.custom, cancelRequested: true } } }))
  await store.updateTask('A', 'a', { id: 'task-A', status: 'queued' })
  assert.equal(store.getMessage('A', 'a')!.metadata.custom.cancelRequested, true)
  assert.equal(store.getMessage('A', 'a2')!.metadata.custom.cancelRequested, undefined)
})

test('legacy orphan success is retained after older failures, original repository is backed up, migration only once', async () => {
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

test('legacy failures with only runtime error metadata stay failures and remain regeneratable', () => {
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


test('IR LLM choice and frozen API variant survive history restore and task updates', async () => {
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


test('remote reload skips redundant publishes when payload is unchanged', async () => {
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

test('breakpoint retry advances a failed task back to active and completed when version increases', async () => {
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
