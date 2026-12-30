import { afterEach, test } from 'node:test'
import assert from 'node:assert/strict'
import 'fake-indexeddb/auto'
import type { GenerationModel } from '../src/lib/api.ts'
import { ChatStore, type ChatMessage, type ChatThread } from '../src/lib/chat-store.ts'
import { ChatJobs } from '../src/lib/chat-jobs.ts'

const originalFetch = globalThis.fetch
const activeJobs: ChatJobs[] = []
const activeStores: ChatStore[] = []

afterEach(() => {
  activeJobs.splice(0).forEach(j => j.stopAll())
  activeStores.splice(0).forEach(s => s.close())
  globalThis.fetch = originalFetch
})

const imageModel: GenerationModel = {
  id: 'minimax-h3-image',
  name: 'MiniMax H3 Image',
  enabled: true,
  context_ir_enabled: false,
  config_json: { media_type: 'image' },
  capabilities: {
    modes: [{ id: 'reference', label: '参考生图', request_mode: 'reference', images: 4, videos: 0, audios: 0 }],
    ratios: ['auto', '1:1'],
    resolutions: ['16MP'],
    duration: { min: 1, max: 1, step: 1 },
    audio: { toggle: false, default: false, description: '' },
    defaults: { mode: 'reference', ratio: 'auto', resolution: '16MP', duration: 1 },
  },
}

function makeRemoteChatServer(initialThreads: ChatThread[], initialMessages: ChatMessage[]) {
  const threads = structuredClone(initialThreads)
  const messages = new Map<string, ChatMessage>(initialMessages.map(m => [`${m.threadId}:${m.id}`, structuredClone(m)]))

  const statePayload = () => ({
    threads: structuredClone(threads),
    messages: Array.from(messages.values()).map(m => structuredClone(m)),
  })

  return {
    threads,
    messages,
    handleChatApi(url: string, init?: RequestInit): Response | undefined {
      if (url === '/admin/chat/state' && (!init?.method || init.method === 'GET')) {
        return new Response(JSON.stringify(statePayload()), { status: 200, headers: { 'Content-Type': 'application/json' } })
      }
      const patchMatch = url.match(/^\/admin\/chat\/sessions\/([^/]+)\/messages\/([^/]+)$/)
      if (patchMatch && init?.method === 'PATCH') {
        const [, threadId, messageId] = patchMatch.map(decodeURIComponent)
        const parsed = JSON.parse(String(init.body || '{}'))
        messages.set(`${threadId}:${messageId}`, structuredClone(parsed.message))
        return new Response(JSON.stringify({ ok: true }), { status: 200, headers: { 'Content-Type': 'application/json' } })
      }
      return undefined
    },
  }
}

function makePair(threadId = 'chat_t1', userId = 'u1', assistantId = 'a1') {
  const now = '2026-12-05T12:00:00.000Z'
  const thread: ChatThread = {
    id: threadId,
    title: 'test',
    status: 'regular',
    createdAt: now,
    updatedAt: now,
    messageIds: [userId, assistantId],
  }
  const user: ChatMessage = {
    id: userId,
    threadId,
    role: 'user',
    createdAt: now,
    content: [{ type: 'text', text: 'make a poster' }],
    attachments: [{
      id: 'att-1',
      type: 'image',
      name: 'ref.jpg',
      contentType: 'image/jpeg',
      status: { type: 'complete' },
      content: [{ type: 'image', image: `http://127.0.0.1:18889/admin/chat/sessions/${threadId}/messages/${userId}/media/inputs/image-01.jpg`, filename: 'ref.jpg' }],
    }],
    metadata: { custom: {} },
  }
  const assistant: ChatMessage = {
    id: assistantId,
    threadId,
    role: 'assistant',
    createdAt: now,
    content: [{ type: 'text', text: '正在提交生成请求…' }],
    status: { type: 'complete', reason: 'stop' },
    metadata: {
      custom: {
        status: 'creating',
        stage: 'creating',
        createdAt: now,
        userMessageId: userId,
        requestConfig: {
          modelId: 'minimax-h3-image',
          apiModelId: 'minimax-h3-image',
          contextIR: false,
          modeId: 'reference',
          ratio: 'auto',
          resolution: '16MP',
          duration: 1,
          width: 1024,
          height: 1024,
          audio: false,
        },
      },
    },
  }
  return { thread, user, assistant }
}

