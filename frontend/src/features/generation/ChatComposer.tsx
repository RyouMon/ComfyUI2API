import { useRef, useState, type DragEvent as ReactDragEvent, type RefObject } from 'react'
import { ComposerPrimitive, useAui, useAuiState, type Attachment } from '@assistant-ui/react'
import { GenerationControls } from './GenerationControls'
import { AlertCircle, Plus, Send } from 'lucide-react'
import { Mode, type GenerationModel } from '@/lib/api'
import { type ChatConfig } from '@/lib/chat-store'
import { compatibleMediaMode, isVideoUpscaleModel, mediaLimit, modelMediaAccept, validateGenerationMedia } from '@/lib/generation-input'
import { cn } from '@/lib/utils'
import { mediaKindOf, mimeOf, labelForKind, AttachmentPreview } from './Attachments'

export function ChatComposer({
  models,
  config,
  setConfig,
  inputRef,
  maxMediaBytes,
}: {
  models: GenerationModel[]
  config: ChatConfig
  setConfig: (patch: Partial<ChatConfig>) => void
  inputRef: RefObject<HTMLTextAreaElement | null>
  maxMediaBytes: number
}) {
  const aui = useAui()
  const [isDragging, setIsDragging] = useState(false)
  const [dropError, setDropError] = useState('')
  const dragDepth = useRef(0)
  const attachments = useAuiState((state) => state.composer.attachments)
  const hasDraft = useAuiState((state) => !state.composer.isEmpty)
  const model = models.find((model) => model.id === config.modelId)
  const mode = model?.capabilities?.modes.find((mode) => mode.id === config.modeId)
  const media = attachments.flatMap((attachment) => {
    const kind = mediaKindOf(attachment.contentType || (attachment.file ? mimeOf(attachment.file) : ''))
    return kind ? [{ kind, name: attachment.name, size: attachment.file?.size }] : []
  })
  const issue = validateGenerationMedia(model, config.modeId, media, maxMediaBytes)
  const attachmentIssue = (attachment: Attachment) => {
    const kind = mediaKindOf(attachment.contentType || (attachment.file ? mimeOf(attachment.file) : ''))
    if (!kind || !mode || mediaLimit(mode, kind) !== 0) return undefined
    return `${model?.name || '当前模型'} 的“${mode.label}”不支持${labelForKind(kind)}素材`
  }
  const unsupported = attachments.filter((attachment) => Boolean(attachmentIssue(attachment)))
  const alternative = issue ? compatibleMediaMode(model, config.modeId, media) : undefined
  const removeUnsupported = () => {
    for (const attachment of unsupported) aui.composer.attachment({ id: attachment.id }).remove()
  }

  const { handleDragEnter, handleDragOver, handleDragLeave, handleDrop } = fileDragHandlers({ dragDepth, setIsDragging, model, setDropError, aui })
  return (
    <ComposerPrimitive.Root
      onSubmit={(event) => {
        if (issue) event.preventDefault()
      }}
      onDragEnter={handleDragEnter}
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
      className={cn(
        'relative mx-auto flex w-full max-w-4xl flex-col overflow-hidden rounded-[28px] border border-border/80 bg-background shadow-[0_24px_70px_-38px_rgb(15_23_42_/_0.35)] transition-shadow focus-within:shadow-[0_26px_80px_-38px_rgb(15_23_42_/_0.48)]',
        isDragging && 'border-primary/70 ring-2 ring-primary/20',
      )}
    >
      <h2 className="sr-only">生成输入</h2>
      {isDragging && (
        <div className="pointer-events-none absolute inset-0 z-20 flex items-center justify-center rounded-[28px] border-2 border-dashed border-primary/70 bg-primary/[0.06] text-sm font-medium text-primary">
          <span className="rounded-full bg-background/90 px-4 py-2 shadow-sm">释放以上传素材</span>
        </div>
      )}
      {renderAttachments(model, unsupported, attachmentIssue)}
      <ComposerPrimitive.Input
        ref={inputRef}
        autoFocus
        submitMode={issue ? 'none' : 'ctrlEnter'}
        aria-describedby={issue && hasDraft ? 'composer-media-error' : undefined}
        placeholder={
          isVideoUpscaleModel(model)
            ? '可选：补充超分保真要求（留空按默认 2K 保真策略处理），直接拖入或添加待超分视频…'
            : '输入想法、剧本或上传参考素材…'
        }
        className="min-h-28 max-h-64 w-full resize-none bg-transparent px-5 py-3 text-base leading-7 outline-none placeholder:text-muted-foreground/80 sm:px-6 sm:text-[15px]"
      />
      {renderAttachmentErrors({ dropError, issue, hasDraft, alternative, setConfig, unsupported, removeUnsupported })}
      {renderComposerToolbar(models, config, setConfig, issue)}
    </ComposerPrimitive.Root>
  )
}

