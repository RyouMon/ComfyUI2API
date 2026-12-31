import { inputModel, isStandalone } from '@/lib/tela-upscale'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  AssistantRuntimeProvider,
  ThreadListItemPrimitive,
  ThreadListPrimitive,
  ThreadPrimitive,
  useAuiState,
  type AttachmentAdapter,
} from '@assistant-ui/react'
import { MessageSquare, Plus, Settings2, Trash2, X } from 'lucide-react'
import { type GenerationModel } from '@/lib/api'
import { ChatState, type ChatConfig } from '@/lib/chat-store'
import { configDefaults, isVideoUpscaleModel, reconcileGenerationConfig } from '@/lib/generation-input'
import { SidebarUserMenu } from '@/components/layout/SidebarUserMenu'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuAction,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarProvider,
  SidebarTrigger,
  useSidebar,
} from '@/components/ui/sidebar'
import { MediaAttachmentAdapter } from './Attachments'
import { type PendingDraft, ChatRuntimeBridge } from './ChatRuntimeBridge'
import { useChatThreads, useChatRuntime } from './use-chat-runtime'
import { ChatCapabilitiesContext, UserMessage, AssistantMessage } from './ChatMessages'
import { ChatPreviewProvider } from './ChatMedia'
import { ChatComposer } from './ChatComposer'

type AssistantGenerationChatProps = {
  models: GenerationModel[]
  maxMediaBytes: number
  authRequired?: boolean
  pendingDraft?: PendingDraft | null
  onConsumePendingDraft?: (id: string) => void
  onOpenTask: (id: string) => void
  onOpenSettings: () => void
  onLogout?: () => void
}

function ChatEmptyState({ onSelect, upscale, standalone }: { onSelect: () => void; upscale: boolean; standalone: boolean }) {
  return (
    <ThreadPrimitive.Empty>
      <div className="mx-auto flex max-w-3xl flex-col items-center px-4 pb-8 pt-[clamp(4.5rem,17vh,10.5rem)] text-center sm:pb-12">
        <h2 className="text-balance text-3xl font-semibold tracking-[-0.03em] text-foreground sm:text-5xl">{upscale ? '想提升哪段视频的清晰度？' : '你想创作什么？'}</h2>
        {upscale ? <p className="mt-5 text-sm leading-6 text-muted-foreground">{standalone ? '添加或拖入一个视频，使用当前模型的 Upscaler 放大。' : '添加或拖入一个视频，使用 ComfyUI 超分工作流处理。'}</p> : (
        <div className="mt-7 flex flex-wrap justify-center gap-2">
          <Suggestion text="雨夜街角的固定镜头" onSelect={onSelect} />
          <Suggestion text="橘猫回头看向镜头" onSelect={onSelect} />
          <Suggestion text="柔和光线下的产品展示" onSelect={onSelect} />
        </div>)}
      </div>
    </ThreadPrimitive.Empty>
  )
}

function Suggestion({ text, onSelect }: { text: string; onSelect: () => void }) {
  return (
    <ThreadPrimitive.Suggestion
      prompt={text}
      send={false}
      onClick={onSelect}
      className="min-h-9 cursor-pointer rounded-full border border-border bg-card px-4 py-2 text-xs font-medium text-foreground/85 shadow-2xs transition-colors hover:border-ring/60 hover:bg-muted/70 hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:pointer-events-none disabled:opacity-50"
    >
      {text}
    </ThreadPrimitive.Suggestion>
  )
}

