import { useEffect, useRef, type RefObject } from 'react'
import { useAui, type CompleteAttachment } from '@assistant-ui/react'
import { toast } from 'sonner'
import { type GenerationModel } from '@/lib/api'
import { chatStore, type ChatConfig, type TaskMeta, type ChatMessage } from '@/lib/chat-store'
import { chatJobs } from '@/lib/chat-jobs'
import { legacySubmission, type RestoredSubmission, submissionFromRequestDetail } from '@/lib/request-restore'
import { attachmentFile, buildUpscaleSubmission, generationBody, promptText } from '@/lib/chat-generation'
import { findVideoUpscaleModel } from '@/lib/generation-input'
import { ACTIVE_THREAD_STORAGE_KEY } from './use-chat-runtime'

export type PendingDraft = { id: string; detail: any }

export function ChatRuntimeBridge({
  models,
  maxMediaBytes,
  chatLoaded,
  pendingDraft,
  onConsumePendingDraft,
  selectThreadForDraft,
  restoreConfig,
  focusComposer,
  onNotice,
}: {
  models: GenerationModel[]
  maxMediaBytes: number
  chatLoaded: boolean
  pendingDraft?: PendingDraft | null
  onConsumePendingDraft?: (id: string) => void
  selectThreadForDraft: (preferredSessionId?: string) => string
  restoreConfig: (config: ChatConfig) => void
  focusComposer: () => void
  onNotice: (message: string) => void
}) {
  const aui = useAui()
  const busyRef = useRef(false)
  const upscaleBusyRef = useRef(false)
  const handledDraftIdRef = useRef('')
  const aliveRef = useRef(true)

  useEffect(() => {
    aliveRef.current = true
    return () => {
      aliveRef.current = false
    }
  }, [])

  usePendingDraft({
    chatLoaded,
    pendingDraft,
    handledDraftIdRef,
    onConsumePendingDraft,
    models,
    selectThreadForDraft,
    restoreConfig,
    onNotice,
    aliveRef,
    aui,
    focusComposer,
  })

  useTaskActions({ busyRef, aui, onNotice, models, restoreConfig, upscaleBusyRef, maxMediaBytes })
  return null
}

type UseTaskActionsOptions = {
  busyRef: RefObject<boolean>
  aui: ReturnType<typeof useAui>
  onNotice: (message: string) => void
  models: GenerationModel[]
  restoreConfig: (config: ChatConfig) => void
  upscaleBusyRef: RefObject<boolean>
  maxMediaBytes: number
}

function useTaskActions({ busyRef, aui, onNotice, models, restoreConfig, upscaleBusyRef, maxMediaBytes }: UseTaskActionsOptions) {
  useEffect(
    function subscribeToTaskActions() {
      let disposed = false
      const isCurrentThread = (id: string) => !disposed && aui.threads.getState().mainThreadId === id
      const handleRegenerate = async (event: Event) => {
        if (busyRef.current) return
        const { threadId, messageId } = (event as CustomEvent<{ threadId: string; messageId: string }>).detail
        if (aui.threads.getState().mainThreadId !== threadId) return
        const response = chatStore.getMessage(threadId, messageId)
        if (!response) return
        const meta = response.metadata.custom
        const user = chatStore.getMessage(threadId, meta.userMessageId || '')
        busyRef.current = true
        onNotice('正在恢复原始输入和参数…')
        try {
          const { saved, files } = await loadGenerationInputs(meta, user, models)
          // Never fill another conversation if the user navigated while attachments were loading.
          if (!isCurrentThread(threadId)) return
          if (saved.config) {
            const { promptOverride: _override, extraMetadata: _extra, ...restConfig } = saved.config
            restoreConfig(restConfig)
          }
          await aui.composer.clearAttachments()
          for (const file of files) {
            if (!isCurrentThread(threadId)) return
            await aui.composer.addAttachment(file)
          }
          restoreComposerText(aui, saved, onNotice)
        } catch (error) {
          if (!disposed) onNotice(`恢复输入失败：${error instanceof Error ? error.message : String(error)}`)
        } finally {
          busyRef.current = false
        }
      }
      const handleUpscale = async (event: Event) => {
        if (upscaleBusyRef.current) return
        const { threadId, sourceTaskId, videoUrl, videoName } =
          (event as CustomEvent<{ threadId: string; sourceTaskId?: string; videoUrl?: string; videoName?: string }>).detail || {}
        if (!threadId || !videoUrl || aui.threads.getState().mainThreadId !== threadId) return
        const upscaleModel = findVideoUpscaleModel(models)
        if (!upscaleModel) {
          toast.error('尚未启用 2K 视频超分模型', { description: '请先在设置 → 生成模型中添加并启用 2K 超分模型。' })
          return
        }
        upscaleBusyRef.current = true
        let responseId = ''
        try {
          const submission = buildUpscaleSubmission({
            threadId,
            sourceVideoUrl: videoUrl,
            sourceVideoName: videoName || `${sourceTaskId || 'video'}.mp4`,
            sourceTaskId,
            model: upscaleModel,
          })
          generationBody(submission.user, submission.config, models, maxMediaBytes)
          responseId = submission.assistant.id
          chatJobs.claimLocalSubmission(threadId, responseId)
          onNotice('')
          await chatStore.appendPair(threadId, submission.user, submission.assistant)
          try {
            window.sessionStorage.setItem(ACTIVE_THREAD_STORAGE_KEY, threadId)
          } catch {
            /* Selection stays in memory. */
          }
          void chatJobs.tick()
          toast.success(`已提交 ${submission.config.resolution} 超分任务`, { description: `使用 ${upscaleModel.name} 保真处理原视频` })
        } catch (error) {
          if (responseId) chatJobs.releaseLocalSubmission(threadId, responseId)
          const message = error instanceof Error ? error.message : String(error)
          onNotice(`未提交超分：${message}`)
          toast.error('提交 2K 超分失败', { description: message })
        } finally {
          upscaleBusyRef.current = false
        }
      }
      window.addEventListener('media-gateway:regenerate', handleRegenerate)
      window.addEventListener('media-gateway:upscale-video', handleUpscale)
      return () => {
        disposed = true
        window.removeEventListener('media-gateway:regenerate', handleRegenerate)
        window.removeEventListener('media-gateway:upscale-video', handleUpscale)
      }
    },
    [aui, maxMediaBytes, models, onNotice, restoreConfig],
  )
}

