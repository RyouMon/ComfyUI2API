import { useEffect, useRef, useState } from 'react'
import { useAui } from '@assistant-ui/react'
import { AudioLines, Download, Expand, Loader2, Plus } from 'lucide-react'
import { toast } from 'sonner'
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog'
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip'
import { appendChatMediaReference, loadChatMediaFile, type ChatMediaSource } from '@/lib/chat-media'
import { cn } from '@/lib/utils'

type Props = { source: ChatMediaSource; variant?: 'attachment' | 'result' }

const previewLabels = { image: '查看原图', video: '查看视频', audio: '播放音频' }

export function ChatMedia({ source, variant = 'result' }: Props) {
  const aui = useAui()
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
  const thumbnail = mediaThumbnail(source, variant)

  return (
    <>
      <div
        data-chat-media={source.kind}
        data-media-name={source.name}
        className={cn(
          'group/media relative overflow-hidden rounded-xl bg-muted/20',
          variant === 'attachment' && 'aspect-[4/3] w-44 ring-1 ring-border/30',
        )}
      >
        {variant === 'result' && source.kind === 'video' ? (
          <video controls preload="metadata" src={source.url} aria-label={source.name} className="max-h-[520px] w-full rounded-xl bg-black" />
        ) : variant === 'result' && source.kind === 'audio' ? (
          <div className="px-3 pb-3 pt-14">
            <audio controls preload="metadata" src={source.url} aria-label={source.name} className="w-full" />
          </div>
        ) : (
          <button
            type="button"
            aria-label={`${previewLabel} ${source.name}`}
            title={source.name}
            onClick={() => setPreviewOpen(true)}
            className="block size-full cursor-zoom-in focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring"
          >
            {thumbnail}
          </button>
        )}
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
      </div>
      {renderPreviewDialog(previewOpen, setPreviewOpen, source)}
    </>
  )
}

function renderPreviewDialog(previewOpen: boolean, setPreviewOpen: React.Dispatch<React.SetStateAction<boolean>>, source: ChatMediaSource) {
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
            <img src={source.url} alt={source.name} className="max-h-[82svh] max-w-full object-contain" />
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

function mediaThumbnail(source: ChatMediaSource, variant: string) {
  return source.kind === 'image' ? (
    <img
      src={source.url}
      alt={variant === 'result' ? '生成图片' : source.name}
      className={variant === 'attachment' ? 'size-full object-cover' : 'max-h-[600px] w-full object-contain'}
      loading="lazy"
    />
  ) : source.kind === 'video' ? (
    <video src={source.url} muted preload="metadata" className="size-full object-cover" />
  ) : (
    <span className="flex size-full items-center justify-center text-muted-foreground">
      <AudioLines className="size-8" />
    </span>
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