function ConversationSidebar({
  authRequired,
  onOpenSettings,
  onLogout,
}: {
  authRequired?: boolean
  onOpenSettings: () => void
  onLogout?: () => void
}) {
  const hasThreads = useAuiState((state) => state.threads.threadIds.length > 0)
  const { setOpenMobile } = useSidebar()
  return (
    <Sidebar className="absolute inset-y-0 h-full" collapsible="offcanvas">
      <ThreadListPrimitive.Root className="flex h-full min-h-0 flex-col">
        <SidebarHeader className="gap-3 p-3">
          <div className="flex items-center justify-between px-2 pt-1">
            <span className="text-sm font-semibold tracking-tight">创作空间</span>
            <Button variant="ghost" size="icon" className="size-9 lg:hidden" aria-label="关闭会话列表" onClick={() => setOpenMobile(false)}>
              <X className="size-4" />
            </Button>
          </div>
          <SidebarMenu>
            <SidebarMenuItem>
              <ThreadListPrimitive.New asChild>
                <SidebarMenuButton onClick={() => setOpenMobile(false)} className="h-10 border bg-background shadow-sm" tooltip="新会话">
                  <Plus className="size-4" />
                  <span>新会话</span>
                </SidebarMenuButton>
              </ThreadListPrimitive.New>
            </SidebarMenuItem>
          </SidebarMenu>
        </SidebarHeader>
        <SidebarContent>
          <SidebarGroup>
            <SidebarGroupLabel>最近会话</SidebarGroupLabel>
            <SidebarMenu>
              {hasThreads ? (
                <ThreadListPrimitive.Items>
                  {() => (
                    <SidebarMenuItem>
                      <ThreadListItemPrimitive.Root className="group/thread relative rounded-md data-[active=true]:bg-sidebar-accent">
                        <ThreadListItemPrimitive.Trigger asChild>
                          <SidebarMenuButton onClick={() => setOpenMobile(false)} className="h-10 pr-10">
                            <MessageSquare className="size-4 opacity-70" />
                            <span className="truncate">
                              <ThreadListItemPrimitive.Title fallback="新会话" />
                            </span>
                          </SidebarMenuButton>
                        </ThreadListItemPrimitive.Trigger>
                        <ThreadListItemPrimitive.Delete asChild>
                          <SidebarMenuAction
                            showOnHover
                            aria-label="删除会话"
                            title="删除会话"
                            className="top-1.5 hover:bg-destructive/15 hover:text-destructive"
                          >
                            <Trash2 className="size-3.5" />
                          </SidebarMenuAction>
                        </ThreadListItemPrimitive.Delete>
                      </ThreadListItemPrimitive.Root>
                    </SidebarMenuItem>
                  )}
                </ThreadListPrimitive.Items>
              ) : (
                <p className="px-2 py-6 text-xs text-muted-foreground">新创作会保存在这里</p>
              )}
            </SidebarMenu>
          </SidebarGroup>
        </SidebarContent>
        <SidebarFooter className="border-t border-sidebar-border p-2">
          <SidebarUserMenu
            authRequired={authRequired}
            onOpenSettings={() => {
              setOpenMobile(false)
              onOpenSettings()
            }}
            onLogout={() => {
              setOpenMobile(false)
              onLogout?.()
            }}
          />
        </SidebarFooter>
      </ThreadListPrimitive.Root>
    </Sidebar>
  )
}