function renderComposerToolbar(
  models: GenerationModel[],
  config: ChatConfig,
  setConfig: (patch: Partial<ChatConfig>) => void,
  issue: string | undefined,
) {
  return (
    <div className="composer-toolbar-shell px-3 pb-3 sm:px-4">
      <div className="composer-toolbar flex min-w-0 flex-nowrap items-center gap-1 border-t border-border/70 pt-2.5">
        <GenerationControls models={models} config={config} setConfig={setConfig} />
        <div className="ml-auto flex shrink-0 items-center gap-1.5">
          <ComposerPrimitive.Send disabled={Boolean(issue)} asChild>
            <button
              type="button"
              aria-label="生成"
              title="生成（Ctrl/⌘ + Enter）"
              className="composer-send flex h-9 shrink-0 items-center justify-center gap-2 rounded-full bg-primary px-3.5 text-xs font-medium text-primary-foreground shadow-sm transition-colors hover:bg-primary/90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:cursor-not-allowed disabled:opacity-40"
            >
              <Send className="size-3.5" aria-hidden="true" />
              <span className="composer-send-label">生成</span>
            </button>
          </ComposerPrimitive.Send>
        </div>
      </div>
    </div>
  )
}

type RenderAttachmentErrorsOptions = {
  dropError: string
  issue: string | undefined
  hasDraft: boolean
  alternative: Mode | undefined
  setConfig: (patch: Partial<ChatConfig>) => void
  unsupported: Attachment[]
  removeUnsupported: () => void
}

function renderAttachmentErrors({
  dropError,
  issue,
  hasDraft,
  alternative,
  setConfig,
  unsupported,
  removeUnsupported,
}: RenderAttachmentErrorsOptions) {
  return (
    <>
      {dropError && (
        <div
          role="alert"
          className="mx-4 mb-3 rounded-2xl border border-destructive-border bg-destructive-surface px-3 py-2 text-xs leading-5 text-destructive-soft"
        >
          {dropError}
        </div>
      )}
      {issue && hasDraft && (
        <div
          id="composer-media-error"
          role="alert"
          className="mx-4 mb-3 flex min-w-0 items-start gap-3 rounded-2xl border border-destructive-border bg-destructive-surface px-3 py-2.5 text-xs"
        >
          <span className="mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-full bg-destructive/10 text-destructive-soft">
            <AlertCircle className="size-3.5" />
          </span>
          <div className="min-w-0 flex-1">
            <p className="break-words leading-5 text-foreground/90">{issue}</p>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {alternative && (
                <button
                  type="button"
                  className="inline-flex h-8 items-center rounded-lg border border-border/80 bg-background px-2.5 font-medium text-foreground shadow-sm transition-colors hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  onClick={() => setConfig({ modeId: alternative.id })}
                >
                  切换到{alternative.label}
                </button>
              )}
              {unsupported.length > 0 && (
                <button
                  type="button"
                  className="inline-flex h-8 items-center rounded-lg border border-destructive-border bg-background px-2.5 font-medium text-destructive-soft shadow-sm transition-colors hover:bg-destructive-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-destructive/40"
                  onClick={removeUnsupported}
                >
                  移除不支持的素材
                </button>
              )}
            </div>
          </div>
        </div>
      )}
    </>
  )
}

