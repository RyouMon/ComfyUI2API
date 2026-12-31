import { lazy, Suspense, useEffect, useMemo, useState } from 'react'
import { toast } from 'sonner'
import { Activity, Bot, ChevronRight, Code2, FileJson, LayoutDashboard, Menu, RefreshCw, Server, ShieldCheck, Scaling, Wrench } from 'lucide-react'
import { SidebarUserMenu } from '@/components/layout/SidebarUserMenu'
import { WorkspaceHeader } from '@/components/layout/WorkspaceHeader'
import { Sheet, SheetContent, SheetTitle, SheetTrigger } from '@/components/ui/sheet'
import { useConfirm } from '@/components/ui/confirm-dialog'
import type { ComfyUIInstance } from '@/features/instances/ComfyUIInstances'
import { api, type Capabilities } from '@/lib/api'
import { isVideoUpscaleModel } from '@/lib/generation-input'
import { chatJobs } from '@/lib/chat-jobs'
import { chatStore } from '@/lib/chat-store'
import { createId } from '@/lib/ids'
import { useSettingsNavigation } from '@/app/use-settings-navigation'
import { routeHash, type Page, type SaveFunction, type RemoveFunction, type Route, type EditorNavigation } from '@/lib/settings-route'
import { SettingsContent, SettingsHeading } from '@/components/layout/SettingsLayout'
import { Button } from '@/components/ui/button'
import { Toaster } from '@/components/ui/sonner'
import { cn } from '@/lib/utils'
import { LoginScreen } from './app/LoginScreen'
import { settingsActions } from './app/settings-actions'

const AssistantGenerationChat = lazy(() =>
  import('@/features/generation/AssistantGenerationChat').then((m) => ({ default: m.AssistantGenerationChat })),
)

const ComfyUIInstances = lazy(() => import('@/features/instances/ComfyUIInstances').then((m) => ({ default: m.ComfyUIInstances })))

const ModelEditor = lazy(() => import('@/features/models/ModelEditor').then((m) => ({ default: m.ModelEditor })))

const GuideEditor = lazy(() => import('@/features/guides/GuideEditor').then((m) => ({ default: m.GuideEditor })))

const RequestLogs = lazy(() => import('@/features/logs/RequestLogs').then((m) => ({ default: m.RequestLogs })))

const SecurityPanel = lazy(() => import('@/features/security/SecurityPanel').then((m) => ({ default: m.SecurityPanel })))

const DeveloperPanel = lazy(() => import('@/features/developer/DeveloperPanel').then((m) => ({ default: m.DeveloperPanel })))

const ProviderPanel = lazy(() => import('@/features/providers/ProviderPanel').then((m) => ({ default: m.ProviderPanel })))

type Workflow = {
  id: string
  name: string
  path?: string
  api_json?: string
  input_bindings?: { key: string; label: string; node_id: string; field: string }[]
  comfyui_instance_id?: string | null
  output_node_id: string
  enabled: boolean
  comfyui_token_configured?: boolean
  api_json_configured?: boolean
  comfyui_token?: string
}

type VideoModel = {
  comfyui_instance_id?: string | null
  config_json?: import('@/lib/api').ModelConfigJson
  plans?: import('@/lib/api').GenerationModel['plans']
  id: string
  name: string
  description: string
  context_ir_enabled: boolean
  ir_provider_id?: string | null
  ir_provider_ids?: string[]
  enabled: boolean
  workflows: Workflow[]
  workflows_json?: Workflow[]
  capabilities?: Capabilities
  [key: string]: unknown
}

type Bootstrap = {
  counts: Record<string, number>
  comfyuiInstances: ComfyUIInstance[]
  llmProviders: any[]
  videoModels: VideoModel[]
  modelPresets?: any[]
  modelGuides: any[]
  maxMediaBytes: number
}

type Notice = { kind: 'ok' | 'error'; text: string }