export function AssistantGenerationChat({
  models: allModels,
  maxMediaBytes,
  authRequired,
  pendingDraft,
  onConsumePendingDraft,
  onOpenTask,
  onOpenSettings,
  onLogout,
}: AssistantGenerationChatProps) {
  const models = useMemo(() => allModels.filter((model) => model.enabled && model.capabilities?.modes?.length), [allModels])
  const [config, setConfigState] = useState<ChatConfig>(() =>
    configDefaults(models.find((model) => model.id === 'minimaxh3-context-ir') || models.find((model) => !isVideoUpscaleModel(model)) || models[0]),
  )
  const composerInputRef = useRef<HTMLTextAreaElement>(null)
  const focusComposer = useCallback(() => composerInputRef.current?.focus({ preventScroll: true }), [])
  useEffect(() => {
    window.addEventListener('media-gateway:focus-composer', focusComposer)
    return () => window.removeEventListener('media-gateway:focus-composer', focusComposer)
  }, [focusComposer])
  const configRef = useRef(config)
  const openTaskRef = useRef(onOpenTask)
  configRef.current = config
  openTaskRef.current = onOpenTask

  const { restoreConfig, setConfig } = useComposerConfig(setConfigState, models)
  const selectedModel = models.find((model) => model.id === config.modelId) || models[0]
  useEffect(() => {
    if (selectedModel) setConfigState((current) => reconcileGenerationConfig(current, selectedModel))
  }, [selectedModel])

  const selectedModelRef = useRef<GenerationModel | undefined>(selectedModel)
  selectedModelRef.current = inputModel(selectedModel, config)
  const attachmentAdapter = useMemo<AttachmentAdapter>(() => new MediaAttachmentAdapter(() => selectedModelRef.current), [])
  const { state, threadId, regenerateNotice, setRegenerateNotice, switchThread, makeDraftThread, selectThreadForDraft } = useChatThreads(
    models,
    maxMediaBytes,
  )
  const runtime = useChatRuntime({
    state,
    threadId,
    attachmentAdapter,
    switchThread,
    makeDraftThread,
    configRef,
    models,
    maxMediaBytes,
    setRegenerateNotice,
  })

  useWorkspaceEvents(openTaskRef, onOpenSettings)

  if (!models.length)
    return (
      <div className="mx-auto w-full max-w-3xl py-8">
        <Card>
          <CardHeader>
            <CardTitle>还没有可用的生成模型</CardTitle>
            <CardDescription>进入设置，先连接生成后端，再添加生成模型并选择 Tela 权重或导入 ComfyUI 工作流。</CardDescription>
          </CardHeader>
          <CardContent>
            <Button onClick={onOpenSettings}>
              <Settings2 className="size-4" />
              打开设置
            </Button>
          </CardContent>
        </Card>
      </div>
    )

  return renderConversation({
    runtime,
    models,
    maxMediaBytes,
    authRequired,
    state,
    pendingDraft,
    onConsumePendingDraft,
    selectThreadForDraft,
    restoreConfig,
    focusComposer,
    setRegenerateNotice,
    regenerateNotice,
    threadId,
    config,
    setConfig,
    composerInputRef,
    onOpenSettings,
    onLogout,
  })
}

type RenderConversationOptions = {
  runtime: ReturnType<typeof useChatRuntime>
  models: GenerationModel[]
  maxMediaBytes: number
  authRequired: boolean | undefined
  state: ChatState
  pendingDraft: PendingDraft | null | undefined
  onConsumePendingDraft: ((id: string) => void) | undefined
  selectThreadForDraft: (preferredSessionId?: string) => string
  restoreConfig: (nextConfig: ChatConfig) => any
  focusComposer: () => void | undefined
  setRegenerateNotice: React.Dispatch<React.SetStateAction<string>>
  regenerateNotice: string
  threadId: string
  config: ChatConfig
  setConfig: (patch: Partial<ChatConfig>) => any
  composerInputRef: React.RefObject<HTMLTextAreaElement | null>
  onOpenSettings: () => void
  onLogout: (() => void) | undefined
}

