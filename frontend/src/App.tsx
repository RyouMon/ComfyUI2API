import { lazy, Suspense, useEffect, useState, type FormEvent } from 'react'
import { toast } from 'sonner'
import {
  Activity, Bot, ChevronRight, Code2, FileJson, KeyRound, LayoutDashboard,
  Loader2, Menu, RefreshCw, Server, ShieldCheck, Wrench,
} from 'lucide-react'
import { WorkspaceHeader } from '@/components/WorkspaceHeader'
import { Sheet, SheetContent, SheetTitle, SheetTrigger } from '@/components/ui/sheet'
import { useConfirm } from '@/components/ui/confirm-dialog'
import type { ComfyUIInstance } from '@/components/ComfyUIInstances'
import { api, type Capabilities } from '@/lib/api'
import { chatJobs } from '@/lib/chat-jobs'
import { chatStore } from '@/lib/chat-store'
import { createId } from '@/lib/ids'
import { useSettingsNavigation } from '@/lib/use-settings-navigation'
import { routeHash, type Page, type SaveFunction, type RemoveFunction } from '@/lib/settings-route'
import { SettingsContent, SettingsHeading } from '@/components/SettingsLayout'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Toaster } from '@/components/ui/sonner'
import { cn } from '@/lib/utils'

const AssistantGenerationChat = lazy(() => import('@/components/AssistantGenerationChat').then(m => ({ default: m.AssistantGenerationChat })))
const ComfyUIInstances = lazy(() => import('@/components/ComfyUIInstances').then(m => ({ default: m.ComfyUIInstances })))
const ModelEditor = lazy(() => import('@/components/ModelEditor').then(m => ({ default: m.ModelEditor })))
const GuideEditor = lazy(() => import('@/components/GuideEditor').then(m => ({ default: m.GuideEditor })))
const RequestLogs = lazy(() => import('@/components/RequestLogs').then(m => ({ default: m.RequestLogs })))

const SecurityPanel = lazy(() => import('@/components/SecurityPanel').then(m => ({ default: m.SecurityPanel })))
const DeveloperPanel = lazy(() => import('@/components/DeveloperPanel').then(m => ({ default: m.DeveloperPanel })))
const ProviderPanel = lazy(() => import('@/components/ProviderPanel').then(m => ({ default: m.ProviderPanel })))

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
  id: string
  name: string
  description: string
  context_ir_enabled: boolean
  ir_provider_id?: string | null
  ir_provider_ids?: string[]
  system_prompt_id?: string | null
  enabled: boolean
  workflows: Workflow[]
  workflows_json?: Workflow[]
  capabilities?: Capabilities
  [key: string]: unknown
}
type Bootstrap = {
  service: string
  version: string
  counts: Record<string, number>
  comfyuiInstances: ComfyUIInstance[]
  llmProviders: any[]
  videoModels: VideoModel[]
  modelPresets?: any[]
  skills: any[]
  systemPrompts: any[]
  modelGuides: any[]
  maxMediaBytes: number
}
type Notice = { kind: 'ok' | 'error'; text: string }

function PanelFallback() {
  return <div role="status" className="w-full flex-1 space-y-4 pt-4">
    <span className="sr-only">正在加载页面</span>
    <div className="h-8 w-40 rounded bg-muted motion-safe:animate-pulse" />
    <div className="h-52 rounded-xl bg-muted/50 motion-safe:animate-pulse" />
  </div>
}

function LoginScreen({ onLogin }: { onLogin: (password: string) => Promise<string | null> }) {
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      const message = await onLogin(password)
      if (message) setError(message)
      else setPassword('')
    } finally { setBusy(false) }
  }
  return <div className="bg-muted/20 flex min-h-svh items-center justify-center px-4 py-8">
    <Card className="w-full max-w-md shadow-xl">
      <CardHeader className="space-y-4 text-center">
        <div className="bg-primary/10 text-primary mx-auto flex size-14 items-center justify-center rounded-2xl"><KeyRound className="size-7" /></div>
        <div><CardTitle className="text-2xl">登录 ComfyUI2API</CardTitle><CardDescription className="mt-2">输入部署时设置的访问密码后继续。</CardDescription></div>
      </CardHeader>
      <CardContent><form className="space-y-4" onSubmit={submit}>
        <div className="space-y-2"><Label htmlFor="gateway-password">访问密码</Label><Input id="gateway-password" type="password" autoComplete="current-password" autoFocus value={password} onChange={(event) => setPassword(event.target.value)} placeholder="请输入密码" disabled={busy} /></div>
        {error && <p className="text-destructive text-sm" role="alert">{error}</p>}
        <Button className="w-full" type="submit" disabled={busy || !password.trim()}>{busy ? <Loader2 className="size-4 animate-spin" /> : <KeyRound className="size-4" />}{busy ? '正在验证…' : '登录'}</Button>
      </form></CardContent>
    </Card>
  </div>
}