function restoreComposerText(aui: ReturnType<typeof useAui>, saved: { config?: ChatConfig; prompt: string }, onNotice: (message: string) => void) {
  aui.composer.setText(saved.config?.extraMetadata?.action === 'upscale_2k' ? '' : saved.prompt)
  onNotice(saved.config ? '已恢复原始提示词、参数和素材。可以修改后点击“生成”。' : '已恢复原始提示词和素材；这条旧记录未保存模型参数，请核对后生成。')
}

async function loadGenerationInputs(meta: Record<string, unknown> & TaskMeta, user: ChatMessage | undefined, models: GenerationModel[]) {
  const saved =
    meta.requestConfig && user && !user.metadata.custom.recoveryParentId
      ? { config: meta.requestConfig, prompt: promptText(user), attachments: user.attachments || [] }
      : meta.taskId
        ? await legacySubmission(meta.taskId, models)
        : user
          ? { config: undefined, prompt: promptText(user), attachments: user.attachments || [] }
          : undefined
  if (!saved) throw new Error('这条旧消息未保存原始输入。')
  const files = await Promise.all(saved.attachments.map((attachment) => attachmentFile(attachment as CompleteAttachment)))
  return { saved, files }
}

type UsePendingDraftOptions = {
  chatLoaded: boolean
  pendingDraft: PendingDraft | null | undefined
  handledDraftIdRef: RefObject<string>
  onConsumePendingDraft: ((id: string) => void) | undefined
  models: GenerationModel[]
  selectThreadForDraft: (preferredSessionId?: string) => string
  restoreConfig: (config: ChatConfig) => void
  onNotice: (message: string) => void
  aliveRef: RefObject<boolean>
  aui: ReturnType<typeof useAui>
  focusComposer: () => void
}

function usePendingDraft({
  chatLoaded,
  pendingDraft,
  handledDraftIdRef,
  onConsumePendingDraft,
  models,
  selectThreadForDraft,
  restoreConfig,
  onNotice,
  aliveRef,
  aui,
  focusComposer,
}: UsePendingDraftOptions) {
  useEffect(
    function restorePendingDraft() {
      if (!chatLoaded || !pendingDraft || handledDraftIdRef.current === pendingDraft.id) return
      const draft = pendingDraft
      handledDraftIdRef.current = draft.id
      onConsumePendingDraft?.(draft.id)
      void (async function loadDraftIntoComposer() {
        const saved = submissionFromRequestDetail(draft.detail, models)
        selectThreadForDraft(saved.sessionId)
        if (saved.modelAvailable) {
          const { promptOverride: _override, extraMetadata: _extra, ...restConfig } = saved.config
          restoreConfig(restConfig)
        }
        onNotice('正在从请求记录恢复提示词、参数和素材…')
        let { loadedFiles, failedMediaCount }: { loadedFiles: File[]; failedMediaCount: number } = await loadDraftFiles(saved)
        if (!aliveRef.current || handledDraftIdRef.current !== draft.id) return
        await aui.composer.clearAttachments()
        for (const file of loadedFiles) {
          if (!aliveRef.current || handledDraftIdRef.current !== draft.id) return
          try {
            await aui.composer.addAttachment(file)
          } catch {
            failedMediaCount += 1
          }
        }
        if (!aliveRef.current || handledDraftIdRef.current !== draft.id) return
        aui.composer.setText(saved.prompt)
        const warnings: string[] = draftNotice(saved, failedMediaCount, onNotice)
        toast.success('已填入对话输入框', { description: warnings.length ? warnings.join('；') : '可调整参数后点击「生成」' })
        window.setTimeout(() => focusComposer(), 60)
      })()
    },
    [aui, chatLoaded, focusComposer, models, onConsumePendingDraft, onNotice, pendingDraft, restoreConfig, selectThreadForDraft],
  )
}

export function draftNotice(saved: RestoredSubmission, failedMediaCount: number, onNotice: (message: string) => void) {
  const warnings: string[] = []
  if (!saved.modelAvailable) warnings.push(`原模型（${saved.requestedModelId || '未知'}）已停用或删除，请重新选择模型`)
  const totalMissing = saved.missingMediaCount + failedMediaCount
  if (totalMissing > 0) warnings.push(`${totalMissing} 份历史素材未保存或无法读取，请按需重新添加`)
  const notice = warnings.length
    ? `已恢复提示词与可用参数；${warnings.join('；')}。调整后点击“生成”。`
    : '已从请求记录恢复提示词、参数和素材。可以调整参数后点击“生成”。'
  onNotice(notice)
  return warnings
}

async function loadDraftFiles(saved: RestoredSubmission) {
  const loadedFiles: File[] = []
  let failedMediaCount = 0
  for (const attachment of saved.attachments) {
    try {
      loadedFiles.push(await attachmentFile(attachment))
    } catch {
      failedMediaCount += 1
    }
  }
  return { loadedFiles, failedMediaCount }
}