test('non-owner tab waits for grace window before submitting and skips POST once owner saves taskId', async () => {
  const { thread, user, assistant } = makePair()
  const server = makeRemoteChatServer([thread], [user, assistant])
  const calls: string[] = []
  let clock = 1_000_000

  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = init?.method || 'GET'
    calls.push(`${method} ${url}`)
    const chatRes = server.handleChatApi(url, init)
    if (chatRes) return chatRes
    if (url === '/v1/images/generations' && method === 'POST') {
      return new Response(JSON.stringify({ id: 'tsk_owner_1', status: 'queued', stage: 'queued', version: 1 }), { status: 202, headers: { 'Content-Type': 'application/json' } })
    }
    if (url === '/v1/tasks/tsk_owner_1' && method === 'GET') {
      return new Response(JSON.stringify({ id: 'tsk_owner_1', status: 'completed', stage: 'finished', progress: 100, version: 2 }), { status: 200, headers: { 'Content-Type': 'application/json' } })
    }
    throw new Error(`Unexpected fetch: ${method} ${url}`)
  }) as typeof fetch

  const ownerStore = new ChatStore('owner-store', { remote: true })
  const peerStore = new ChatStore('peer-store', { remote: true })
  activeStores.push(ownerStore, peerStore)
  await ownerStore.open()
  await peerStore.open()

  const peerJobs = new ChatJobs({ store: peerStore, now: () => clock, remoteTakeoverMs: 10_000, pollIntervalMs: 60_000 })
  const ownerJobs = new ChatJobs({ store: ownerStore, now: () => clock, remoteTakeoverMs: 10_000, pollIntervalMs: 60_000 })
  activeJobs.push(peerJobs, ownerJobs)
  peerJobs.configure([imageModel], 100 * 1024 * 1024)
  ownerJobs.configure([imageModel], 100 * 1024 * 1024)

  // Peer tab ticks immediately upon seeing the remote creating message -> MUST NOT POST yet.
  peerJobs.start()
  await peerJobs.tick()
  clock += 5_000
  await peerJobs.tick()
  assert.equal(calls.filter(c => c.startsWith('POST /v1/')).length, 0)

  // Owner tab claimed this submission locally -> submits immediately and writes taskId.
  ownerJobs.claimLocalSubmission('chat_t1', 'a1')
  ownerJobs.start()
  await ownerJobs.tick()
  assert.equal(calls.filter(c => c === 'POST /v1/images/generations').length, 1)
  assert.equal(server.messages.get('chat_t1:a1')?.metadata.custom.taskId, 'tsk_owner_1')
  assert.equal(server.messages.get('chat_t1:a1')?.metadata.custom.status, 'completed')

  // Even after grace window elapses, peer tab reloads state, sees taskId/completed, and never POSTs.
  clock += 15_000
  await peerJobs.tick()
  assert.equal(calls.filter(c => c === 'POST /v1/images/generations').length, 1)
})

test('non-owner tab safely takes over after grace window if owner crashed before submitting', async () => {
  const { thread, user, assistant } = makePair()
  const server = makeRemoteChatServer([thread], [user, assistant])
  let postCount = 0
  let clock = 2_000_000

  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = init?.method || 'GET'
    const chatRes = server.handleChatApi(url, init)
    if (chatRes) return chatRes
    if (url === '/v1/images/generations' && method === 'POST') {
      postCount += 1
      return new Response(JSON.stringify({ id: 'tsk_takeover', status: 'queued', stage: 'queued', version: 1 }), { status: 200, headers: { 'Content-Type': 'application/json' } })
    }
    if (url === '/v1/tasks/tsk_takeover' && method === 'GET') {
      return new Response(JSON.stringify({ id: 'tsk_takeover', status: 'completed', stage: 'finished', progress: 100, version: 2 }), { status: 200, headers: { 'Content-Type': 'application/json' } })
    }
    throw new Error(`Unexpected fetch: ${method} ${url}`)
  }) as typeof fetch

  const peerStore = new ChatStore('takeover-store', { remote: true })
  activeStores.push(peerStore)
  await peerStore.open()

  const peerJobs = new ChatJobs({ store: peerStore, now: () => clock, remoteTakeoverMs: 10_000, pollIntervalMs: 60_000 })
  activeJobs.push(peerJobs)
  peerJobs.configure([imageModel], 100 * 1024 * 1024)
  peerJobs.start()

  await peerJobs.tick()
  assert.equal(postCount, 0)

  clock += 10_001
  await peerJobs.tick()
  assert.equal(postCount, 1)
  assert.equal(peerStore.getMessage('chat_t1', 'a1')?.metadata.custom.taskId, 'tsk_takeover')
  assert.equal(peerStore.getMessage('chat_t1', 'a1')?.metadata.custom.status, 'completed')
})