const nav = [
  { id: 'overview', label: '设置概览', icon: LayoutDashboard },
  { id: 'models', label: '生成模型', icon: FileJson },
  { id: 'instances', label: 'ComfyUI 实例', icon: Server },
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
  const [loadError, setLoadError] = useState('')
  const [chatMounted, setChatMounted] = useState(active === 'chat')
  const [pendingRegenerate, setPendingRegenerate] = useState<{ id: string; detail: any } | null>(null)
  const [mobileNavOpen, setMobileNavOpen] = useState(false)
  const [authState, setAuthState] = useState<'checking' | 'required' | 'authenticated'>('checking')
  const openTask = (id: string) => navigate('logs', id)
  const editAndRegenerate = (detail: any) => {
    setPendingRegenerate({ id: createId(), detail })
    navigate('chat')
  }
  const setNotice = (notice: Notice | null) => { if (notice) (notice.kind === 'ok' ? toast.success : toast.error)(notice.text) }

  useEffect(() => {
    if (active === 'chat') setChatMounted(true)
    setMobileNavOpen(false)
  }, [route])

  useEffect(() => {
    if (!mobileNavOpen) return
    const desktop = window.matchMedia('(min-width: 64rem)')
    const closeOnDesktop = () => { if (desktop.matches) setMobileNavOpen(false) }
    desktop.addEventListener('change', closeOnDesktop)
    return () => desktop.removeEventListener('change', closeOnDesktop)
  }, [mobileNavOpen])


  const login = async (password: string): Promise<string | null> => {
    try {
      const response = await fetch('/auth/login', { method: 'POST', headers: { Accept: 'application/json', 'Content-Type': 'application/json' }, body: JSON.stringify({ password }) })
      const payload = await response.json().catch(() => ({}))
      if (!response.ok) return typeof payload?.detail === 'object' ? payload.detail.message || '密码错误' : payload?.detail || '密码错误'
      setAuthState('authenticated')
      return null
    } catch { return '无法连接到服务，请稍后重试' }
  }

  const stopBackgroundSessions = () => {
    chatJobs.stopAll()
    chatStore.close()
    setChatMounted(false)
  }

  const logout = async () => {
    if (!(await canLeave())) return
    stopBackgroundSessions()
    try { await fetch('/auth/logout', { method: 'POST', headers: { Accept: 'application/json' } }) }
    finally { setData(null); setAuthState('required'); reset() }
  }

  const handlePasswordChanged = () => {
    stopBackgroundSessions()
    setData(null)
    setAuthState('required')
    reset()
  }

  const refresh = async () => {
    setLoadError('')
    try {
      setData(await api('/admin/bootstrap') as Bootstrap)
    } catch (error) {
      const message = error instanceof Error ? error.message : '读取配置失败'
      setLoadError(message)
      if (data) toast.error('刷新失败', { description: message })
    }
  }
  useEffect(() => {
    let activeRequest = true
    void fetch('/auth/session', { headers: { Accept: 'application/json' } }).then(async (response) => {
      if (!activeRequest) return
      if (response.ok) setAuthState('authenticated')
      else setAuthState('required')
    }).catch(() => { if (activeRequest) setAuthState('required') })
    return () => { activeRequest = false }
  }, [])
  useEffect(() => { if (authState === 'authenticated') void refresh() }, [authState])

  const save: SaveFunction = async (path, method, payload, id, options = {}) => {
    const deleting = method === 'DELETE'
    const notification = options.silent ? undefined : toast.loading(deleting ? '正在删除…' : '正在保存…')
    try {
      await api(path + (id ? '/' + encodeURIComponent(id) : ''), { method, body: JSON.stringify(payload) })
      if (options.refresh !== false) await refresh()
      if (!options.silent) toast.success(deleting ? '已删除' : '保存成功', { id: notification, description: payload.name || undefined })
      return true
    } catch (error) {
      if (!options.silent) toast.error(deleting ? '删除失败' : '保存失败', { id: notification, description: error instanceof Error ? error.message : '请稍后重试' })
      return false
    }
  }
  const remove: RemoveFunction = async (path, id, name) => {
    const accepted = await confirm({
      title: '删除「' + name + '」？',
      description: '删除后无法恢复，未保存的修改也将丢失。',
      confirmLabel: '确认删除',
      destructive: true,
    })
    return accepted && save(path, 'DELETE', {}, id)
  }

  if (authState === 'checking') return <div className="bg-background flex min-h-screen items-center justify-center"><RefreshCw aria-label="正在检查登录状态" className="text-primary size-6 animate-spin" /></div>
  if (authState === 'required') return <><Toaster /><LoginScreen onLogin={login} /></>
  if (!data && loadError) return <div className="grid min-h-svh place-content-center justify-items-center gap-4 px-5 text-center">
    <p role="alert">无法加载设置，{loadError}</p><Button onClick={() => void refresh()}><RefreshCw />重试</Button>
  </div>
  if (!data) return <div className="bg-background flex min-h-screen items-center justify-center"><RefreshCw aria-label="正在加载配置" className="text-primary size-6 animate-spin" /></div>
  const isChat = active === 'chat'
  const title = isChat ? '对话式媒体创作' : nav.find(item => item.id === active)!.label
  const settingsNavigation = <>
    <nav aria-label="设置导航" className="space-y-1">
      {nav.map(({ id, label, icon: Icon }) => (
        <div key={id}>
          {(id === 'models' || id === 'logs') && <p className="px-3 pb-2 pt-5 text-xs font-medium text-muted-foreground">{id === 'models' ? '生成配置' : '系统管理'}</p>}
          <a href={'#' + id} aria-current={active === id ? 'page' : undefined}
            onClick={event => {
              if (event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return
              event.preventDefault()
              setMobileNavOpen(false)
              navigate(id)
            }}
            className={cn('flex min-h-11 w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-sm text-sidebar-foreground/85 transition-colors hover:bg-sidebar-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sidebar-ring', active === id && 'bg-sidebar-accent font-semibold text-sidebar-accent-foreground')}>
            <Icon aria-hidden="true" className="size-4" />{label}
          </a>
        </div>
      ))}
    </nav>
    <div className="mt-auto flex items-center justify-between gap-2 border-t px-3 py-4 text-xs text-muted-foreground">
      <span className="flex items-center gap-2"><span className={cn('size-1.5 rounded-full', loadError ? 'bg-warning' : 'bg-success')} aria-hidden="true" />{loadError ? '刷新失败' : '配置中心在线'}</span>
      <span className="tabular-nums">v{data.version}</span>
    </div>
  </>
  const mobileMenu = <Sheet open={mobileNavOpen} onOpenChange={setMobileNavOpen}>
    <SheetTrigger asChild>
      <Button variant="ghost" size="icon" className="lg:hidden" aria-label="打开设置导航"><Menu className="size-5" /></Button>
    </SheetTrigger>
    <SheetContent side="left" closeLabel="关闭导航" aria-describedby={undefined}
      className="flex w-[min(86vw,20rem)] flex-col overflow-y-auto bg-sidebar px-4 pt-5 text-sidebar-foreground">
      <SheetTitle className="pl-3">设置导航</SheetTitle>
      {settingsNavigation}
    </SheetContent>
  </Sheet>

  return (
    <>
    <Toaster settings={!isChat} />
    <div className={cn('flex h-svh min-h-0 flex-col overflow-hidden', isChat ? 'bg-muted/20' : 'bg-background')}>
      <WorkspaceHeader title={title} isChat={isChat} navigationTrigger={!isChat && mobileMenu}
        onSwitchWorkspace={() => navigate(isChat ? 'overview' : 'chat')} onLogout={() => void logout()} />
      {/* Keep the conversation and its composer mounted once visited so drafts survive hopping to settings. */}
      {chatMounted && (
        <main aria-labelledby="workspace-title" className={cn('workspace-frame min-h-0 flex-1 overflow-hidden', isChat ? 'flex' : 'hidden')}>
          <Suspense fallback={<PanelFallback />}>
            <AssistantGenerationChat models={data.videoModels} maxMediaBytes={data.maxMediaBytes || 100 * 1024 * 1024}
              pendingDraft={pendingRegenerate}
              onConsumePendingDraft={(id) => setPendingRegenerate((current) => current?.id === id ? null : current)}
              onOpenTask={openTask} onOpenSettings={() => navigate('overview')} />
          </Suspense>
        </main>
      )}
      {!isChat && (
        <div className="workspace-frame flex min-h-0 flex-1">
          <aside className="hidden w-56 shrink-0 flex-col gap-8 overflow-y-auto border-r border-sidebar-border bg-sidebar px-3 pt-5 text-sidebar-foreground lg:flex">
            {settingsNavigation}
          </aside>
          <main aria-labelledby="workspace-title" className="flex min-h-0 min-w-0 flex-1 flex-col">
            {loadError && <div role="alert" className="flex items-center justify-between gap-3 bg-warning-surface px-4 py-2 text-sm text-warning">
              刷新失败，当前显示上次加载的配置。<Button size="sm" variant="outline" onClick={() => void refresh()}>重新加载</Button>
            </div>}
            <SettingsContent key={active} detail={route.editor || route.taskId ? routeHash(route) : ''}>
              <Suspense fallback={<PanelFallback />}>
                {active === 'overview' && <Overview data={data} onNavigate={navigate} />}
                {active === 'models' && <ModelEditor data={data} navigation={navigation} save={save} remove={remove} onNavigate={navigate} onRefresh={refresh} />}
                {active === 'instances' && <ComfyUIInstances items={data.comfyuiInstances || []} navigation={navigation} onRefresh={refresh} />}
                {active === 'providers' && <ProviderPanel items={data.llmProviders} navigation={navigation} save={save} remove={remove} />}
                {active === 'guides' && <GuideEditor items={data.modelGuides || []} navigation={navigation} save={save} remove={remove} />}
                {active === 'logs' && <RequestLogs taskId={route.taskId || ''} models={data.videoModels} onOpenTask={openTask} onEditRegenerate={editAndRegenerate} onBack={navigation.onBack} />}
                {active === 'security' && <SecurityPanel onPasswordChanged={handlePasswordChanged} onDirtyChange={navigation.onDirtyChange} />}
                {active === 'developer' && <DeveloperPanel setNotice={setNotice} />}
              </Suspense>
            </SettingsContent>
          </main>
        </div>
      )}
      {confirmDialog}
    </div>
    </>
  )
}

function Overview({ data, onNavigate }: { data: Bootstrap; onNavigate: (id: Page) => void }) {
  const count = (items: { enabled: boolean }[]) => items.filter(item => item.enabled !== false).length + ' / ' + items.length + ' 已启用'
  const details = {
    models: ['管理图片、视频和超分模型的生成能力与工作流', count(data.videoModels)],
    instances: ['配置 ComfyUI 地址与认证，检查连接状态', count(data.comfyuiInstances || [])],
    providers: ['管理 Context IR 使用的接口和模型目录', count(data.llmProviders)],
    guides: ['编辑系统提示词，导入和维护技能文件', count(data.modelGuides)],
    logs: ['查看任务进度、生成结果和错误详情', (data.counts.requests || 0) + ' 条记录'],
    security: ['修改登录密码和长期 API Key', ''],
    developer: ['查看 API 文档，获取 MCP 配置和 Toonflow 适配器', ''],
  }
  return <div className="space-y-7">
    <SettingsHeading title="设置概览" description="管理生成服务的配置，查看请求记录与接入方式。" />
    {(['生成配置', '系统管理'] as const).map((group, index) => <section key={group} className="space-y-3">
      <h3 className="font-semibold">{group}</h3>
      <div className="divide-y rounded-xl border bg-card">
        {nav.slice(index ? 5 : 1, index ? undefined : 5).map(({ id, label, icon: Icon }) => {
          if (id === 'overview') return null
          const [hint, status] = details[id]
          return <button key={id} type="button" onClick={() => onNavigate(id)}
            className="flex w-full items-center gap-3 px-4 py-4 text-left first:rounded-t-xl last:rounded-b-xl hover:bg-muted/50 focus-visible:outline-2 focus-visible:outline-ring sm:gap-5 sm:px-5">
            <Icon className="size-5 shrink-0 text-muted-foreground" />
            <div className="min-w-0 flex-1 space-y-1 text-sm">
              <p className="font-medium">{label}</p>
              <p className="text-muted-foreground">{hint}</p>
              {status && <span className="block text-xs tabular-nums sm:hidden">{status}</span>}
            </div>
            <span className="hidden text-sm tabular-nums text-muted-foreground sm:block">{status}</span>
            <ChevronRight className="size-4 shrink-0 text-muted-foreground" />
          </button>
        })}
      </div>
    </section>)}
  </div>
}

export default App
