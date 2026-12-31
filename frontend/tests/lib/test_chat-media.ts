import { test } from 'node:test'
import assert from 'node:assert/strict'
import { appendChatMediaReference, ChatPreviews, loadChatMediaFile, type ChatMediaSource } from '../../src/lib/chat-media.ts'
import { stub } from '../support/view.ts'

const image: ChatMediaSource = { kind: 'image', name: '参考图.png', url: 'data:image/png;base64,AQIDBA==' }
const origin = 'https://gateway.test'
const attachment = (id: string) => `/admin/chat/sessions/one/messages/${id}/media/inputs/image-01.png`

test('test_should_use_preview_only_when_rendering_a_local_image', async t => {
  stub(t, 'window', { location: { origin } })
  const previews = new ChatPreviews()
  const url = '/v1/tasks/task-1/outputs/output-1'
  assert.equal(await previews.resolve({ ...image, url: origin + url }, 'result'), url + '?preview=result')
  const input = '/v1/tasks/task-1/inputs/image-1'
  assert.equal(await previews.resolve({ ...image, url: input }, 'attachment'), input + '?preview=attachment')
  for (const other of [image.url, 'blob:https://gateway.test/abc', '/other/image', 'https://cdn.test' + url, url + '?download=true']) {
    assert.equal(await previews.resolve({ ...image, url: other }, 'result'), other)
  }
})

test('test_should_share_one_preview_when_reusing_a_file_in_many_messages', async t => {
  stub(t, 'window', { location: { origin } })
  const fetchMock = t.mock.method(globalThis, 'fetch', async () => new Response(null))
  const previews = new ChatPreviews()
  const mediaSha256 = 'b'.repeat(64)
  const sources = Array.from({ length: 100 }, (_, i) => ({ ...image, url: attachment(String(i)), name: `${i}.png`, mediaSha256 }))
  const urls = await Promise.all(sources.map((source) => previews.resolve(source, 'attachment')))
  assert.equal(new Set(urls).size, 1)
  assert.equal(urls[0], attachment('0') + '?preview=attachment&v=' + mediaSha256)
  assert.notEqual(await previews.resolve({ ...sources[0], mediaSha256: 'c'.repeat(64) }, 'attachment'), urls[0])
  assert.notEqual(await new ChatPreviews().resolve(sources[1], 'attachment'), urls[0])
  assert.equal(fetchMock.mock.callCount(), 0)
  assert.equal(sources[1].url, attachment('1'))
})

test('test_should_merge_lookups_when_legacy_attachments_have_no_digest', async t => {
  stub(t, 'window', { location: { origin } })
  const previews = new ChatPreviews()
  const head = t.mock.method(globalThis, 'fetch', async () => new Response(null, { headers: { 'X-Media-SHA256': 'd'.repeat(64) } }))
  const urls = await Promise.all(['a', 'b', 'a'].map(id => previews.resolve({ ...image, url: attachment(id) }, 'attachment')))
  assert.equal(new Set(urls).size, 1)
  assert.equal(head.mock.callCount(), 2)
  assert.ok(head.mock.calls.every(call => call.arguments[1]?.method === 'HEAD'))
  assert.equal(await previews.resolve({ ...image, url: attachment('b') }, 'attachment'), urls[0])
  assert.equal(head.mock.callCount(), 2)
})

test('test_should_retry_identification_when_legacy_lookup_failed', async t => {
  stub(t, 'window', { location: { origin } })
  const previews = new ChatPreviews()
  const head = t.mock.method(globalThis, 'fetch', async () => new Response(null, { status: 405 }))
  const source = { kind: 'video' as const, url: attachment('old').replace('.png', '.mp4') }
  assert.equal(await previews.resolve(source, 'attachment'), source.url + '?preview=attachment')
  head.mock.mockImplementation(async () => new Response(null, { headers: { 'X-Media-SHA256': 'a'.repeat(64) } }))
  assert.equal(await previews.resolve(source, 'attachment'), source.url + '?preview=attachment&v=' + 'a'.repeat(64))
  assert.equal(await previews.resolve(source, 'result'), source.url)
})

test('test_should_preserve_bytes_when_restoring_inputs', async () => {
  for (const [kind, mime, extension] of [['image', 'image/png', 'png'], ['video', 'video/mp4', 'mp4'], ['audio', 'audio/wav', 'wav']] as const) {
    const file = await loadChatMediaFile({ kind, name: `素材.${extension}`, url: `data:${mime};base64,AQIDBA==` })
    assert.equal(file.name, `素材.${extension}`)
    assert.equal(file.type, mime)
    assert.deepEqual(new Uint8Array(await file.arrayBuffer()), new Uint8Array([1, 2, 3, 4]))
  }
})

test('test_should_create_file_when_referencing_output', async t => {
  t.mock.method(globalThis, 'fetch', async () => new Response(new Uint8Array([4, 3, 2, 1]), { headers: { 'Content-Type': 'application/octet-stream' } }))
  const file = await loadChatMediaFile({ kind: 'image', name: '生成结果.webp', url: '/v1/tasks/test/outputs/output-1' })
  assert.equal(file.name, '生成结果.webp')
  assert.equal(file.type, 'image/webp')
  assert.deepEqual(new Uint8Array(await file.arrayBuffer()), new Uint8Array([4, 3, 2, 1]))
})

test('test_should_reject_html_when_download_fails', async t => {
  const fetchMock = t.mock.method(globalThis, 'fetch', async () => new Response('', { status: 404 }))
  await assert.rejects(loadChatMediaFile(image), /HTTP 404/)
  fetchMock.mock.mockImplementation(async () => new Response('<html>Error</html>', { headers: { 'Content-Type': 'text/html' } }))
  await assert.rejects(loadChatMediaFile(image), /文件类型不正确/)
  fetchMock.mock.mockImplementation(async () => new Response('', { headers: { 'Content-Type': 'image/png' } }))
  await assert.rejects(loadChatMediaFile(image), /内容为空/)
})

test('test_should_append_file_when_attachments_exist', async () => {
  const existing = new File(['existing'], 'existing.png', { type: 'image/png' })
  const attachments = [existing]
  const result = await appendChatMediaReference(image, { isCurrent: () => true, addAttachment: async file => { attachments.push(file) } })
  assert.equal(result, true)
  assert.equal(attachments[0], existing)
  assert.equal(attachments[1].name, image.name)
  assert.equal(attachments.length, 2)
})

test('test_should_avoid_wrong_composer_when_thread_changes', async t => {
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
