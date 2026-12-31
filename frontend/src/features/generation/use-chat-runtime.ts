import { isStandalone, nativeSelection, telaVideoPlan } from '@/lib/tela-upscale'
import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore, type RefObject } from 'react'
import { useExternalStoreRuntime, type AttachmentAdapter, type ThreadMessageLike } from '@assistant-ui/react'
import { type GenerationModel } from '@/lib/api'
import { chatStore, type ChatConfig, type ChatMessage, type ChatState } from '@/lib/chat-store'
import { chatJobs } from '@/lib/chat-jobs'
import { apiModelId, generationBody } from '@/lib/chat-generation'
import { isVideoUpscaleModel } from '@/lib/generation-input'
import { currentStrategy } from '@/lib/upscale'
import { createId } from '@/lib/ids'

export const ACTIVE_THREAD_STORAGE_KEY = 'media-gateway:chat-active-thread-v2'

function newThreadId() {
  return `chat_${createId()}`
}

function readActiveThreadId() {
  try {
    return window.sessionStorage.getItem(ACTIVE_THREAD_STORAGE_KEY) || ''
  } catch {
    return ''
  }
}

type UseChatRuntimeOptions = {
  state: ChatState
  threadId: string
  attachmentAdapter: AttachmentAdapter
  switchThread: (id: string) => void
  makeDraftThread: () => string
  configRef: RefObject<ChatConfig>
  models: GenerationModel[]
  maxMediaBytes: number
  setRegenerateNotice: React.Dispatch<React.SetStateAction<string>>
}

function submissionConfig(config: ChatConfig, model?: GenerationModel): ChatConfig {
  const next = { ...config, apiModelId: undefined as string | undefined }
  if (isStandalone(config)) next.extraMetadata = { ...next.extraMetadata, action: 'tela_upscale' }
  const plan = telaVideoPlan(model)
  if (model && !isStandalone(config) && (plan?.upscaler || plan?.latent_upscaler)) {
    const selected = nativeSelection(model, config)
    if (selected) next.parameters = { tela_upscale: selected.value }
  }
  if (isVideoUpscaleModel(model)) {
    const strategy = currentStrategy(model?.config_json, config.parameters)
    if (strategy) next.parameters = { ...strategy.parameters, ...config.parameters }
    next.extraMetadata = { ...next.extraMetadata, action: 'upscale_2k' }
  }
  if (model) next.apiModelId = apiModelId(next, model)
  return next
}

export function useChatRuntime({
  state,
  threadId,
  attachmentAdapter,
  switchThread,
  makeDraftThread,
  configRef,
  models,
  maxMediaBytes,
  setRegenerateNotice,
}: UseChatRuntimeOptions) {
  const messages = useMemo<ThreadMessageLike[]>(
    () => (state.messages[threadId] || []).map((message) => ({ ...message, createdAt: new Date(message.createdAt) })),
    [state.messages, threadId],
  )
  const runtime = useExternalStoreRuntime({
    messages,
    convertMessage: (message) => message,
    isRunning: false,
    isLoading: !state.loaded,
    isDisabled: !state.loaded,
    unstable_persistsHistory: true,
    adapters: {
      attachments: attachmentAdapter,
      threadList: {
        threadId,
        isLoading: !state.loaded,
        threads: state.threads
          .filter((thread) => thread.status === 'regular')
          .map((thread) => ({ id: thread.id, remoteId: thread.id, title: thread.title, status: 'regular' as const })),
        onSwitchToNewThread: () => switchThread(makeDraftThread()),
        onSwitchToThread: switchThread,
        onRename: (id, title) => chatStore.updateThread(id, { title }),
        onDelete: async (id) => {
          await chatStore.updateThread(id, { deleted: true })
          if (threadId === id) switchThread(makeDraftThread())
        },
      },
    },
    onNew: async (message) => {
      const currentModel = models.find((model) => model.id === configRef.current.modelId)
      const currentConfig = submissionConfig(configRef.current, currentModel)
      const now = new Date().toISOString()
      const userId = createId(),
        responseId = createId()
      const user: ChatMessage = {
        id: userId,
        threadId,
        role: 'user',
        createdAt: now,
        content: isStandalone(currentConfig) ? [{ type: 'text', text: 'Upscaler · ' + currentConfig.resolution }] : [...message.content],
        attachments: message.role === 'user' ? (message.attachments || []).map(({ file: _file, ...attachment }) => attachment) : [],
        metadata: { custom: {} },
      }
      try {
        // Validate before saving a user/reply pair or scheduling any network request.
        generationBody(user, currentConfig, models, maxMediaBytes)
      } catch (error) {
        setRegenerateNotice(`未提交生成：${error instanceof Error ? error.message : String(error)}`)
        throw error
      }
      const assistant: ChatMessage = {
        id: responseId,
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
            requestConfig: currentConfig,
            modelName: [currentModel?.name, currentModel?.context_ir_enabled && currentConfig.contextIR !== false &&
              currentModel.ir_llms?.find((p) => p.id === currentConfig.irProviderId)?.name]
              .filter(Boolean)
              .join(' · '),
          },
        },
      }
      chatJobs.claimLocalSubmission(threadId, responseId)
      try {
        setRegenerateNotice('')
        await chatStore.appendPair(threadId, user, assistant)
        try {
          window.sessionStorage.setItem(ACTIVE_THREAD_STORAGE_KEY, threadId)
        } catch {
          /* No impact on persisted messages. */
        }
        void chatJobs.tick()
      } catch (error) {
        chatJobs.releaseLocalSubmission(threadId, responseId)
        setRegenerateNotice(`会话保存失败，未提交生成：${error instanceof Error ? error.message : String(error)}`)
        throw error
      }
    },
  })
  return runtime
}

