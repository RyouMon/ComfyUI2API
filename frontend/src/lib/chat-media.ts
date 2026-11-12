export type ChatMediaSource = {
  kind: 'image' | 'video' | 'audio'
  name: string
  url: string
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