function PanelFallback() {
  return (
    <div role="status" className="w-full flex-1 space-y-4 pt-4">
      <span className="sr-only">正在加载页面</span>
      <div className="h-8 w-40 rounded bg-muted motion-safe:animate-pulse" />
      <div className="h-52 rounded-xl bg-muted/50 motion-safe:animate-pulse" />
    </div>
  )
}

const nav = [
  { id: 'overview', label: '设置概览', icon: LayoutDashboard },
  { id: 'instances', label: '生成后端', icon: Server },
  { id: 'models', label: '生成模型', icon: FileJson },
  { id: 'upscale', label: 'ComfyUI 超分工作流', icon: Scaling },
  { id: 'providers', label: 'LLM 提供商', icon: Bot },
  { id: 'guides', label: '模型指南', icon: Wrench },
  { id: 'logs', label: '请求与日志', icon: Activity },
  { id: 'security', label: '安全设置', icon: ShieldCheck },
  { id: 'developer', label: '开发者', icon: Code2 },
] as const

function App() {
  const { confirm, dialog: confirmDialog } = useConfirm()
  const { route, navigation, navigate, canLeave, reset } = useSettingsNavigation(confirm)
  const active = route.page
  const [data, setData] = useState<Bootstrap | null>(null)
  const chatModels = useMemo(() => availableModels(data), [data])
  const [loadError, setLoadError] = useState('')
  const [chatMounted, setChatMounted] = useState(active === 'chat')
  const [pendingRegenerate, setPendingRegenerate] = useState<{ id: string; detail: any } | null>(null)
  const [mobileNavOpen, setMobileNavOpen] = useState(false)
  const [authState, setAuthState] = useState<'checking' | 'required' | 'authenticated'>('checking')
  const [authRequired, setAuthRequired] = useState(true)
  const openTask = (id: string) => navigate('logs', id)
  const editAndRegenerate = (detail: any) => {
    setPendingRegenerate({ id: createId(), detail })
    navigate('chat')
  }
  const setNotice = (notice: Notice | null) => {
    if (notice) (notice.kind === 'ok' ? toast.success : toast.error)(notice.text)
  }

  useWorkspaceNavigation({ active, setChatMounted, setMobileNavOpen, route, mobileNavOpen })

  const { login, logout, handlePasswordChanged } = sessionActions({ setAuthState, setAuthRequired, setChatMounted, canLeave, setData, reset })

  const refresh = refreshSettings(setLoadError, setData, data)
  useSessionCheck(setAuthState, setAuthRequired, authState, refresh)

  const { save, remove }: { save: SaveFunction; remove: RemoveFunction } = settingsActions(refresh, confirm)

  if (authState === 'checking') return <BootstrapStatus error="" refresh={refresh} checking />
  if (authState === 'required')
    return (
      <>
        <Toaster />
        <LoginScreen onLogin={login} />
      </>
    )
  if (!data) return <BootstrapStatus error={loadError} refresh={refresh} />
  const isChat = active === 'chat'
  const title = isChat ? '' : nav.find((item) => item.id === active)!.label
  const { mobileMenu, settingsNavigation } = renderNavigation({ active, setMobileNavOpen, navigate, mobileNavOpen, authRequired, logout })

  return (
    <>
      <Toaster settings={!isChat} />
      <div className={cn('flex h-svh min-h-0 flex-col overflow-hidden', isChat ? 'bg-muted/20' : 'bg-background')}>
        <WorkspaceHeader
          title={title}
          isChat={isChat}
          navigationTrigger={!isChat && mobileMenu}
          onSwitchWorkspace={() => navigate(isChat ? 'overview' : 'chat')}
        />
        {/* Keep the conversation and its composer mounted once visited so drafts survive hopping to settings. */}
        {chatMounted && (
          <main aria-labelledby="workspace-title" className={cn('workspace-frame min-h-0 flex-1 overflow-hidden', isChat ? 'flex' : 'hidden')}>
            <Suspense fallback={<PanelFallback />}>
              <AssistantGenerationChat
                models={chatModels}
                maxMediaBytes={data.maxMediaBytes || 100 * 1024 * 1024}
                authRequired={authRequired}
                pendingDraft={pendingRegenerate}
                onConsumePendingDraft={(id) => setPendingRegenerate((current) => (current?.id === id ? null : current))}
                onOpenTask={openTask}
                onOpenSettings={() => navigate('overview')}
                onLogout={() => void logout()}
              />
            </Suspense>
          </main>
        )}
        {renderSettingsWorkspace({
          isChat,
          settingsNavigation,
          loadError,
          refresh,
          active,
          route,
          data,
          navigate,
          navigation,
          save,
          remove,
          openTask,
          editAndRegenerate,
          handlePasswordChanged,
          setNotice,
        })}
        {confirmDialog}
      </div>
    </>
  )
}

