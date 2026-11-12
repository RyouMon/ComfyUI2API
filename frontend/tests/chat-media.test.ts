import { test } from 'node:test'
import assert from 'node:assert/strict'
import { appendChatMediaReference, loadChatMediaFile, type ChatMediaSource } from '../src/lib/chat-media.ts'

const image: ChatMediaSource = { kind: 'image', name: '参考图.png', url: 'data:image/png;base64,AQIDBA==' }

test('stored image, video and audio attachments retain original bytes, names and media types', async () => {
  for (const [kind, mime, extension] of [['image', 'image/png', 'png'], ['video', 'video/mp4', 'mp4'], ['audio', 'audio/wav', 'wav']] as const) {
    const file = await loadChatMediaFile({ kind, name: `素材.${extension}`, url: `data:${mime};base64,AQIDBA==` })
    assert.equal(file.name, `素材.${extension}`)
    assert.equal(file.type, mime)
    assert.deepEqual(new Uint8Array(await file.arrayBuffer()), new Uint8Array([1, 2, 3, 4]))
  }
})

test('generated output becomes a usable File with its original name and type', async t => {
  t.mock.method(globalThis, 'fetch', async () => new Response(new Uint8Array([4, 3, 2, 1]), { headers: { 'Content-Type': 'application/octet-stream' } }))
  const file = await loadChatMediaFile({ kind: 'image', name: '生成结果.webp', url: '/v1/tasks/test/outputs/output-1' })
  assert.equal(file.name, '生成结果.webp')
  assert.equal(file.type, 'image/webp')
  assert.deepEqual(new Uint8Array(await file.arrayBuffer()), new Uint8Array([4, 3, 2, 1]))
})

test('missing outputs and HTML error pages never become image references', async t => {
  const fetchMock = t.mock.method(globalThis, 'fetch', async () => new Response('', { status: 404 }))
  await assert.rejects(loadChatMediaFile(image), /HTTP 404/)
  fetchMock.mock.mockImplementation(async () => new Response('<html>Error</html>', { headers: { 'Content-Type': 'text/html' } }))
  await assert.rejects(loadChatMediaFile(image), /文件类型不正确/)
  fetchMock.mock.mockImplementation(async () => new Response('', { headers: { 'Content-Type': 'image/png' } }))
  await assert.rejects(loadChatMediaFile(image), /内容为空/)
})

test('referencing appends the file without replacing existing attachments', async () => {
  const existing = new File(['existing'], 'existing.png', { type: 'image/png' })
  const attachments = [existing]
  const result = await appendChatMediaReference(image, { isCurrent: () => true, addAttachment: async file => { attachments.push(file) } })
  assert.equal(result, true)
  assert.equal(attachments[0], existing)
  assert.equal(attachments[1].name, image.name)
  assert.equal(attachments.length, 2)
})

test('switching conversations during an output download does not populate another composer', async t => {
  let release!: (response: Response) => void
  t.mock.method(globalThis, 'fetch', () => new Promise<Response>(resolve => { release = resolve }))
  let currentThread = 'original'
  const attachments: File[] = []
  const result = appendChatMediaReference(image, { isCurrent: () => currentThread === 'original', addAttachment: async file => { attachments.push(file) } })
  currentThread = 'other'
  release(new Response('image', { headers: { 'Content-Type': 'image/png' } }))
  assert.equal(await result, false)
  assert.equal(attachments.length, 0)
})