export function useChatThreads(models: GenerationModel[], maxMediaBytes: number) {
  const state = useSyncExternalStore(chatStore.subscribe, chatStore.getSnapshot, chatStore.getSnapshot)
  const [threadId, setThreadId] = useState(readActiveThreadId)
  const initializedThread = useRef(false)
  const draftThreadIds = useRef(new Set<string>())
  const [regenerateNotice, setRegenerateNotice] = useState('')
  const switchThread = useCallback((id: string) => {
    setThreadId(id)
    setRegenerateNotice('')
    try {
      window.sessionStorage.setItem(ACTIVE_THREAD_STORAGE_KEY, id)
    } catch {
      /* Selection still lives in memory. */
    }
  }, [])
  const makeDraftThread = useCallback(() => {
    const id = newThreadId()
    draftThreadIds.current.add(id)
    return id
  }, [])
  const selectThreadForDraft = useCallback(
    (preferredSessionId?: string) => {
      const snapshot = chatStore.getSnapshot()
      let chosen = ''
      if (preferredSessionId && snapshot.threads.some((thread) => thread.id === preferredSessionId && !thread.deleted)) {
        chosen = preferredSessionId
      } else if (threadId && !snapshot.messages[threadId]?.length) {
        chosen = threadId
      } else {
        chosen = makeDraftThread()
      }
      initializedThread.current = true
      setThreadId(chosen)
      try {
        window.sessionStorage.setItem(ACTIVE_THREAD_STORAGE_KEY, chosen)
      } catch {
        /* Selection stays in memory. */
      }
      return chosen
    },
    [makeDraftThread, threadId],
  )
  useEffect(() => {
    chatJobs.configure(models, maxMediaBytes)
    void chatStore
      .open()
      .then(() => {
        chatStore.startSync()
        chatJobs.start()
      })
      .catch((error) => setRegenerateNotice(String(error)))
  }, [models, maxMediaBytes])
  useEffect(() => {
    if (!state.loaded || initializedThread.current) return
    const saved = readActiveThreadId()
    const chosen = saved && state.threads.some((thread) => thread.id === saved) ? saved : state.threads[0]?.id || makeDraftThread()
    initializedThread.current = true
    setThreadId(chosen)
    try {
      window.sessionStorage.setItem(ACTIVE_THREAD_STORAGE_KEY, chosen)
    } catch {
      /* Selection is still in memory. */
    }
  }, [makeDraftThread, state.loaded, state.threads])
  useEffect(() => {
    if (!state.loaded || !initializedThread.current || !threadId) return
    if (state.threads.some((thread) => thread.id === threadId)) {
      draftThreadIds.current.delete(threadId)
      return
    }
    if (draftThreadIds.current.has(threadId)) return
    switchThread(makeDraftThread())
  }, [makeDraftThread, state.loaded, state.threads, switchThread, threadId])

  return { state, threadId, regenerateNotice, setRegenerateNotice, switchThread, makeDraftThread, selectThreadForDraft }
}
