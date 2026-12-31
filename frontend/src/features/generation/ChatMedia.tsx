import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { useAui } from '@assistant-ui/react'
import { AudioLines, Download, Expand, Loader2, Plus } from 'lucide-react'
import { toast } from 'sonner'
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog'
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip'
import { appendChatMediaReference, ChatPreviews, loadChatMediaFile, type ChatMediaSource, type PreviewVariant } from '@/lib/chat-media'
import { cn } from '@/lib/utils'

type Props = { source: ChatMediaSource; variant?: PreviewVariant }

const previewLabels = { image: '查看原图', video: '查看视频', audio: '播放音频' }
const PreviewContext = createContext<ReturnType<typeof createPreviewContext> | null>(null)

function createPreviewContext() {
  const pending = new WeakMap<Element, () => void>()
  let observer: IntersectionObserver | undefined
  function observe(target: Element, show: () => void) {
    observer ??= new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) pending.get(entry.target)?.()
        }
      },
      { root: target.closest('[data-chat-viewport]'), rootMargin: '320px 0px' },
    )
    pending.set(target, show)
    observer.observe(target)
    return () => {
      observer?.unobserve(target)
      pending.delete(target)
    }
  }
  return { previews: new ChatPreviews(), observe }
}

export function ChatPreviewProvider({ children }: { children: ReactNode }) {
  const [context] = useState(createPreviewContext)
  return <PreviewContext.Provider value={context}>{children}</PreviewContext.Provider>
}

function useNearViewport() {
  const context = useContext(PreviewContext)
  const ref = useRef<HTMLDivElement>(null)
  const [ready, setReady] = useState(() => !context || typeof IntersectionObserver === 'undefined')
  useEffect(() => {
    const target = ref.current
    if (ready || !target) return
    return context?.observe(target, () => setReady(true))
  }, [context, ready])
  return { ref, ready, onFocus: () => setReady(true) }
}

export function ChatMedia({ source, variant = 'result' }: Props) {
  const { ref, ready, onFocus } = useNearViewport()
  return (
    <div
      ref={ref}
      onFocus={onFocus}
      data-chat-media={source.kind}
      data-media-name={source.name}
      className={cn(
        'group/media relative overflow-hidden rounded-xl bg-muted/20',
        variant === 'attachment' && 'aspect-[4/3] w-44 ring-1 ring-border/30',
      )}
    >
      <MediaContent key={source.url} source={source} variant={variant} ready={ready} />
    </div>
  )
}