function renderAttachments(
  model: GenerationModel | undefined,
  unsupported: Attachment[],
  attachmentIssue: (attachment: Attachment) => string | undefined,
) {
  return (
    <div className="flex min-h-16 items-center gap-2 px-3 pt-3 sm:px-4">
      <ComposerPrimitive.AddAttachment disabled={!modelMediaAccept(model)} asChild>
        <button
          type="button"
          aria-label="添加素材"
          title={modelMediaAccept(model) ? '添加素材' : '当前模型不支持参考素材'}
          className="flex size-10 shrink-0 items-center justify-center rounded-2xl border border-transparent text-muted-foreground transition-colors hover:border-border hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40 disabled:pointer-events-none disabled:opacity-45"
        >
          <Plus className="size-5" />
        </button>
      </ComposerPrimitive.AddAttachment>
      <div className="flex min-w-0 flex-1 items-center gap-2 overflow-x-auto pb-1">
        <ComposerPrimitive.Attachments>
          {({ attachment }) => (
            <AttachmentPreview
              attachment={attachment}
              removable
              incompatible={unsupported.some((item) => item.id === attachment.id)}
              incompatibleReason={attachmentIssue(attachment)}
            />
          )}
        </ComposerPrimitive.Attachments>
      </div>
    </div>
  )
}

type FileDragHandlersOptions = {
  dragDepth: RefObject<number>
  setIsDragging: React.Dispatch<React.SetStateAction<boolean>>
  model: GenerationModel | undefined
  setDropError: React.Dispatch<React.SetStateAction<string>>
  aui: ReturnType<typeof useAui>
}

function fileDragHandlers({ dragDepth, setIsDragging, model, setDropError, aui }: FileDragHandlersOptions) {
  const isFileDrag = (event: ReactDragEvent<HTMLFormElement>) => Array.from(event.dataTransfer.types).includes('Files')
  const resetDrag = () => {
    dragDepth.current = 0
    setIsDragging(false)
  }
  const addDroppedFiles = dropFileAction(model, setDropError, aui)
  const handleDragEnter = (event: ReactDragEvent<HTMLFormElement>) => {
    if (!isFileDrag(event)) return
    event.preventDefault()
    event.stopPropagation()
    dragDepth.current += 1
    setIsDragging(true)
  }
  const handleDragOver = (event: ReactDragEvent<HTMLFormElement>) => {
    if (!isFileDrag(event)) return
    event.preventDefault()
    event.stopPropagation()
    event.dataTransfer.dropEffect = 'copy'
  }
  const handleDragLeave = (event: ReactDragEvent<HTMLFormElement>) => {
    if (!isFileDrag(event)) return
    event.preventDefault()
    event.stopPropagation()
    dragDepth.current = Math.max(0, dragDepth.current - 1)
    if (dragDepth.current === 0) setIsDragging(false)
  }
  const handleDrop = (event: ReactDragEvent<HTMLFormElement>) => {
    if (!isFileDrag(event)) return
    event.preventDefault()
    event.stopPropagation()
    const files = Array.from(event.dataTransfer.files)
    resetDrag()
    void addDroppedFiles(files)
  }
  return { handleDragEnter, handleDragOver, handleDragLeave, handleDrop }
}

function dropFileAction(
  model: GenerationModel | undefined,
  setDropError: React.Dispatch<React.SetStateAction<string>>,
  aui: ReturnType<typeof useAui>,
) {
  return async (files: File[]) => {
    if (!files.length) return
    if (!modelMediaAccept(model)) {
      setDropError('当前模型不支持参考素材。')
      return
    }
    setDropError('')
    const errors: string[] = []
    for (const file of files) {
      try {
        await aui.composer.addAttachment(file)
      } catch (error) {
        errors.push(error instanceof Error ? error.message : `${file.name} 无法添加`)
      }
    }
    if (errors.length) setDropError(errors.join('；'))
  }
}