test('409 conflict reloads remote state and adopts existing taskId instead of clobbering the message as failed', async () => {
  const { thread, user, assistant } = makePair()
  const server = makeRemoteChatServer([thread], [user, assistant])
  let clock = 3_000_000

  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = init?.method || 'GET'
    const chatRes = server.handleChatApi(url, init)
    if (chatRes) return chatRes
    if (url === '/v1/images/generations' && method === 'POST') {
      // Simulate another tab saving taskId to shared chat state right before this tab gets 409.
      const existing = server.messages.get('chat_t1:a1')!
      server.messages.set('chat_t1:a1', {
        ...existing,
        metadata: {
          ...existing.metadata,
          custom: { ...existing.metadata.custom, taskId: 'tsk_already_live', status: 'running', stage: 'generating', version: 2 },
        },
      })
      return new Response(
        JSON.stringify({ error: { code: 'IDEMPOTENCY_CONFLICT', message: '相同 Idempotency-Key 已用于不同的请求内容' } }),
        { status: 409, headers: { 'Content-Type': 'application/json' } },
      )
    }
    if (url === '/v1/tasks/tsk_already_live' && method === 'GET') {
      return new Response(
        JSON.stringify({ id: 'tsk_already_live', status: 'completed', stage: 'finished', progress: 100, version: 3 }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      )
    }
    throw new Error(`Unexpected fetch: ${method} ${url}`)
  }) as typeof fetch

  const store = new ChatStore('conflict-recovery-store', { remote: true })
  activeStores.push(store)
  await store.open()

  const jobs = new ChatJobs({ store, now: () => clock, remoteTakeoverMs: 0, pollIntervalMs: 60_000 })
  activeJobs.push(jobs)
  jobs.configure([imageModel], 100 * 1024 * 1024)
  jobs.claimLocalSubmission('chat_t1', 'a1')
  jobs.start()
  await jobs.tick()

  const finalMsg = store.getMessage('chat_t1', 'a1')!
  assert.equal(finalMsg.metadata.custom.taskId, 'tsk_already_live')
  assert.equal(finalMsg.metadata.custom.status, 'completed')
  assert.equal(finalMsg.metadata.custom.error, undefined)
})

test('pre-acceptance fail never overwrites a message that already received a taskId on the server', async () => {
  const { thread, user, assistant } = makePair()
  const server = makeRemoteChatServer([thread], [user, assistant])
  let clock = 4_000_000

  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    const method = init?.method || 'GET'
    const chatRes = server.handleChatApi(url, init)
    if (chatRes) return chatRes
    if (url === '/v1/images/generations' && method === 'POST') {
      // Simulate a 422 response while another tab simultaneously persisted taskId + completed.
      const existing = server.messages.get('chat_t1:a1')!
      server.messages.set('chat_t1:a1', {
        ...existing,
        metadata: {
          ...existing.metadata,
          custom: { ...existing.metadata.custom, taskId: 'tsk_winner', status: 'completed', stage: 'finished', version: 4 },
        },
      })
      return new Response(
        JSON.stringify({ error: { code: 'MODEL_CAPABILITY_MISMATCH', message: 'stale error' } }),
        { status: 422, headers: { 'Content-Type': 'application/json' } },
      )
    }
    throw new Error(`Unexpected fetch: ${method} ${url}`)
  }) as typeof fetch

  const store = new ChatStore('non-destructive-fail-store', { remote: true })
  activeStores.push(store)
  await store.open()

  const jobs = new ChatJobs({ store, now: () => clock, remoteTakeoverMs: 0, pollIntervalMs: 60_000 })
  activeJobs.push(jobs)
  jobs.configure([imageModel], 100 * 1024 * 1024)
  jobs.claimLocalSubmission('chat_t1', 'a1')
  jobs.start()
  await jobs.tick()

  const finalMsg = server.messages.get('chat_t1:a1')!
  assert.equal(finalMsg.metadata.custom.taskId, 'tsk_winner')
  assert.equal(finalMsg.metadata.custom.status, 'completed')
  assert.equal(finalMsg.metadata.custom.error, undefined)
})

