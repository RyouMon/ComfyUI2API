import { useEffect, useState } from 'react'
import { AttachmentPrimitive, type Attachment, type AttachmentAdapter, type CompleteAttachment, type PendingAttachment } from '@assistant-ui/react'
import { ChatMedia } from './ChatMedia'
import { AudioLines, Film, ImageIcon, Loader2, Paperclip, X } from 'lucide-react'
import { type GenerationModel } from '@/lib/api'
import { modelMediaAccept } from '@/lib/generation-input'
import { cn } from '@/lib/utils'
import { createId } from '@/lib/ids'
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip'

type MediaKind = 'image' | 'video' | 'audio'

const knownMime: Record<string, string> = {
  png: 'image/png',
  jpg: 'image/jpeg',
  jpeg: 'image/jpeg',
  webp: 'image/webp',
  gif: 'image/gif',
  mp4: 'video/mp4',
  mov: 'video/quicktime',
  webm: 'video/webm',
  m4v: 'video/x-m4v',
  wav: 'audio/wav',
  mp3: 'audio/mpeg',
  ogg: 'audio/ogg',
  m4a: 'audio/mp4',
  flac: 'audio/flac',
}

export const mimeOf = (file: File) => file.type || knownMime[file.name.split('.').pop()?.toLowerCase() || ''] || 'application/octet-stream'

export const mediaKindOf = (mime: string): MediaKind | null => {
  const kind = mime.split('/')[0]
  return kind === 'image' || kind === 'video' || kind === 'audio' ? kind : null
}

export const labelForKind = (kind: MediaKind) => ({ image: '图片', video: '视频', audio: '音频' })[kind]

export class MediaAttachmentAdapter implements AttachmentAdapter {
  constructor(private getModel: () => GenerationModel | undefined) {}
  get accept() {
    return modelMediaAccept(this.getModel())
  }

  async add({ file }: { file: File }): Promise<PendingAttachment> {
    const kind = mediaKindOf(mimeOf(file))
    if (!kind) throw new Error(`${file.name} 不是支持的图片、视频或音频文件`)
    return {
      id: createId(),
      type: kind === 'image' ? 'image' : 'file',
      name: file.name,
      contentType: mimeOf(file),
      file,
      status: { type: 'requires-action', reason: 'composer-send' },
    }
  }

  async send(attachment: PendingAttachment, options?: { signal?: AbortSignal }): Promise<CompleteAttachment> {
    const dataUrl = await readDataUrl(attachment.file, options?.signal)
    const kind = mediaKindOf(attachment.contentType || mimeOf(attachment.file)) || 'file'
    const part =
      kind === 'image'
        ? { type: 'image' as const, image: dataUrl, filename: attachment.name }
        : { type: 'file' as const, data: dataUrl, mimeType: attachment.contentType || mimeOf(attachment.file), filename: attachment.name }
    return { ...attachment, status: { type: 'complete' }, content: [part] }
  }

  async remove(_attachment: Attachment) {
    // Local files are held by the browser and need no remote cleanup.
  }
}

function readDataUrl(file: File, signal?: AbortSignal) {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader()
    const abort = () => {
      reader.abort()
      reject(new DOMException('文件读取已取消', 'AbortError'))
    }
    reader.onload = () => {
      signal?.removeEventListener('abort', abort)
      resolve(String(reader.result))
    }
    reader.onerror = () => {
      signal?.removeEventListener('abort', abort)
      reject(new Error(`无法读取 ${file.name}`))
    }
    signal?.addEventListener('abort', abort, { once: true })
    if (signal?.aborted) abort()
    else reader.readAsDataURL(file)
  })
}

function useAttachmentPreview(attachment: Attachment, kind: MediaKind | null) {
  const [url, setUrl] = useState<string>()
  const file = kind && attachment.file instanceof Blob ? attachment.file : undefined

  useEffect(() => {
    if (!file) return
    const objectUrl = URL.createObjectURL(file)
    setUrl(objectUrl)
    return () => {
      URL.revokeObjectURL(objectUrl)
      setUrl(undefined)
    }
  }, [file])

  const part = attachment.content?.find((item) => item.type === 'image' || item.type === 'file')
  if (file || !part) return { url }
  const data = part.type === 'image' ? part.image : part.data
  const mediaSha256 = 'mediaSha256' in part && typeof part.mediaSha256 === 'string' ? part.mediaSha256 : undefined
  return { url: typeof data === 'string' ? data : undefined, mediaSha256 }
}

