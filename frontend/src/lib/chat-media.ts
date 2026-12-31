export type ChatMediaSource = {
  kind: 'image' | 'video' | 'audio'
  name: string
  url: string
  mediaSha256?: string
  width?: number | null
  height?: number | null
}

export type PreviewVariant = 'attachment' | 'result'

const chatPath = /^\/admin\/chat\/sessions\/[^/]+\/messages\/[^/]+\/media\/.+$/
const taskPath = /^\/v1\/tasks\/[^/]+\/(inputs|outputs)\/[^/]+$/
const digestPattern = /^[a-f0-9]{64}$/
const maxAliases = 1024

function remember<T>(cache: Map<string, T>, key: string, value: T) {
  cache.delete(key)
  if (cache.size >= maxAliases) cache.delete(cache.keys().next().value!)
  cache.set(key, value)
}

function gatewayPath(url: string) {
  if (!url.startsWith('/') && !/^https?:\/\//i.test(url)) return
  try {
    const origin = window.location.origin
    const parsed = new URL(url, origin)
    if (parsed.origin === origin && !parsed.search && !parsed.hash) return parsed.pathname
  } catch {
    return
  }
}

// Keep only URL aliases, scoped to the mounted workspace. The browser coalesces
// requests for identical src values and manages the image bytes and eviction.
export class ChatPreviews {
  private readonly byDigest = new Map<string, string>()
  private readonly legacy = new Map<string, Promise<string | null>>()

  async resolve(source: Pick<ChatMediaSource, 'url' | 'kind' | 'mediaSha256'>, variant: PreviewVariant) {
    const path = gatewayPath(source.url)
    if (!path || source.kind === 'audio' || (source.kind === 'video' && variant === 'result')) return source.url
    if (taskPath.test(path)) return `${path}?preview=${variant}`
    if (!chatPath.test(path)) return source.url

    const digest = source.mediaSha256 || await this.legacyDigest(path)
    if (!digest || !digestPattern.test(digest)) return `${path}?preview=${variant}`
    const shared = this.byDigest.get(digest) ?? path
    remember(this.byDigest, digest, shared)
    return `${shared}?preview=${variant}&v=${digest}`
  }

  private legacyDigest(path: string) {
    const previous = this.legacy.get(path)
    if (previous) return previous
    const lookup = fetch(path, { method: 'HEAD' })
      .then((response) => response.ok ? response.headers.get('X-Media-SHA256') : null)
      .catch(() => null)
      .then((digest) => {
        if (!digest) this.legacy.delete(path)
        return digest
      })
    remember(this.legacy, path, lookup)
    return lookup
  }
}

const fallbackMime = { image: 'image/png', video: 'video/mp4', audio: 'audio/wav' }
const extensionMime: Record<string, string> = {
  png: 'image/png', jpg: 'image/jpeg', jpeg: 'image/jpeg', webp: 'image/webp', gif: 'image/gif',
  mp4: 'video/mp4', webm: 'video/webm', mov: 'video/quicktime',
  wav: 'audio/wav', mp3: 'audio/mpeg', ogg: 'audio/ogg', m4a: 'audio/mp4', flac: 'audio/flac',
}

// Both stored attachments (data/blob URLs) and generated outputs use the original bytes.
export async function loadChatMediaFile(source: ChatMediaSource, signal?: AbortSignal): Promise<File> {
  const response = await fetch(source.url, { signal })
  if (!response.ok) throw new Error(`无法读取素材（HTTP ${response.status}），请稍后重试。`)
  const blob = await response.blob()
  if (!blob.size) throw new Error('素材内容为空，无法下载或引用。')
  const declaredType = blob.type.split(';')[0].toLowerCase()
  const inferredType = extensionMime[source.name.split('.').pop()?.toLowerCase() || ''] || fallbackMime[source.kind]
  const type = !declaredType || declaredType === 'application/octet-stream' ? inferredType : declaredType
  if (!type.startsWith(`${source.kind}/`)) throw new Error('素材返回的文件类型不正确，请检查任务结果。')
  return new File([blob], source.name, { type })
}

export async function appendChatMediaReference(
  source: ChatMediaSource,
  target: { isCurrent: () => boolean; addAttachment: (file: File) => Promise<void> },
  signal?: AbortSignal,
): Promise<boolean> {
  const file = await loadChatMediaFile(source, signal)
  // A slow result download must never populate another conversation's composer.
  if (signal?.aborted || !target.isCurrent()) return false
  await target.addAttachment(file)
  return true
}