function MediaContent({ source, variant, ready }: Required<Props> & { ready: boolean }) {
  const aui = useAui()
  const [thumbnail, setThumbnail] = useThumbnail(source, variant, ready)
  const [previewOpen, setPreviewOpen] = useState(false)
  const [busy, setBusy] = useState<'download' | 'reference' | null>(null)
  const operation = useRef<AbortController | null>(null)
  const alive = useRef(true)
  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
      operation.current?.abort()
    }
  }, [])

  const runAction = async (action: 'download' | 'reference') => {
    if (operation.current) return
    const controller = new AbortController()
    operation.current = controller
    setBusy(action)
    const threadId = aui.threads.getState().mainThreadId
    // Explicitly use the thread composer, never a message's edit composer.
    const composer = aui.thread().composer()
    try {
      if (action === 'reference') {
        await addToComposer({ source, alive, aui, threadId, composer, controller })
      } else {
        await downloadMedia(source, controller, alive)
      }
    } catch (error) {
      if (alive.current && !controller.signal.aborted)
        toast.error(action === 'reference' ? '引用失败' : '下载失败', { description: error instanceof Error ? error.message : String(error) })
    } finally {
      if (operation.current === controller) operation.current = null
      if (alive.current) setBusy(null)
    }
  }

  const previewLabel = previewLabels[source.kind]
  return (
    <>
      {variant === 'result' && source.kind === 'video' ? (
        <video
          controls
          preload={ready ? 'metadata' : 'none'}
          src={source.url}
          aria-label={source.name}
          width={source.width ?? undefined}
          height={source.height ?? undefined}
          className="max-h-[520px] w-full rounded-xl bg-black"
        />
      ) : variant === 'result' && source.kind === 'audio' ? (
        <div className="px-3 pb-3 pt-14">
          <audio controls preload={ready ? 'metadata' : 'none'} src={source.url} aria-label={source.name} className="w-full" />
        </div>
      ) : (
        <button
          type="button"
          aria-label={`${previewLabel} ${source.name}`}
          title={source.name}
          onClick={() => setPreviewOpen(true)}
          className="block size-full cursor-zoom-in focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring"
        >
          <MediaThumbnail source={source} variant={variant} src={thumbnail} onError={() => setThumbnail(source.url)} />
        </button>
      )}
      {ready && (
        <TooltipProvider delayDuration={150}>
          <div
            role="toolbar"
            aria-label={`${source.name} 素材操作`}
            className="pointer-events-none absolute right-2 top-2 z-10 inline-flex items-center gap-0.5 rounded-xl border border-border/50 bg-background/95 p-1 text-foreground opacity-0 shadow-sm backdrop-blur transition-opacity group-hover/media:pointer-events-auto group-hover/media:opacity-100 group-focus-within/media:pointer-events-auto group-focus-within/media:opacity-100 [@media(hover:none)]:pointer-events-auto [@media(hover:none)]:opacity-100"
          >
            {(
              [
                { id: 'preview', label: previewLabel, Icon: Expand, onClick: () => setPreviewOpen(true) },
                { id: 'download', label: '下载', Icon: Download, onClick: () => void runAction('download') },
                { id: 'reference', label: '引用', Icon: Plus, onClick: () => void runAction('reference') },
              ] as const
            ).map(({ id, label, Icon, onClick }) => (
              <Tooltip key={id}>
                <TooltipTrigger asChild>
                  <button
                    type="button"
                    aria-label={`${label} ${source.name}`}
                    onClick={onClick}
                    disabled={id !== 'preview' && busy !== null}
                    className="flex size-8 items-center justify-center rounded-lg transition-colors hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:cursor-wait disabled:opacity-50"
                  >
                    {busy === id ? <Loader2 className="size-4 animate-spin" /> : <Icon className="size-4" />}
                  </button>
                </TooltipTrigger>
                <TooltipContent side="bottom">{label}</TooltipContent>
              </Tooltip>
            ))}
          </div>
        </TooltipProvider>
      )}
      {ready && renderPreviewDialog(previewOpen, setPreviewOpen, source, thumbnail)}
    </>
  )
}

function renderPreviewDialog(
  previewOpen: boolean,
  setPreviewOpen: React.Dispatch<React.SetStateAction<boolean>>,
  source: ChatMediaSource,
  thumbnail?: string,
) {
  return (
    <Dialog open={previewOpen} onOpenChange={setPreviewOpen}>
      <DialogContent
        aria-describedby={undefined}
        className="flex max-h-[94svh] w-[calc(100vw-24px)] max-w-6xl flex-col gap-3 overflow-hidden rounded-2xl p-3 sm:p-4"
      >
        <DialogTitle className="truncate pr-9 text-left text-sm font-medium" title={source.name}>
          {source.name}
        </DialogTitle>
        <div className="flex min-h-0 items-center justify-center overflow-auto rounded-xl bg-muted/20">
          {source.kind === 'image' ? (
            <OriginalImage source={source} thumbnail={thumbnail} />
          ) : source.kind === 'video' ? (
            <video controls autoPlay src={source.url} className="max-h-[82svh] w-full" />
          ) : (
            <audio controls autoPlay src={source.url} className="m-6 w-full" />
          )}
        </div>
      </DialogContent>
    </Dialog>
  )
}