type AttachmentPreviewProps = {
  attachment: Attachment
  removable?: boolean
  variant?: 'composer' | 'message'
  incompatible?: boolean
  incompatibleReason?: string
}

export function AttachmentPreview({
  attachment,
  removable = false,
  variant = 'composer',
  incompatible = false,
  incompatibleReason,
}: AttachmentPreviewProps) {
  const kind = mediaKindOf(attachment.contentType || '') || (attachment.type === 'image' ? 'image' : null)
  const { url, mediaSha256 } = useAttachmentPreview(attachment, kind)
  const { detail, Icon } = attachmentInfo(kind, attachment)

  if (variant === 'message') {
    return (
      <AttachmentPrimitive.Root className="relative w-44 shrink-0" aria-label={detail}>
        {url && kind ? (
          <ChatMedia source={{ kind, name: attachment.name, url, mediaSha256 }} variant="attachment" />
        ) : (
          <div className="flex aspect-[4/3] items-center justify-center rounded-xl bg-muted/20">
            <Icon className="size-8" />
          </div>
        )}
        {attachment.status.type === 'running' && (
          <div className="absolute inset-0 flex items-center justify-center bg-primary/40">
            <Loader2 className="size-5 animate-spin" />
          </div>
        )}
      </AttachmentPrimitive.Root>
    )
  }

  const card = attachmentCard({ incompatible, attachment, detail, url, kind, Icon, removable })

  if (!incompatible || !incompatibleReason) return card
  return (
    <TooltipProvider delayDuration={250}>
      <Tooltip>
        <TooltipTrigger asChild>{card}</TooltipTrigger>
        <TooltipContent side="top" align="start" className="max-w-72 leading-5">
          {incompatibleReason}
        </TooltipContent>
      </Tooltip>
    </TooltipProvider>
  )
}

type AttachmentCardOptions = {
  incompatible: boolean
  attachment: Attachment
  detail: string
  url: string | undefined
  kind: MediaKind | null
  Icon: typeof ImageIcon
  removable: boolean
}

function attachmentCard({ incompatible, attachment, detail, url, kind, Icon, removable }: AttachmentCardOptions) {
  return (
    <AttachmentPrimitive.Root
      className={cn(
        'group relative flex min-w-0 items-center gap-2 rounded-2xl border border-border/80 bg-muted/30 p-1.5 pr-2.5 transition-colors hover:bg-muted/60',
        incompatible && 'border-destructive-border bg-destructive-surface ring-1 ring-destructive/15',
      )}
      aria-label={incompatible ? `${attachment.name} · 当前模式不支持` : detail}
    >
      <div className="relative flex size-12 shrink-0 items-center justify-center overflow-hidden rounded-xl bg-muted text-muted-foreground">
        {url && kind === 'image' ? (
          <img src={url} alt="" loading="lazy" decoding="async" className="size-full object-cover" />
        ) : url && kind === 'video' ? (
          <video src={url} muted preload="metadata" className="size-full object-cover" />
        ) : (
          <Icon className="size-5" />
        )}
        {attachment.status.type === 'running' && (
          <div className="absolute inset-0 flex items-center justify-center bg-background/70">
            <Loader2 className="size-4 animate-spin text-primary" />
          </div>
        )}
      </div>
      <div className="min-w-0 max-w-40 leading-tight">
        <p className="truncate text-xs font-medium">{attachment.name}</p>
        <p className="mt-1 text-[11px] text-muted-foreground">{kind ? labelForKind(kind) : '素材'}</p>
      </div>
      {removable && (
        <AttachmentPrimitive.Remove asChild>
          <button
            type="button"
            aria-label={`移除 ${attachment.name}`}
            title={`移除 ${attachment.name}`}
            className="relative -right-1 -top-1 ml-0.5 flex size-6 shrink-0 items-center justify-center rounded-full border bg-background text-muted-foreground shadow-sm transition-colors after:absolute after:-inset-2 hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            <X className="size-3.5" aria-hidden="true" />
          </button>
        </AttachmentPrimitive.Remove>
      )}
    </AttachmentPrimitive.Root>
  )
}

function attachmentInfo(kind: MediaKind | null, attachment: Attachment) {
  const Icon = kind === 'image' ? ImageIcon : kind === 'video' ? Film : kind === 'audio' ? AudioLines : Paperclip
  const detail = `${attachment.name} · ${kind ? labelForKind(kind) : '素材'}`
  return { detail, Icon }
}