function renderConversation({
  runtime,
  models,
  maxMediaBytes,
  authRequired,
  state,
  pendingDraft,
  onConsumePendingDraft,
  selectThreadForDraft,
  restoreConfig,
  focusComposer,
  setRegenerateNotice,
  regenerateNotice,
  threadId,
  config,
  setConfig,
  composerInputRef,
  onOpenSettings,
  onLogout,
}: RenderConversationOptions) {
  return (
    <ChatCapabilitiesContext.Provider value={{ models, maxMediaBytes }}>
      <AssistantRuntimeProvider runtime={runtime}>
        <ChatRuntimeBridge
          models={models}
          chatLoaded={state.loaded}
          pendingDraft={pendingDraft}
          onConsumePendingDraft={onConsumePendingDraft}
          selectThreadForDraft={selectThreadForDraft}
          restoreConfig={restoreConfig}
          focusComposer={focusComposer}
          onNotice={setRegenerateNotice}
        />
        <div className="flex h-full min-h-0 min-w-0 flex-1 flex-col">
          {(regenerateNotice || state.error) && (
            <div className="shrink-0 border-b border-primary/15 bg-primary/5 px-4 py-2 text-xs text-primary" role="status">
              {regenerateNotice || state.error}
            </div>
          )}
          <SidebarProvider className="relative min-h-0 flex-1 overflow-hidden" style={{ '--sidebar-width': '15rem' } as React.CSSProperties}>
            <ConversationSidebar authRequired={authRequired} onOpenSettings={onOpenSettings} onLogout={onLogout} />
            <ThreadPrimitive.Root className="relative flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
              <div className="flex h-12 shrink-0 items-center gap-2 px-3">
                <SidebarTrigger aria-label="切换会话列表" title="切换会话列表" />
                <h2 className="min-w-0 truncate text-xs font-medium text-muted-foreground">
                  {state.threads.find((t) => t.id === threadId)?.title || '新会话'}
                </h2>
              </div>
              <ThreadPrimitive.Viewport data-chat-viewport className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-1 sm:px-4">
                <ChatEmptyState onSelect={focusComposer} standalone={isStandalone(config)} upscale={isStandalone(config) || isVideoUpscaleModel(models.find((item) => item.id === config.modelId))} />
                <ChatPreviewProvider>
                  <ThreadPrimitive.Messages components={{ UserMessage, AssistantMessage }} />
                </ChatPreviewProvider>
              </ThreadPrimitive.Viewport>
              <div className="shrink-0 px-1 pb-4 pt-2 sm:px-4 sm:pb-6">
                <ChatComposer restoreConfig={restoreConfig} models={models} config={config} setConfig={setConfig} inputRef={composerInputRef} maxMediaBytes={maxMediaBytes} />
              </div>
            </ThreadPrimitive.Root>
          </SidebarProvider>
        </div>
      </AssistantRuntimeProvider>
    </ChatCapabilitiesContext.Provider>
  )
}

function useWorkspaceEvents(openTaskRef: React.RefObject<(id: string) => void>, onOpenSettings: () => void) {
  useEffect(() => {
    const open = (event: Event) => {
      const taskId = (event as CustomEvent<string>).detail
      if (taskId) openTaskRef.current(taskId)
    }
    const settings = () => onOpenSettings()
    window.addEventListener('media-gateway:open-task', open)
    window.addEventListener('media-gateway:open-settings', settings)
    return () => {
      window.removeEventListener('media-gateway:open-task', open)
      window.removeEventListener('media-gateway:open-settings', settings)
    }
  }, [onOpenSettings])
}

function useComposerConfig(setConfigState: React.Dispatch<React.SetStateAction<ChatConfig>>, models: GenerationModel[]) {
  const setConfig = useCallback(
    (patch: Partial<ChatConfig>) =>
      setConfigState((current) => {
        const next = { ...current, ...(patch.modelId || patch.irProviderId ? { apiModelId: undefined } : {}), ...patch }
        return patch.modelId
          ? reconcileGenerationConfig(
              next,
              models.find((model) => model.id === patch.modelId),
              models.find((model) => model.id === current.modelId),
            )
          : next
      }),
    [models],
  )
  const restoreConfig = useCallback(
    (nextConfig: ChatConfig) =>
      setConfigState((current) => {
        const targetModel = models.find((model) => model.id === nextConfig.modelId)
        if (!targetModel) return current
        return reconcileGenerationConfig({ ...nextConfig, modelId: targetModel.id, apiModelId: undefined }, targetModel)
      }),
    [models],
  )
  return { restoreConfig, setConfig }
}