function OriginalImage({ source, thumbnail }: { source: ChatMediaSource; thumbnail?: string }) {
  const [status, setStatus] = useState<'loading' | 'loaded' | 'failed'>('loading')
  const showPreview = thumbnail && thumbnail !== source.url && status !== 'loaded'
  const sizing = 'max-h-[82svh] max-w-full object-contain'
  return (
    <div className="relative flex min-h-12 min-w-40 items-center justify-center" aria-busy={status === 'loading'}>
      <img
        src={source.url}
        alt={source.name}
        decoding="async"
        fetchPriority="high"
        className={cn(sizing, (showPreview || status === 'failed') && 'hidden')}
        onLoad={() => setStatus('loaded')}
        onError={() => setStatus('failed')}
      />
      {showPreview && <img src={thumbnail} alt={source.name} width={source.width ?? undefined} className={sizing} />}
      {status === 'loading' && (
        <span role="status" className="absolute bottom-2 right-2 flex items-center gap-1.5 rounded-md bg-background/95 px-2 py-1 text-xs text-foreground">
          <Loader2 className="size-3.5 motion-safe:animate-spin" />
          正在加载原图
        </span>
      )}
      {status === 'failed' && (
        <span role="alert" className="absolute bottom-2 rounded-md bg-background px-2 py-1 text-xs">
          原图加载失败，请稍后重试
        </span>
      )}
    </div>
  )
}

function useThumbnail(source: ChatMediaSource, variant: PreviewVariant, ready: boolean) {
  const previews = useContext(PreviewContext)?.previews
  const [src, setSrc] = useState<string>()
  const { url, kind, mediaSha256 } = source
  useEffect(() => {
    if (!ready || kind === 'audio' || (kind === 'video' && variant === 'result')) return
    let current = true
    void (previews ?? new ChatPreviews()).resolve({ url, kind, mediaSha256 }, variant).then((value) => {
      if (current) setSrc(value)
    })
    return () => {
      current = false
    }
  }, [previews, ready, url, kind, mediaSha256, variant])
  return [src, setSrc] as const
}

function MediaThumbnail({ source, variant, src, onError }: Required<Props> & { src?: string; onError: () => void }) {
  const { kind, url } = source
  if (kind === 'audio') {
    return (
      <span className="flex size-full items-center justify-center text-muted-foreground">
        <AudioLines className="size-8" />
      </span>
    )
  }
  if (kind === 'video' && src === url) {
    return <video src={url} muted preload="metadata" className="size-full object-cover" />
  }
  const result = variant === 'result'
  return (
    <img
      src={src}
      alt={result ? '生成图片' : source.name}
      width={result ? source.width || 4 : undefined}
      height={result ? source.height || 3 : undefined}
      className={cn(result ? 'max-h-[600px] w-full object-contain' : 'size-full object-cover', !src && 'invisible')}
      loading="lazy"
      decoding="async"
      onError={src && src !== url ? onError : undefined}
    />
  )
}

type AddToComposerOptions = {
  source: ChatMediaSource
  alive: React.RefObject<boolean>
  aui: ReturnType<typeof useAui>
  threadId: string
  composer: ReturnType<ReturnType<ReturnType<typeof useAui>['thread']>['composer']>
  controller: AbortController
}

async function addToComposer({ source, alive, aui, threadId, composer, controller }: AddToComposerOptions) {
  const added = await appendChatMediaReference(
    source,
    {
      isCurrent: () => alive.current && aui.threads.getState().mainThreadId === threadId,
      addAttachment: (file) => composer.addAttachment(file),
    },
    controller.signal,
  )
  if (added && alive.current && aui.threads.getState().mainThreadId === threadId) {
    toast.success('素材已添加到输入框')
    window.dispatchEvent(new CustomEvent('media-gateway:focus-composer'))
  }
}

async function downloadMedia(source: ChatMediaSource, controller: AbortController, alive: React.RefObject<boolean>) {
  const file = await loadChatMediaFile(source, controller.signal)
  if (!alive.current || controller.signal.aborted) return
  const url = URL.createObjectURL(file)
  const link = document.createElement('a')
  link.href = url
  link.download = file.name
  document.body.appendChild(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}
