import { lazy, Suspense, useEffect, useId, useState, type FormEvent } from 'react'
import { toast } from 'sonner'
import { WorkspaceHeader } from '@/components/WorkspaceHeader'
import { Sheet, SheetContent, SheetTitle, SheetTrigger } from '@/components/ui/sheet'
import { useConfirm } from '@/components/ui/confirm-dialog'
import type { ComfyUIInstance } from '@/components/ComfyUIInstances'
import { api, type Capabilities } from '@/lib/api'
import { chatJobs } from '@/lib/chat-jobs'
import { chatStore } from '@/lib/chat-store'
import { buildProviderSaveRequest, buildProviderTestPayload, normalizeProviderModels, providerModelsForSave, type ProviderModel } from '@/lib/provider-models'
import {
  Activity,
  Bot,
  Boxes,
  Check,
  Code2,
  Copy,
  Download,
  Eye,
  EyeOff,
  ExternalLink,
  FileJson,
  Gauge,
  KeyRound,
  LayoutDashboard,
  Loader2,
  Menu,
  Plus,
  RefreshCw,
  Save,
  Server,
  ShieldCheck,
  Trash2,
  Wrench,
} from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Switch } from '@/components/ui/switch'
import { cn } from '@/lib/utils'

const AssistantGenerationChat = lazy(() => import('@/components/AssistantGenerationChat').then(m => ({ default: m.AssistantGenerationChat })))
const ComfyUIInstances = lazy(() => import('@/components/ComfyUIInstances').then(m => ({ default: m.ComfyUIInstances })))
const ModelEditor = lazy(() => import('@/components/ModelEditor').then(m => ({ default: m.ModelEditor })))
const GuideEditor = lazy(() => import('@/components/GuideEditor').then(m => ({ default: m.GuideEditor })))
const RequestLogs = lazy(() => import('@/components/RequestLogs').then(m => ({ default: m.RequestLogs })))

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
  skills: any[]
  systemPrompts: any[]
  modelGuides: any[]
  maxMediaBytes: number
}
type Notice = { kind: 'ok' | 'error'; text: string }
type SaveOptions = { refresh?: boolean }
type SaveFunction = (path: string, method: string, payload: any, id?: string, options?: SaveOptions) => Promise<boolean>
type RemoveFunction = (path: string, id: string) => Promise<void>

async function downloadFile(path: string, filename: string): Promise<void> {
  const response = await fetch(path)
  if (!response.ok) {
    const text = await response.text()
    let detail = text
    try { const payload = JSON.parse(text); detail = typeof payload?.detail === 'string' ? payload.detail : payload?.message || text } catch { /* keep text */ }
    throw new Error(detail || '下载失败（HTTP ' + response.status + '）')
  }
  const blob = await response.blob()
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  URL.revokeObjectURL(url)
}

function PanelFallback() {
  return <div className="flex min-h-48 w-full flex-1 items-center justify-center"><RefreshCw aria-label="正在加载页面" className="size-5 animate-spin text-muted-foreground" /></div>
}

function EmptyState({ title, text }: { title: string; text: string }) {
  return <div className="border-border/70 bg-muted/20 flex min-h-40 flex-col items-center justify-center rounded-xl border border-dashed p-8 text-center"><Boxes className="text-muted-foreground mb-3 size-7" /><p className="font-medium">{title}</p><p className="text-muted-foreground mt-1 max-w-md text-sm">{text}</p></div>
}

function TextField({ label, value, onChange, placeholder, type = 'text' }: { label: string; value: string; onChange: (value: string) => void; placeholder?: string; type?: string }) {
  const id = useId()
  return <div className="min-w-0 space-y-2"><Label htmlFor={id}>{label}</Label><Input id={id} type={type} value={value} placeholder={placeholder} onChange={(event) => onChange(event.target.value)} /></div>
}

function positiveInteger(value: string): number | undefined {
  const parsed = Number(value.trim())
  return Number.isInteger(parsed) && parsed > 0 ? parsed : undefined
}

function SecretField({ label, value, onChange, visible, setVisible, placeholder }: { label: string; value: string; onChange: (value: string) => void; visible: boolean; setVisible: (visible: boolean) => void; placeholder?: string }) {
  const id = useId()
  return <div className="min-w-0 space-y-2"><Label htmlFor={id}>{label}</Label><div className="relative min-w-0"><Input id={id} className="pr-10" type={visible ? 'text' : 'password'} value={value} placeholder={placeholder} onChange={(event) => onChange(event.target.value)} /><button type="button" className="text-muted-foreground hover:text-foreground absolute inset-y-0 right-0 flex w-10 items-center justify-center rounded-r-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring" onClick={() => setVisible(!visible)} aria-label={visible ? '隐藏密钥' : '显示密钥'} title={visible ? '隐藏密钥' : '显示密钥'}>{visible ? <EyeOff className="size-4" /> : <Eye className="size-4" />}</button></div></div>
}

function generateApiKey(): string {
  const bytes = new Uint8Array(32)
  crypto.getRandomValues(bytes)
  let binary = ''
  for (const byte of bytes) binary += String.fromCharCode(byte)
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/g, '')
}

const managementPageIds = ['overview', 'models', 'instances', 'providers', 'guides', 'logs', 'security', 'developer'] as const