type RenderSettingsOptions = {
  active: string
  route: Route
  data: Bootstrap
  navigate: (page: Page, taskId?: string) => void
  navigation: EditorNavigation
  save: SaveFunction
  remove: RemoveFunction
  refresh: () => Promise<void>
  openTask: (id: string) => void
  editAndRegenerate: (detail: any) => void
  handlePasswordChanged: () => void
  setNotice: (notice: Notice | null) => void
}

function availableModels(data: Bootstrap | null) {
  if (!data) return []
  const enabled = new Set(data.comfyuiInstances.filter((backend) => backend.enabled).map((backend) => backend.id))
  return data.videoModels.filter((model) => {
    if (isVideoUpscaleModel(model) && model.comfyui_instance_id) return enabled.has(model.comfyui_instance_id)
    return !model.plans?.length || enabled.has(model.plans[0].backend_id)
  })
}

function refreshSettings(
  setLoadError: React.Dispatch<React.SetStateAction<string>>,
  setData: React.Dispatch<React.SetStateAction<Bootstrap | null>>,
  data: Bootstrap | null,
) {
  return async () => {
    setLoadError('')
    try {
      const payload = (await api('/admin/bootstrap')) as Bootstrap & {
        generationBackends?: ComfyUIInstance[]
        generationModels?: VideoModel[]
      }
      setData({
        ...payload,
        comfyuiInstances: payload.generationBackends ?? payload.comfyuiInstances,
        videoModels: payload.generationModels ?? payload.videoModels,
      })
    } catch (error) {
      const message = error instanceof Error ? error.message : '读取配置失败'
      setLoadError(message)
      if (data) toast.error('刷新失败', { description: message })
    }
  }
}

type RenderSettingsWorkspaceOptions = {
  isChat: boolean
  settingsNavigation: React.JSX.Element
  loadError: string
  refresh: () => Promise<void>
  active: string
  route: Route
  data: Bootstrap
  navigate: (page: Page, taskId?: string) => void
  navigation: EditorNavigation
  save: SaveFunction
  remove: RemoveFunction
  openTask: (id: string) => void
  editAndRegenerate: (detail: any) => void
  handlePasswordChanged: () => void
  setNotice: (notice: Notice | null) => void
}

function renderSettingsWorkspace({
  isChat,
  settingsNavigation,
  loadError,
  refresh,
  active,
  route,
  data,
  navigate,
  navigation,
  save,
  remove,
  openTask,
  editAndRegenerate,
  handlePasswordChanged,
  setNotice,
}: RenderSettingsWorkspaceOptions) {
  return (
    <>
      {!isChat && (
        <div className="workspace-frame flex min-h-0 flex-1">
          <aside className="hidden w-56 shrink-0 flex-col gap-8 overflow-y-auto border-r border-sidebar-border bg-sidebar px-3 pt-5 text-sidebar-foreground lg:flex">
            {settingsNavigation}
          </aside>
          <main aria-labelledby="workspace-title" className="flex min-h-0 min-w-0 flex-1 flex-col">
            {loadError && (
              <div role="alert" className="flex items-center justify-between gap-3 bg-warning-surface px-4 py-2 text-sm text-warning">
                刷新失败，当前显示上次加载的配置。
                <Button size="sm" variant="outline" onClick={() => void refresh()}>
                  重新加载
                </Button>
              </div>
            )}
            {renderSettings({
              active,
              route,
              data,
              navigate,
              navigation,
              save,
              remove,
              refresh,
              openTask,
              editAndRegenerate,
              handlePasswordChanged,
              setNotice,
            })}
          </main>
        </div>
      )}
    </>
  )
}