test('stop from a peer preserves the pending 202 and cancels exactly once', async () => {
  const { thread, user, assistant } = makePair()
  const server = makeRemoteChatServer([thread], [user, assistant])
  const meta = () => server.messages.get(thread.id + ':' + assistant.id).metadata.custom

  const sent = Promise.withResolvers<void>()
  const accepted = Promise.withResolvers<Response>()
  const calls: string[] = []
  const originalFetch = globalThis.fetch
  globalThis.fetch = async (input, init) => {
    const path = String(input)
    const result = server.handleChatApi(path, init)
    if (result) return result
    calls.push((init?.method ?? 'GET') + ' ' + path)
    if (path === '/v1/images/generations') { sent.resolve(); return accepted.promise }
    if (path === '/v1/tasks/t/cancel') return Response.json({ id: 't', status: 'cancelled', version: 2 })
    if (path === '/v1/tasks/t') return Response.json({ id: 't', status: 'queued', version: 1 })
    throw new Error('Unexpected fetch ' + path)
  }

  let now = 0
  const stores = ['owner', 'peer'].map(id => new ChatStore(id, { remote: true }))
  const [owner, peer] = stores.map(store => new ChatJobs({ store, now: () => now, pollIntervalMs: 60_000 }))
  try {
    await Promise.all(stores.map(store => store.open()))
    for (const jobs of [owner, peer]) jobs.configure([imageModel], 10_000_000)
    owner.claimLocalSubmission(thread.id, assistant.id)
    owner.start()
    peer.start()
    await peer.tick()
    await sent.promise
    assert.deepEqual(calls, ['POST /v1/images/generations'])

    now = 12_000 // Beyond the 10 s takeover window while the owner's response is pending.
    await peer.stop(thread.id, assistant.id)
    await peer.tick()

    assert.notEqual(meta().status, 'cancelled')
    assert.equal(meta().cancelRequested,true)
    accepted.resolve(Response.json({ id: 't', status: 'queued', version: 1 }, { status: 202 }))
    await owner.tick()
    await peer.tick()
    assert.equal(meta().taskId,'t')
    assert.equal(meta().status,'cancelled')
    assert.deepEqual(calls,['POST /v1/images/generations','POST /v1/tasks/t/cancel'])
  } finally {
    owner.stopAll()
    peer.stopAll()
    stores.forEach(store => store.close())
    globalThis.fetch = originalFetch
  }
})

test('a stop before submission sends no generation request', async () => {
  const {thread,user,assistant} = makePair()
  const server = makeRemoteChatServer([thread],[user,assistant])
  const calls: string[] = []
  globalThis.fetch = async (input,init) => {
    const result = server.handleChatApi(String(input),init)
    if (result) return result
    calls.push(String(input))
    throw new Error('Unexpected fetch')
  }
  const store = new ChatStore('unsubmitted',{remote:true})
  activeStores.push(store)
  await store.open()
  const jobs = new ChatJobs({store})
  activeJobs.push(jobs)
  jobs.configure([imageModel],10_000_000)
  jobs.claimLocalSubmission(thread.id,assistant.id)
  await jobs.stop(thread.id,assistant.id)
  jobs.start()
  await jobs.tick()
  assert.equal(store.getMessage(thread.id,assistant.id)?.metadata.custom.status,'cancelled')
  assert.deepEqual(calls,[])
})