type RouteState = { page: 'chat' | typeof managementPageIds[number]; taskId: string }

function readRoute(): RouteState {
  const hash = location.hash.replace(/^#/, '')
  if (hash.startsWith('logs/')) return { page: 'logs', taskId: decodeURIComponent(hash.slice(5)) }
  if (managementPageIds.includes(hash as typeof managementPageIds[number])) return { page: hash as typeof managementPageIds[number], taskId: '' }
  return { page: 'chat', taskId: '' }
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

function App() {
  const initialRoute = readRoute()
  const { confirm, dialog: confirmDialog } = useConfirm()
  const [data, setData] = useState<Bootstrap | null>(null)
  const [active, setActive] = useState<RouteState['page']>(initialRoute.page)
  const [chatMounted, setChatMounted] = useState(initialRoute.page === 'chat')
  const [logTask, setLogTask] = useState(initialRoute.taskId)
  const [mobileNavOpen, setMobileNavOpen] = useState(false)
  const [authState, setAuthState] = useState<'checking' | 'required' | 'authenticated'>('checking')
  const openTask = (id: string) => { setLogTask(id); setActive('logs'); setMobileNavOpen(false); location.hash = 'logs/' + encodeURIComponent(id) }
  const setNotice = (notice: Notice | null) => { if (notice) (notice.kind === 'ok' ? toast.success : toast.error)(notice.text) }
  const [selectedModel, setSelectedModel] = useState<VideoModel | null>(null)
  const [selectedProvider, setSelectedProvider] = useState<any | null>(null)
  const [modelEditorDirty, setModelEditorDirty] = useState(false)

  useEffect(() => {
    if (active === 'chat') setChatMounted(true)
  }, [active])

  useEffect(() => {
    if (!mobileNavOpen) return
    const desktop = window.matchMedia('(min-width: 64rem)')
    const closeOnDesktop = () => { if (desktop.matches) setMobileNavOpen(false) }
    desktop.addEventListener('change', closeOnDesktop)
    return () => desktop.removeEventListener('change', closeOnDesktop)
  }, [mobileNavOpen])

  useEffect(() => {
    const sync = () => {
      const route = readRoute()
      if (active === 'models' && route.page !== 'models' && modelEditorDirty) {
        window.history.replaceState(null, '', `${window.location.pathname}${window.location.search}#models`)
        void confirm({
          title: '离开模型配置？',
          description: '当前模型有未保存修改，确定离开吗？本地草稿仍会保留。',
          confirmLabel: '离开',
        }).then((accepted) => {
          if (!accepted) return
          setModelEditorDirty(false)
          setActive(route.page)
          setLogTask(route.taskId)
          setMobileNavOpen(false)
          window.history.replaceState(null, '', `${window.location.pathname}${window.location.search}#${route.page === 'logs' && route.taskId ? 'logs/' + encodeURIComponent(route.taskId) : route.page}`)
        })
        return
      }
      setActive(route.page)
      setLogTask(route.taskId)
      setMobileNavOpen(false)
    }
    window.addEventListener('hashchange', sync)
    return () => window.removeEventListener('hashchange', sync)
  }, [active, confirm, modelEditorDirty])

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
    if (active === 'models' && modelEditorDirty) {
      const accepted = await confirm({
        title: '确定退出登录？',
        description: '当前模型有未保存修改，确定退出吗？',
        confirmLabel: '退出登录',
        destructive: true,
      })
      if (!accepted) return
    }
    stopBackgroundSessions()
    try { await fetch('/auth/logout', { method: 'POST', headers: { Accept: 'application/json' } }) } finally { setData(null); setAuthState('required') }
  }

  const handlePasswordChanged = () => {
    stopBackgroundSessions()
    setData(null)
    setAuthState('required')
    setActive('overview')
    setMobileNavOpen(false)
    location.hash = 'overview'
  }

  const refresh = async (preferredProviderId?: string) => {
    try {
      const next = await api('/admin/bootstrap') as Bootstrap
      setData(next)
      setSelectedModel((current) => current && !modelEditorDirty ? next.videoModels.find((item) => item.id === current.id) || null : current)
      setSelectedProvider((current: any) => {
        const lookupId = preferredProviderId || current?._savedId || current?.id
        if (!lookupId) return current
        const matched = next.llmProviders.find((item) => item.id === lookupId)
        return matched ? { ...matched, _savedId: matched.id } : null
      })
      setNotice(null)
    } catch (error) { setNotice({ kind: 'error', text: error instanceof Error ? error.message : '读取配置失败' }) }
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
    const notification = toast.loading(method === 'DELETE' ? '正在删除…' : '正在保存…')
    try {
      const saved = await api(path + (id ? '/' + encodeURIComponent(id) : ''), { method, body: JSON.stringify(payload) })
      const nextProviderId = path === '/admin/llm-providers' && method !== 'DELETE' && typeof saved?.id === 'string' ? saved.id : undefined
      if (options.refresh !== false) await refresh(nextProviderId)
      toast.success(method === 'DELETE' ? '已删除' : '保存成功', { id: notification, description: payload.name || undefined })
      return true
    } catch (error) {
      toast.error('保存失败', { id: notification, description: error instanceof Error ? error.message : '请稍后重试' })
      return false
    }
  }
  const remove: RemoveFunction = async (path, id) => {
    const accepted = await confirm({
      title: '删除配置？',
      description: '确定删除这项配置吗？删除后无法自动恢复。',
      confirmLabel: '确认删除',
      destructive: true,
    })
    if (!accepted) return
    await save(path, 'DELETE', {}, id)
  }
  const navigate = (id: RouteState['page']) => {
    if (active === 'models' && id !== 'models' && modelEditorDirty) {
      void confirm({
        title: '离开模型配置？',
        description: '当前模型有未保存修改，确定离开吗？本地草稿仍会保留。',
        confirmLabel: '离开',
      }).then((accepted) => {
        if (!accepted) return
        setModelEditorDirty(false)
        setActive(id)
        setLogTask('')
        setMobileNavOpen(false)
        location.hash = id
      })
      return
    }
    if (id !== 'models') setModelEditorDirty(false)
    setActive(id)
    setLogTask('')
    setMobileNavOpen(false)
    location.hash = id
  }
  const nav: Array<{ id: RouteState['page']; label: string; icon: typeof LayoutDashboard }> = [
    { id: 'overview', label: '设置概览', icon: LayoutDashboard },
    { id: 'models', label: '生成模型', icon: FileJson },
    { id: 'instances', label: 'ComfyUI 实例', icon: Server },
    { id: 'providers', label: 'LLM 提供商', icon: Bot },
    { id: 'guides', label: '模型指南', icon: Wrench },
    { id: 'logs', label: '请求与日志', icon: Activity },
    { id: 'security', label: '安全设置', icon: ShieldCheck },
    { id: 'developer', label: '开发者', icon: Code2 },
  ]
  if (authState === 'checking') return <div className="bg-background flex min-h-screen items-center justify-center"><RefreshCw aria-label="正在检查登录状态" className="text-primary size-6 animate-spin" /></div>
  if (authState === 'required') return <LoginScreen onLogin={login} />
  if (!data) return <div className="bg-background flex min-h-screen items-center justify-center"><RefreshCw aria-label="正在加载配置" className="text-primary size-6 animate-spin" /></div>
  const isChat = active === 'chat'
  const title = isChat ? '对话式媒体创作' : nav.find(item => item.id === active)!.label
  const settingsNavigation = <>
    <nav aria-label="设置导航" className="space-y-1">
      {nav.map(({ id, label, icon: Icon }) => (
        <button key={id} type="button" aria-current={active === id ? 'page' : undefined}
          onClick={() => navigate(id)}
          className={cn('flex min-h-10 w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-sm text-sidebar-foreground/85 transition-colors hover:bg-sidebar-accent hover:text-sidebar-accent-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sidebar-ring', active === id && 'bg-sidebar-accent font-medium text-sidebar-accent-foreground')}>
          <Icon aria-hidden="true" className="size-4" />{label}
        </button>
      ))}
    </nav>
    <div className="mt-8 rounded-xl border border-sidebar-border bg-sidebar-accent/40 p-4">
      <p className="flex items-center gap-2 text-sm font-medium"><Gauge className="size-4" />运行状态</p>
      <p className="mt-3 flex items-center gap-2 text-xs"><span className="size-2 rounded-full bg-success" aria-hidden="true" />配置中心在线</p>
      <p className="mt-2 text-xs text-muted-foreground tabular-nums">版本 {data.version}</p>
    </div>
  </>

  return (
    <div className="flex h-svh min-h-0 flex-col overflow-hidden bg-muted/20">
      <WorkspaceHeader title={title} isChat={isChat}
        onSwitchWorkspace={() => navigate(isChat ? 'overview' : 'chat')} onLogout={() => void logout()} />
      {/* Keep the conversation and its composer mounted once visited so drafts survive hopping to settings. */}
      {chatMounted && (
        <main aria-labelledby="workspace-title" className={cn('workspace-frame min-h-0 flex-1 overflow-hidden', isChat ? 'flex' : 'hidden')}>
          <Suspense fallback={<PanelFallback />}>
            <AssistantGenerationChat models={data.videoModels} maxMediaBytes={data.maxMediaBytes || 100 * 1024 * 1024}
              onOpenTask={openTask} onOpenSettings={() => navigate('overview')} />
          </Suspense>
        </main>
      )}
      {!isChat && (
        <div className="workspace-frame flex min-h-0 flex-1">
          <aside className="hidden w-64 shrink-0 overflow-y-auto border-r border-sidebar-border bg-sidebar px-3 py-4 text-sidebar-foreground lg:block">
            {settingsNavigation}
          </aside>
          <main aria-labelledby="workspace-title" className="flex min-h-0 min-w-0 flex-1 flex-col">
            <div className="flex h-12 shrink-0 items-center lg:hidden">
              <Sheet open={mobileNavOpen} onOpenChange={setMobileNavOpen}>
                <SheetTrigger asChild>
                  <Button variant="ghost" size="sm" aria-label="打开设置导航"><Menu className="size-4" />设置导航</Button>
                </SheetTrigger>
                <SheetContent side="left" closeLabel="关闭导航" aria-describedby={undefined}
                  className="w-[min(86vw,20rem)] overflow-y-auto bg-sidebar p-5 text-sidebar-foreground">
                  <SheetTitle className="mb-4">设置导航</SheetTitle>
                  {settingsNavigation}
                </SheetContent>
              </Sheet>
            </div>
            <div key={active} className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
              <div className="min-w-0 pb-6 lg:py-6 lg:pl-6">
                <Suspense fallback={<PanelFallback />}>
                  {active === 'overview' && <Overview data={data} onNavigate={navigate} />}
                  {active === 'models' && <ModelEditor data={data} value={selectedModel} setValue={setSelectedModel} save={save} remove={remove} onDirtyChange={setModelEditorDirty} onNavigate={navigate} onRefresh={refresh} />}
                  {active === 'instances' && <ComfyUIInstances items={data.comfyuiInstances || []} onRefresh={refresh} />}
                  {active === 'providers' && <ProviderPanel data={data} value={selectedProvider} setValue={setSelectedProvider} save={save} remove={remove} />}
                  {active === 'guides' && <GuideEditor items={data.modelGuides || []} save={save} remove={remove} />}
                  {active === 'logs' && <RequestLogs taskId={logTask} onBack={() => { setLogTask(''); location.hash = 'logs' }} />}
                  {active === 'security' && <SecurityPanel onPasswordChanged={handlePasswordChanged} />}
                  {active === 'developer' && <DeveloperPanel setNotice={setNotice} />}
                </Suspense>
              </div>
            </div>
          </main>
        </div>
      )}
      {confirmDialog}
    </div>
  )
}

function Overview({ data, onNavigate }: { data: Bootstrap; onNavigate: (id: RouteState['page']) => void }) {
  const cards: Array<{ label: string; value: number; hint: string; page: RouteState['page'] }> = [
    { label: '生成模型', value: data.videoModels.filter((item) => item.enabled).length, hint: '已启用的生成模型', page: 'models' },
    { label: 'LLM 提供商', value: data.llmProviders.filter((item) => item.enabled !== false).length, hint: 'Context IR 可选提供商', page: 'providers' },
    { label: '模型指南', value: data.modelGuides.filter((item) => item.enabled !== false).length, hint: '提示词与编排技能', page: 'guides' },
    { label: '请求记录', value: data.counts.requests || 0, hint: '可查看完整链路', page: 'logs' },
  ]
  return <div className="space-y-6"><Card><CardHeader><CardTitle>设置概览</CardTitle><CardDescription>生成从对话入口开始，设置页用于管理模型、工作流、模型指南和请求记录。</CardDescription></CardHeader><CardContent><div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">{cards.map((card) => <button key={card.page} type="button" onClick={() => onNavigate(card.page)} className="rounded-xl border bg-muted/20 p-4 text-left transition-colors hover:border-primary/50 hover:bg-muted/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"><p className="text-sm font-medium">{card.label}</p><p className="mt-2 text-2xl font-semibold tracking-tight tabular-nums">{card.value}</p><p className="mt-1 text-xs text-muted-foreground">{card.hint}</p></button>)}</div></CardContent></Card><div className="grid gap-4 lg:grid-cols-2"><Card><CardHeader><CardTitle>常用设置</CardTitle><CardDescription>配置完成后返回对话入口开始生成。</CardDescription></CardHeader><CardContent className="flex flex-wrap gap-2"><Button onClick={() => onNavigate('models')}><FileJson className="size-4" />生成模型</Button><Button variant="outline" onClick={() => onNavigate('providers')}><Bot className="size-4" />LLM 提供商</Button><Button variant="outline" onClick={() => onNavigate('guides')}><Wrench className="size-4" />模型指南</Button><Button variant="outline" onClick={() => onNavigate('security')}><ShieldCheck className="size-4" />安全设置</Button></CardContent></Card><Card><CardHeader><CardTitle>运行状态</CardTitle><CardDescription>统一 API 和 ComfyUI 任务状态由后端记录。</CardDescription></CardHeader><CardContent className="space-y-2 text-sm"><p className="flex items-center gap-2"><span className="size-2 rounded-full bg-success" aria-hidden="true" />配置中心在线</p><p className="text-xs text-muted-foreground tabular-nums">版本 {data.version} · {data.counts.requests || 0} 条请求记录</p></CardContent></Card></div></div>
}

function SecurityPanel({ onPasswordChanged }: { onPasswordChanged: () => void }) {
  const [currentPassword, setCurrentPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [showCurrent, setShowCurrent] = useState(false)
  const [showNew, setShowNew] = useState(false)
  const [showConfirm, setShowConfirm] = useState(false)
  const [busy, setBusy] = useState(false)
  const [apiKey, setApiKey] = useState('')
  const [apiKeyCurrentPassword, setApiKeyCurrentPassword] = useState('')
  const [showApiKey, setShowApiKey] = useState(false)
  const [showApiKeyCurrent, setShowApiKeyCurrent] = useState(false)
  const [apiKeyLoading, setApiKeyLoading] = useState(true)
  const [apiKeyBusy, setApiKeyBusy] = useState(false)

  useEffect(() => {
    let active = true
    void api('/auth/api-key/settings').then((payload) => {
      if (active) setApiKey(typeof payload?.api_key === 'string' ? payload.api_key : '')
    }).catch((error) => {
      if (active) toast.error('读取 API Key 失败', { description: error instanceof Error ? error.message : '请稍后重试' })
    }).finally(() => {
      if (active) setApiKeyLoading(false)
    })
    return () => { active = false }
  }, [])

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!newPassword) {
      toast.error('修改密码失败', { description: '新密码不能为空' })
      return
    }
    if (newPassword !== confirmPassword) {
      toast.error('修改密码失败', { description: '两次输入的新密码不一致' })
      return
    }
    setBusy(true)
    try {
      await api('/auth/password', {
        method: 'POST',
        body: JSON.stringify({ current_password: currentPassword, new_password: newPassword, confirm_password: confirmPassword }),
      })
      toast.success('密码已修改', { description: '请使用新密码重新登录' })
      onPasswordChanged()
    } catch (error) {
      toast.error('修改密码失败', { description: error instanceof Error ? error.message : '请稍后重试' })
    } finally {
      setBusy(false)
    }
  }

  const saveApiKey = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!apiKey) {
      toast.error('保存 API Key 失败', { description: 'API Key 不能为空' })
      return
    }
    if (/\s/.test(apiKey)) {
      toast.error('保存 API Key 失败', { description: 'API Key 不能包含空白字符' })
      return
    }
    setApiKeyBusy(true)
    try {
      const response = await api('/auth/api-key/settings', {
        method: 'POST',
        body: JSON.stringify({ current_password: apiKeyCurrentPassword, api_key: apiKey }),
      })
      if (typeof response?.api_key === 'string') setApiKey(response.api_key)
      setApiKeyCurrentPassword('')
      toast.success('API Key 已保存', { description: '旧 Key 已立即失效' })
    } catch (error) {
      toast.error('保存 API Key 失败', { description: error instanceof Error ? error.message : '请稍后重试' })
    } finally {
      setApiKeyBusy(false)
    }
  }

  const passwordField = (id: string, label: string, value: string, onChange: (value: string) => void, visible: boolean, setVisible: (value: boolean) => void, autoComplete: string) => (
    <div className="space-y-2">
      <Label htmlFor={id}>{label}</Label>
      <div className="relative">
        <Input id={id} className="pr-10" type={visible ? 'text' : 'password'} value={value} autoComplete={autoComplete} disabled={busy} onChange={(event) => onChange(event.target.value)} />
        <button type="button" className="text-muted-foreground hover:text-foreground absolute inset-y-0 right-0 flex w-10 items-center justify-center rounded-r-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring" onClick={() => setVisible(!visible)} aria-label={visible ? '隐藏密码' : '显示密码'} title={visible ? '隐藏密码' : '显示密码'}>
          {visible ? <EyeOff className="size-4" /> : <Eye className="size-4" />}
        </button>
      </div>
    </div>
  )

  return <div className="grid max-w-3xl gap-4"><Card><CardHeader><div className="flex items-center gap-3"><div className="bg-primary/10 text-primary flex size-10 items-center justify-center rounded-xl"><ShieldCheck className="size-5" /></div><div><CardTitle>登录密码</CardTitle><CardDescription className="mt-1">修改管理台登录密码，密码会加密后保存在服务数据目录。</CardDescription></div></div></CardHeader><CardContent><form className="space-y-5" onSubmit={submit}><div className="space-y-4">{passwordField('current-password', '当前密码', currentPassword, setCurrentPassword, showCurrent, setShowCurrent, 'current-password')}<p className="text-muted-foreground -mt-2 text-xs">首次启用密码时可以留空当前密码。</p>{passwordField('new-password', '新密码', newPassword, setNewPassword, showNew, setShowNew, 'new-password')}{passwordField('confirm-password', '确认新密码', confirmPassword, setConfirmPassword, showConfirm, setShowConfirm, 'new-password')}</div><div className="bg-muted/40 rounded-xl p-4 text-sm"><p className="font-medium">修改后需要重新登录</p><p className="text-muted-foreground mt-1 text-xs">当前浏览器会话会立即失效，长期 API Key 不会改变。</p></div><div className="flex justify-end border-t pt-5"><Button type="submit" disabled={busy || !newPassword || !confirmPassword}>{busy ? <Loader2 className="size-4 animate-spin" /> : <ShieldCheck className="size-4" />}{busy ? '正在保存…' : '保存新密码'}</Button></div></form></CardContent></Card><Card><CardHeader><div className="flex items-center gap-3"><div className="bg-primary/10 text-primary flex size-10 items-center justify-center rounded-xl"><KeyRound className="size-5" /></div><div><CardTitle>长期 API Key</CardTitle><CardDescription className="mt-1">用于调用统一 API。保存后旧 Key 立即失效，新 Key 会随服务数据持久化。</CardDescription></div></div></CardHeader><CardContent><form className="space-y-5" onSubmit={saveApiKey}><SecretField label="API Key" value={apiKey} onChange={setApiKey} visible={showApiKey} setVisible={setShowApiKey} placeholder="输入长期 API Key" /><div className="flex flex-wrap gap-2"><Button type="button" variant="outline" disabled={apiKeyLoading || apiKeyBusy} onClick={() => setApiKey(generateApiKey())}><RefreshCw className="size-4" />生成随机 Key</Button></div><SecretField label="当前密码" value={apiKeyCurrentPassword} onChange={setApiKeyCurrentPassword} visible={showApiKeyCurrent} setVisible={setShowApiKeyCurrent} placeholder="输入管理台当前密码" /><p className="text-muted-foreground -mt-2 text-xs">已设置管理台密码时需要填写，首次未设置密码时可以留空。</p><div className="bg-muted/40 rounded-xl p-4 text-sm"><p className="font-medium">调用方式</p><code className="mt-2 block break-all text-xs">Authorization: Bearer &lt;API Key&gt;</code><code className="text-muted-foreground mt-1 block break-all text-xs">X-API-Key: &lt;API Key&gt;</code></div><div className="flex justify-end border-t pt-5"><Button type="submit" disabled={apiKeyLoading || apiKeyBusy || !apiKey}>{apiKeyBusy ? <Loader2 className="size-4 animate-spin" /> : <Save className="size-4" />}{apiKeyBusy ? '正在保存…' : '保存 API Key'}</Button></div></form></CardContent></Card></div>
}