function renderSettings({
  active,
  route,
  data,
  navigate,
  navigation,
  save,
  remove,
  refresh,
  openTask,
  editAndRegenerate,
  handlePasswordChanged,
  setNotice,
}: RenderSettingsOptions) {
  return (
    <SettingsContent key={active} detail={route.editor || route.taskId ? routeHash(route) : ''}>
      <Suspense fallback={<PanelFallback />}>
        {active === 'overview' && <Overview data={data} onNavigate={navigate} />}
        {(active === 'models' || active === 'upscale') && (
          <ModelEditor key={active} upscale={active === 'upscale'} data={data} navigation={navigation} save={save} remove={remove} onNavigate={navigate} onRefresh={refresh} />
        )}
        {active === 'instances' && <ComfyUIInstances items={data.comfyuiInstances || []} navigation={navigation} onRefresh={refresh} />}
        {active === 'providers' && <ProviderPanel items={data.llmProviders} navigation={navigation} save={save} remove={remove} />}
        {active === 'guides' && <GuideEditor items={data.modelGuides || []} navigation={navigation} save={save} remove={remove} />}
        {active === 'logs' && (
          <RequestLogs
            taskId={route.taskId || ''}
            models={availableModels(data)}
            onOpenTask={openTask}
            onEditRegenerate={editAndRegenerate}
            onBack={navigation.onBack}
          />
        )}
        {active === 'security' && <SecurityPanel onPasswordChanged={handlePasswordChanged} onDirtyChange={navigation.onDirtyChange} />}
        {active === 'developer' && <DeveloperPanel setNotice={setNotice} />}
      </Suspense>
    </SettingsContent>
  )
}

type UseWorkspaceNavigationOptions = {
  active: string
  setChatMounted: React.Dispatch<React.SetStateAction<boolean>>
  setMobileNavOpen: React.Dispatch<React.SetStateAction<boolean>>
  route: Route
  mobileNavOpen: boolean
}

function useWorkspaceNavigation({ active, setChatMounted, setMobileNavOpen, route, mobileNavOpen }: UseWorkspaceNavigationOptions) {
  useEffect(() => {
    if (active === 'chat') setChatMounted(true)
    setMobileNavOpen(false)
  }, [route])

  useEffect(() => {
    if (!mobileNavOpen) return
    const desktop = window.matchMedia('(min-width: 64rem)')
    const closeOnDesktop = () => {
      if (desktop.matches) setMobileNavOpen(false)
    }
    desktop.addEventListener('change', closeOnDesktop)
    return () => desktop.removeEventListener('change', closeOnDesktop)
  }, [mobileNavOpen])
}

type SessionActionsOptions = {
  setAuthState: React.Dispatch<React.SetStateAction<'checking' | 'required' | 'authenticated'>>
  setAuthRequired: React.Dispatch<React.SetStateAction<boolean>>
  setChatMounted: React.Dispatch<React.SetStateAction<boolean>>
  canLeave: () => Promise<boolean>
  setData: React.Dispatch<React.SetStateAction<Bootstrap | null>>
  reset: () => void
}