function ProviderPanel({ data, value, setValue, save, remove }: { data: Bootstrap; value: any | null; setValue: (value: any | null) => void; save: SaveFunction; remove: RemoveFunction }) {
  const current = value
  const savedId = typeof current?._savedId === 'string' ? current._savedId : ''
  const [visible, setVisible] = useState(false)
  const [testing, setTesting] = useState(false)
  const update = (patch: any) => setValue(current ? { ...current, ...patch } : current)
  const providerConfig = current?.config_json && typeof current.config_json === 'object' && !Array.isArray(current.config_json) ? current.config_json : {}
  const updateProviderConfig = (patch: Record<string, unknown>) => update({ config_json: { ...providerConfig, ...patch } })
  const providerModels = normalizeProviderModels(Array.isArray(current?.models) ? current.models : current ? [{ model: current.model || '', name: current.model || '' }] : [])
  const updateModels = (next: ProviderModel[]) => {
    const models = normalizeProviderModels(next)
    const firstModel = models.find(item => item.model.trim())?.model.trim() || ''
    update({ models, model: firstModel, config_json: { ...providerConfig, models } })
  }
  const updateModel = (index: number, patch: Partial<ProviderModel>) => {
    updateModels(providerModels.map((item, itemIndex) => itemIndex === index ? { ...item, ...patch } : item))
  }
  const saveProvider = () => {
    if (!current) return
    const models = providerModelsForSave(providerModels)
    if (!models.length) {
      toast.error('请至少填写一个模型 ID')
      return
    }
    const request = buildProviderSaveRequest(current, models)
    void save('/admin/llm-providers', request.method, request.payload, request.targetId)
  }
  const testProvider = async () => {
    if (!current || testing) return
    const models = providerModelsForSave(providerModels)
    if (!models.length) {
      toast.error('请至少填写一个模型 ID')
      return
    }
    setTesting(true)
    const notification = toast.loading('正在测试连接…')
    try {
      const result = await api('/admin/llm-providers/test', {
        method: 'POST',
        body: JSON.stringify(buildProviderTestPayload(current, models)),
      })
      toast.success('连接成功', { id: notification, description: `${result.model} · ${result.latency_ms} ms` })
    } catch (error) {
      toast.error('连接失败', { id: notification, description: error instanceof Error ? error.message : '请检查接口地址、模型和 API Key' })
    } finally { setTesting(false) }
  }
  const pendingRename = Boolean(savedId && String(current?.id || '').trim() && String(current?.id || '').trim() !== savedId)
  return <div className="grid min-w-0 gap-4 sm:gap-6 xl:grid-cols-[300px_1fr]">
    <Card className="h-fit">
      <CardHeader>
        <div className="flex items-center justify-between">
          <div><CardTitle>LLM 提供商</CardTitle><CardDescription className="mt-1">OpenAI 兼容接口与模型目录</CardDescription></div>
          <Button type="button" size="icon" variant="outline" aria-label="新增 LLM 提供商" onClick={() => { setVisible(false); setValue({ id: '', _savedId: '', name: '', kind: 'openai_compatible', base_url: 'http://host.docker.internal:14000/v1', chat_path: '/chat/completions', model: '', models: [{ model: '', name: '' }], api_key: '', config_json: {}, enabled: true }) }}><Plus className="size-4" /></Button>
        </div>
      </CardHeader>
      <CardContent className="space-y-2">
        {data.llmProviders.map((item) => <button key={item.id} type="button" onClick={() => { setVisible(false); setValue({ ...item, _savedId: item.id }) }} className={cn('hover:bg-muted flex w-full items-start rounded-lg p-3 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring', (savedId || current?.id) === item.id && 'bg-muted')}>
          <div className="min-w-0"><p className="break-words text-sm font-medium">{item.name}</p><p className="text-muted-foreground mt-1 break-all text-xs">{(item.models || [{ model: item.model }]).map((model: any) => model.model).join('、')}</p></div>
        </button>)}
      </CardContent>
    </Card>
    <Card>
      <CardHeader><CardTitle>{savedId ? '编辑 LLM 提供商' : '新增 LLM 提供商'}</CardTitle><CardDescription>一个供应商可以维护多个 API 模型。输出额度和上下文长度按模型分别保存。API Key 仅保存于网关，不会返回给页面。</CardDescription></CardHeader>
      <CardContent>
        {!current ? <EmptyState title="选择一个提供商" text="左侧选择现有提供商，或点击加号创建配置。" /> : <div className="space-y-5">
          <div className="grid min-w-0 gap-4 md:grid-cols-2">
            <div className="min-w-0 space-y-1.5">
              <TextField label="提供商 ID" value={current.id || ''} onChange={(id) => update({ id })} />
              {pendingRename && <p className="text-muted-foreground text-xs leading-relaxed">保存后将把 ID 从 {savedId} 重命名为 {String(current.id || '').trim()}，并保留原 API Key 与模型关联。</p>}
            </div>
            <TextField label="名称" value={current.name || ''} onChange={(name) => update({ name })} />
            <TextField label="接口地址" value={current.base_url || ''} onChange={(base_url) => update({ base_url })} />
            <TextField label="Chat 路径" value={current.chat_path || ''} onChange={(chat_path) => update({ chat_path })} />
            <SecretField label="API Key（留空保留原值）" value={current.api_key || ''} onChange={(api_key) => update({ api_key })} visible={visible} setVisible={setVisible} placeholder={current.api_key_configured ? '已配置，输入新值可替换' : '请输入 API Key'} />
            <div className="min-w-0 space-y-2"><Label htmlFor="provider-proxy-url">网关代理（可选）</Label><Input id="provider-proxy-url" type="url" value={String(providerConfig.proxy_url || '')} placeholder="http://host.docker.internal:7890" onChange={(event) => updateProviderConfig({ proxy_url: event.target.value })} /><p className="text-muted-foreground text-xs leading-relaxed">Docker 无法直连远程局域网 LLM 时，填写网关容器可访问的 HTTP / HTTPS 代理地址。</p></div>
          </div>
          <div className="space-y-3 rounded-xl border p-4">
            <div className="flex items-center justify-between gap-3"><div><p className="font-medium">模型目录</p><p className="text-muted-foreground mt-1 text-xs">第一个模型为默认模型。未填写输出额度的模型使用 4096 tokens。</p></div><Button type="button" size="sm" variant="outline" onClick={() => updateModels([...providerModels, { model: '', name: '' }])}><Plus className="size-4" />添加模型</Button></div>
            <div className="grid min-w-0 gap-2 text-xs text-muted-foreground sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_minmax(8rem,0.65fr)_minmax(8rem,0.65fr)_auto]"><span>模型 ID</span><span>显示名称</span><span>输出额度</span><span>上下文长度</span><span /></div>
            {providerModels.map((item, index) => <div key={index} className="grid min-w-0 gap-2 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_minmax(8rem,0.65fr)_minmax(8rem,0.65fr)_auto]">
              <Input aria-label={'模型 ID ' + (index + 1)} placeholder="例如 deepseek-chat" value={item.model} onChange={event => updateModel(index, { model: event.target.value })} />
              <Input aria-label={'模型显示名称 ' + (index + 1)} placeholder="显示名称" value={item.name} onChange={event => updateModel(index, { name: event.target.value })} />
              <Input type="number" min={1} step={1} inputMode="numeric" aria-label={'模型输出额度 ' + (index + 1)} placeholder="4096" value={item.max_tokens ?? ''} onChange={event => updateModel(index, { max_tokens: positiveInteger(event.target.value) })} />
              <Input type="number" min={1} step={1} inputMode="numeric" aria-label={'模型上下文长度 ' + (index + 1)} placeholder="32768" value={item.context_length ?? ''} onChange={event => updateModel(index, { context_length: positiveInteger(event.target.value) })} />
              <Button type="button" aria-label={'删除模型 ' + (index + 1)} variant="ghost" size="icon" disabled={providerModels.length <= 1} onClick={() => updateModels(providerModels.filter((_, itemIndex) => itemIndex !== index))}><Trash2 className="size-4" /></Button>
            </div>)}
            <p className="text-muted-foreground text-xs leading-5">输出额度用于请求的 max_tokens。上下文长度会记录到调用统计，具体上下文窗口由上游模型服务决定。</p>
          </div>
          <div className="flex items-center justify-between rounded-xl bg-muted/40 p-4"><div><Label htmlFor="provider-tls-verify" className="text-sm font-medium">验证 HTTPS 证书</Label><p className="text-muted-foreground mt-1 text-xs">仅影响 HTTPS LLM 地址；HTTP 地址不受影响。</p></div><Switch id="provider-tls-verify" checked={providerConfig.tls_verify !== false} onCheckedChange={(tls_verify) => updateProviderConfig({ tls_verify })} /></div>
          <div className="flex items-center justify-between rounded-xl bg-muted/40 p-4"><div><Label htmlFor="provider-enabled" className="text-sm font-medium">启用</Label><p className="text-muted-foreground mt-1 text-xs">禁用后 Context IR 不会调用它。</p></div><Switch id="provider-enabled" checked={current.enabled !== false} onCheckedChange={(enabled) => update({ enabled })} /></div>
          <div className="flex justify-end gap-2 border-t pt-5"><Button type="button" variant="destructive" disabled={testing || !savedId} onClick={() => savedId && void remove('/admin/llm-providers', savedId)}><Trash2 className="size-4" />删除</Button><Button type="button" variant="outline" disabled={testing} onClick={() => void testProvider()}><Activity className={cn('size-4', testing && 'animate-pulse')} />{testing ? '测试中…' : '测试连接'}</Button><Button type="button" disabled={testing} onClick={saveProvider}><Save className="size-4" />保存提供商</Button></div>
        </div>}
      </CardContent>
    </Card>
  </div>
}