function sessionActions({ setAuthState, setAuthRequired, setChatMounted, canLeave, setData, reset }: SessionActionsOptions) {
  const login = async (password: string): Promise<string | null> => {
    try {
      const response = await fetch('/auth/login', {
        method: 'POST',
        headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
        body: JSON.stringify({ password }),
      })
      const payload = await response.json().catch(() => ({}))
      if (!response.ok) return typeof payload?.detail === 'object' ? payload.detail.message || '密码错误' : payload?.detail || '密码错误'
      setAuthRequired(payload?.required !== false)
      setAuthState('authenticated')
      return null
    } catch {
      return '无法连接到服务，请稍后重试'
    }
  }

  const stopBackgroundSessions = () => {
    chatJobs.stopAll()
    chatStore.close()
    setChatMounted(false)
  }

  const logout = async () => {
    if (!(await canLeave())) return
    stopBackgroundSessions()
    try {
      await fetch('/auth/logout', { method: 'POST', headers: { Accept: 'application/json' } })
    } finally {
      setData(null)
      setAuthState('required')
      reset()
    }
  }

  const handlePasswordChanged = () => {
    stopBackgroundSessions()
    setData(null)
    setAuthState('required')
    reset()
  }
  return { login, logout, handlePasswordChanged }
}

function useSessionCheck(
  setAuthState: React.Dispatch<React.SetStateAction<'checking' | 'required' | 'authenticated'>>,
  setAuthRequired: React.Dispatch<React.SetStateAction<boolean>>,
  authState: string,
  refresh: () => Promise<void>,
) {
  useEffect(() => {
    let activeRequest = true
    void fetch('/auth/session', { headers: { Accept: 'application/json' } })
      .then(async (response) => {
        if (!activeRequest) return
        if (response.ok) {
          const payload = await response.json().catch(() => ({}))
          if (!activeRequest) return
          setAuthRequired(payload?.required !== false)
          setAuthState('authenticated')
        } else setAuthState('required')
      })
      .catch(() => {
        if (activeRequest) setAuthState('required')
      })
    return () => {
      activeRequest = false
    }
  }, [])
  useEffect(() => {
    if (authState === 'authenticated') void refresh()
  }, [authState])
}

type RenderNavigationOptions = {
  active: string
  setMobileNavOpen: React.Dispatch<React.SetStateAction<boolean>>
  navigate: (page: Page, taskId?: string) => void
  mobileNavOpen: boolean
  authRequired: boolean
  logout: () => Promise<void>
}

function renderNavigation({ active, setMobileNavOpen, navigate, mobileNavOpen, authRequired, logout }: RenderNavigationOptions) {
  const handleLogout = () => {
    setMobileNavOpen(false)
    void logout()
  }
  const settingsNavigation = (
    <>
      <nav aria-label="设置导航" className="space-y-1">
        {nav.map(({ id, label, icon: Icon }) => (
          <div key={id}>
            {(id === 'instances' || id === 'logs') && (
              <p className="px-3 pb-2 pt-5 text-xs font-medium text-muted-foreground">{id === 'instances' ? '生成配置' : '系统管理'}</p>
            )}
            <a
              href={'#' + id}
              aria-current={active === id ? 'page' : undefined}
              onClick={(event) => {
                if (event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return
                event.preventDefault()
                setMobileNavOpen(false)
                navigate(id)
              }}
              className={cn(
                'flex min-h-11 w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-sm text-sidebar-foreground/85 transition-colors hover:bg-sidebar-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sidebar-ring',
                active === id && 'bg-sidebar-accent font-semibold text-sidebar-accent-foreground',
              )}
            >
              <Icon aria-hidden="true" className="size-4" />
              {label}
            </a>
          </div>
        ))}
      </nav>
      <div className="mt-auto border-t border-sidebar-border py-3">
        <SidebarUserMenu authRequired={authRequired} onLogout={handleLogout} />
      </div>
    </>
  )
  const mobileMenu = (
    <Sheet open={mobileNavOpen} onOpenChange={setMobileNavOpen}>
      <SheetTrigger asChild>
        <Button variant="ghost" size="icon" className="lg:hidden" aria-label="打开设置导航">
          <Menu className="size-5" />
        </Button>
      </SheetTrigger>
      <SheetContent
        side="left"
        closeLabel="关闭导航"
        aria-describedby={undefined}
        className="flex w-[min(86vw,20rem)] flex-col overflow-y-auto bg-sidebar px-4 pt-5 text-sidebar-foreground"
      >
        <SheetTitle className="pl-3">设置导航</SheetTitle>
        {settingsNavigation}
      </SheetContent>
    </Sheet>
  )
  return { mobileMenu, settingsNavigation }
}

function Overview({ data, onNavigate }: { data: Bootstrap; onNavigate: (id: Page) => void }) {
  const count = (items: { enabled: boolean }[]) => items.filter((item) => item.enabled !== false).length + ' / ' + items.length + ' 已启用'
  const split = nav.findIndex(({ id }) => id === 'logs')
  const details = {
    instances: ['配置 ComfyUI 或 Tela 服务，检查连接与模型目录', count(data.comfyuiInstances || [])],
    models: ['管理图片和视频生成模型的能力与执行方案', count(data.videoModels.filter((item) => !isVideoUpscaleModel(item)))],
    upscale: ['管理 ComfyUI 的独立视频超分工作流', count(data.videoModels.filter(isVideoUpscaleModel))],
    providers: ['管理 Context IR 使用的接口和模型目录', count(data.llmProviders)],
    guides: ['编辑系统提示词，导入和维护技能文件', count(data.modelGuides)],
    logs: ['查看任务进度、生成结果和错误详情', (data.counts.requests || 0) + ' 条记录'],
    security: ['修改登录密码和长期 API Key', ''],
    developer: ['查看 API 文档，获取 MCP 配置和 Toonflow 适配器', ''],
  }
  return (
    <div className="space-y-7">
      <SettingsHeading title="设置概览" description="管理生成服务的配置，查看请求记录与接入方式。" />
      {(['生成配置', '系统管理'] as const).map((group, index) => (
        <section key={group} className="space-y-3">
          <h3 className="font-semibold">{group}</h3>
          <div className="divide-y rounded-xl border bg-card">
            {nav.slice(index ? split : 1, index ? undefined : split).map(({ id, label, icon: Icon }) => {
              if (id === 'overview') return null
              const [hint, status] = details[id]
              return (
                <button
                  key={id}
                  type="button"
                  onClick={() => onNavigate(id)}
                  className="flex w-full items-center gap-3 px-4 py-4 text-left first:rounded-t-xl last:rounded-b-xl hover:bg-muted/50 focus-visible:outline-2 focus-visible:outline-ring sm:gap-5 sm:px-5"
                >
                  <Icon className="size-5 shrink-0 text-muted-foreground" />
                  <div className="min-w-0 flex-1 space-y-1 text-sm">
                    <p className="font-medium">{label}</p>
                    <p className="text-muted-foreground">{hint}</p>
                    {status && <span className="block text-xs tabular-nums sm:hidden">{status}</span>}
                  </div>
                  <span className="hidden text-sm tabular-nums text-muted-foreground sm:block">{status}</span>
                  <ChevronRight className="size-4 shrink-0 text-muted-foreground" />
                </button>
              )
            })}
          </div>
        </section>
      ))}
    </div>
  )
}

export default App

function BootstrapStatus({ error, refresh, checking = false }: { error: string; refresh: () => Promise<void>; checking?: boolean }) {
  if (error)
    return (
      <div className="grid min-h-svh place-content-center justify-items-center gap-4 px-5 text-center">
        <p role="alert">无法加载设置，{error}</p>
        <Button onClick={() => void refresh()}>
          <RefreshCw />
          重试
        </Button>
      </div>
    )

  return (
    <div className="bg-background flex min-h-screen items-center justify-center">
      <RefreshCw aria-label={checking ? '正在检查登录状态' : '正在加载配置'} className="text-primary size-6 animate-spin" />
    </div>
  )
}