function DeveloperPanel({ setNotice }: { setNotice: (notice: Notice | null) => void }) {
  const [busy, setBusy] = useState(false)
  const [copiedTarget, setCopiedTarget] = useState<'url' | 'json' | null>(null)
  const origin = typeof window !== 'undefined' ? window.location.origin : 'http://127.0.0.1:18888'
  const mcpUrl = origin + '/mcp'
  const mcpSseUrl = origin + '/mcp/sse'
  const mcpConfigJson = JSON.stringify(
    {
      mcpServers: {
        comfyui2api: {
          type: 'http',
          url: mcpUrl,
          headers: {
            Authorization: 'Bearer <YOUR_API_KEY>',
          },
        },
      },
    },
    null,
    2,
  )
  const copyText = async (target: 'url' | 'json', value: string, label: string) => {
    try {
      await navigator.clipboard.writeText(value)
      setCopiedTarget(target)
      setNotice({ kind: 'ok', text: label + ' 已复制到剪贴板' })
      window.setTimeout(() => setCopiedTarget((current) => (current === target ? null : current)), 2000)
    } catch {
      setNotice({ kind: 'error', text: '复制失败，请手动选择文本复制' })
    }
  }
  const runDownload = async (path: string, filename: string) => { setBusy(true); try { await downloadFile(path, filename); setNotice({ kind: 'ok', text: filename + ' 已开始下载' }) } catch (error) { setNotice({ kind: 'error', text: error instanceof Error ? error.message : '下载失败' }) } finally { setBusy(false) } }
  return <div className="grid min-w-0 gap-4 sm:gap-6 xl:grid-cols-2"><Card><CardHeader><CardTitle>API 文档</CardTitle><CardDescription>查看统一媒体生成接口的 Swagger UI，或下载当前服务生成的 OpenAPI 规范。</CardDescription></CardHeader><CardContent className="space-y-4"><div className="flex flex-wrap gap-2"><Button asChild><a href="/docs" target="_blank" rel="noreferrer"><ExternalLink className="size-4" />打开 Swagger UI</a></Button><Button variant="outline" onClick={() => void runDownload('/openapi.json', 'openapi.json')} disabled={busy}><Download className="size-4" />下载 openapi.json</Button></div><div className="bg-muted/40 rounded-lg p-4 font-mono text-xs"><p>Swagger UI：/docs</p><p className="mt-1">OpenAPI：/openapi.json</p><p className="mt-1">ReDoc：/redoc</p></div></CardContent></Card><Card><CardHeader><CardTitle>Toonflow 适配器</CardTitle><CardDescription>导出配套的 TypeScript 供应商文件，导入 Toonflow 后配置服务地址；只有网关开启鉴权时才需要填写 Gateway Token。</CardDescription></CardHeader><CardContent className="space-y-4"><Button onClick={() => void runDownload('/admin/export/toonflow.ts', 'mediaGateway.ts')} disabled={busy}><Download className="size-4" />导出 Toonflow TS</Button><div className="bg-muted/40 rounded-lg p-4 text-xs"><p className="font-medium">供应商 ID：mediaGateway</p><p className="text-muted-foreground mt-1">包含 4 个图片模型与 3 个 H3 视频配置，使用统一任务接口查询、取消和下载结果。</p></div></CardContent></Card><Card className="xl:col-span-2"><CardHeader><CardTitle>MCP 服务（Model Context Protocol）</CardTitle><CardDescription>网关内置远程 Streamable HTTP MCP 服务端（同时兼容旧版 HTTP+SSE），复用「安全设置」中的长期 API Key 鉴权，供 Claude Code、Codex、Cursor、Antigravity 等 AI Agent 直接调用图像与视频生成能力。</CardDescription></CardHeader><CardContent className="space-y-4"><div className="flex flex-wrap gap-2"><Button type="button" onClick={() => void copyText('json', mcpConfigJson, 'MCP 配置 JSON')}>{copiedTarget === 'json' ? <Check className="size-4" /> : <Copy className="size-4" />}复制 MCP 配置 JSON</Button><Button type="button" variant="outline" onClick={() => void copyText('url', mcpUrl, 'MCP 端点地址')}>{copiedTarget === 'url' ? <Check className="size-4" /> : <Copy className="size-4" />}复制 /mcp 地址</Button></div><div className="grid min-w-0 gap-4 lg:grid-cols-2"><div className="space-y-3"><div className="bg-muted/40 rounded-lg p-4 font-mono text-xs"><p className="break-all">Streamable HTTP：{mcpUrl}</p><p className="text-muted-foreground mt-1 break-all">Legacy SSE：{mcpSseUrl}</p><p className="text-muted-foreground mt-1 break-all">Header：Authorization: Bearer &lt;API Key&gt;（或 X-API-Key）</p></div><div className="bg-muted/40 rounded-lg p-4 text-xs"><p className="font-medium">内置工具（11 项）</p><p className="text-muted-foreground mt-1 leading-relaxed">check_health、list_models、get_model、generate_image、generate_video、get_task、wait_for_task、get_task_details、list_tasks、cancel_task、retry_task；支持同步等待、进度通知与产物缩略图内联预览。</p></div></div><pre className="bg-muted/40 overflow-x-auto rounded-lg p-4 font-mono text-xs leading-relaxed">{mcpConfigJson}</pre></div></CardContent></Card></div>
}

export default App
