import { ComfyUIInstances, type ComfyUIInstance } from '@/components/ComfyUIInstances'
import { ThemeToggle } from '@/components/ThemeToggle'
import { useEffect, useState } from 'react'
import { AssistantGenerationChat } from '@/components/AssistantGenerationChat'
import { ModelEditor } from '@/components/ModelEditor'
import { GuideEditor } from '@/components/GuideEditor'
import { RequestLogs } from '@/components/RequestLogs'
import type { Capabilities } from '@/lib/api'
import {
  Activity,
  Bot,
  Boxes,
  Braces,
  Check,
  ChevronRight,
  CircleAlert,
  Code2,
  Download,
  Eye,
  EyeOff,
  ExternalLink,
  FileJson,
  FileVideo,
  ImagePlus,
  Loader2,
  Music2,
  Menu,
  MessageCircle,
  Play,
  Square,
  Upload,
  X,
  Gauge,
  LayoutDashboard,
  Plus,
  RefreshCw,
  Save,
  ScrollText,
  Server,
  Trash2,
  Wrench,
} from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Switch } from '@/components/ui/switch'
import { Textarea } from '@/components/ui/textarea'
import { cn } from '@/lib/utils'

type InputBinding = { key: string; label: string; node_id: string; field: string }
type WorkflowNode = { class_type?: string; inputs?: Record<string, unknown> }
type WorkflowGraph = Record<string, WorkflowNode>
type Workflow = {
  id: string
  name: string
  path?: string
  api_json?: string
  input_bindings?: InputBinding[]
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
type SaveFunction = (path: string, method: string, payload: any, id?: string) => Promise<void>
type RemoveFunction = (path: string, id: string) => Promise<void>

function emptyWorkflow(): Workflow {
  return {
    id: 'workflow-' + Math.random().toString(36).slice(2, 8),
    name: '新工作流',
    api_json: '',
    input_bindings: [],
    comfyui_instance_id: null,
    output_node_id: '',
    enabled: true,
  }
}

function emptyModel(): VideoModel {
  return { id: '', name: '', description: '', context_ir_enabled: false, ir_provider_id: null, system_prompt_id: null, enabled: true, workflows: [emptyWorkflow()] }
}

async function api(path: string, init?: RequestInit): Promise<any> {
  const response = await fetch(path, { headers: { Accept: 'application/json', 'Content-Type': 'application/json', ...(init?.headers || {}) }, ...init })
  const text = await response.text()
  let payload: any = {}
  if (text) {
    try { payload = JSON.parse(text) } catch { payload = { raw: text } }
  }
  if (!response.ok) throw new Error(typeof payload?.detail === 'object' ? payload.detail.message : payload?.detail || payload?.message || '请求失败')
  return payload
}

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

function parseGraph(text: string): WorkflowGraph | null {
  if (!text.trim()) return null
  try {
    const value = JSON.parse(text)
    if (!value || typeof value !== 'object' || Array.isArray(value)) return null
    const graph = value as WorkflowGraph
    if (!Object.keys(graph).length) return null
    if (Object.values(graph).some((node) => !node || typeof node !== 'object' || !node.class_type || !node.inputs || typeof node.inputs !== 'object')) return null
    return graph
  } catch { return null }
}

function inferredBindings(graph: WorkflowGraph): InputBinding[] {
  const candidates: InputBinding[] = [
    { key: 'prompt', label: '提示词', node_id: '8', field: 'value' },
    { key: 'seed', label: '随机种子', node_id: '60', field: 'noise_seed' },
    { key: 'media_state', label: '媒体引用状态', node_id: '2', field: 'media_state' },
    { key: 'mode', label: '生成模式', node_id: '3', field: 'mode' },
    { key: 'resolution', label: '分辨率', node_id: '3', field: 'resolution' },
    { key: 'ratio', label: '画面比例', node_id: '3', field: 'aspect_ratio' },
    { key: 'width', label: '画面宽度', node_id: '3', field: 'width' },
    { key: 'height', label: '画面高度', node_id: '3', field: 'height' },
    { key: 'seconds', label: '时长（秒）', node_id: '3', field: 'seconds' },
    { key: 'keyframe_role', label: '首尾帧角色', node_id: '3', field: 'keyframe_role' },
    { key: 'ref_image_size', label: '参考图尺寸', node_id: '3', field: 'ref_image_size' },
    { key: 'filename_prefix', label: '输出文件前缀', node_id: '7', field: 'filename_prefix' },
  ]
  return candidates.filter((binding) => Boolean(graph[binding.node_id]?.inputs && Object.prototype.hasOwnProperty.call(graph[binding.node_id].inputs, binding.field)))
}

function guessOutputNode(graph: WorkflowGraph): string {
  const preferred = Object.entries(graph).find(([, node]) => {
    const classType = String(node.class_type || '').toLowerCase()
    return classType.includes('savevideo') || (classType.includes('video') && classType.includes('output')) || classType.includes('output')
  })
  return preferred?.[0] || Object.keys(graph)[0] || ''
}

function MetricCard({ icon: Icon, label, value, hint }: { icon: typeof Activity; label: string; value: string | number; hint: string }) {
  return <Card className="overflow-hidden"><CardContent className="flex items-start justify-between p-5"><div><p className="text-muted-foreground text-sm">{label}</p><p className="mt-2 text-3xl font-semibold tracking-tight">{value}</p><p className="text-muted-foreground mt-1 text-xs">{hint}</p></div><div className="bg-primary/10 text-primary rounded-xl p-3"><Icon className="size-5" /></div></CardContent></Card>
}

function EmptyState({ title, text }: { title: string; text: string }) {
  return <div className="border-border/70 bg-muted/20 flex min-h-40 flex-col items-center justify-center rounded-xl border border-dashed p-8 text-center"><Boxes className="text-muted-foreground mb-3 size-7" /><p className="font-medium">{title}</p><p className="text-muted-foreground mt-1 max-w-md text-sm">{text}</p></div>
}

function TextField({ label, value, onChange, placeholder, type = 'text' }: { label: string; value: string; onChange: (value: string) => void; placeholder?: string; type?: string }) {
  return <div className="min-w-0 space-y-2"><Label>{label}</Label><Input type={type} value={value} placeholder={placeholder} onChange={(event) => onChange(event.target.value)} /></div>
}

function SecretField({ label, value, onChange, visible, setVisible, placeholder }: { label: string; value: string; onChange: (value: string) => void; visible: boolean; setVisible: (visible: boolean) => void; placeholder?: string }) {
  return <div className="min-w-0 space-y-2"><Label>{label}</Label><div className="relative min-w-0"><Input className="pr-10" type={visible ? 'text' : 'password'} value={value} placeholder={placeholder} onChange={(event) => onChange(event.target.value)} /><button type="button" className="text-muted-foreground hover:text-foreground absolute inset-y-0 right-0 flex w-10 items-center justify-center" onClick={() => setVisible(!visible)} aria-label={visible ? '隐藏密钥' : '显示密钥'} title={visible ? '隐藏密钥' : '显示密钥'}>{visible ? <EyeOff className="size-4" /> : <Eye className="size-4" />}</button></div></div>
}

const managementPageIds = ['overview', 'models', 'instances', 'providers', 'guides', 'logs', 'developer'] as const

type RouteState = { page: 'chat' | typeof managementPageIds[number]; taskId: string }

function readRoute(): RouteState {
  const hash = location.hash.replace(/^#/, '')
  if (hash.startsWith('logs/')) return { page: 'logs', taskId: decodeURIComponent(hash.slice(5)) }
  if (managementPageIds.includes(hash as typeof managementPageIds[number])) return { page: hash as typeof managementPageIds[number], taskId: '' }
  return { page: 'chat', taskId: '' }
}

function App() {
  const initialRoute = readRoute()
  const [data, setData] = useState<Bootstrap | null>(null)
  const [active, setActive] = useState<RouteState['page']>(initialRoute.page)
  const [logTask, setLogTask] = useState(initialRoute.taskId)
  const [mobileNavOpen, setMobileNavOpen] = useState(false)
  const openTask = (id: string) => { setLogTask(id); setActive('logs'); setMobileNavOpen(false); location.hash = 'logs/' + encodeURIComponent(id) }
  useEffect(() => { const sync = () => { const route = readRoute(); setActive(route.page); setLogTask(route.taskId); setMobileNavOpen(false) }; window.addEventListener('hashchange', sync); return () => window.removeEventListener('hashchange', sync) }, [])
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState<Notice | null>(null)
  const [selectedModel, setSelectedModel] = useState<VideoModel | null>(null)
  const [selectedProvider, setSelectedProvider] = useState<any | null>(null)

  const refresh = async () => {
    setBusy(true)
    try {
      const next = await api('/admin/bootstrap') as Bootstrap
      setData(next)
      setSelectedModel((current) => current ? next.videoModels.find((item) => item.id === current.id) || null : current)
      setSelectedProvider((current: any) => current ? next.llmProviders.find((item) => item.id === current.id) || null : current)
      setNotice(null)
    } catch (error) { setNotice({ kind: 'error', text: error instanceof Error ? error.message : '读取配置失败' }) } finally { setBusy(false) }
  }
  useEffect(() => { void refresh() }, [])

  const save: SaveFunction = async (path, method, payload, id) => {
    setBusy(true)
    try { await api(path + (id ? '/' + encodeURIComponent(id) : ''), { method, body: JSON.stringify(payload) }); await refresh(); setNotice({ kind: 'ok', text: '已保存' }) } catch (error) { setNotice({ kind: 'error', text: error instanceof Error ? error.message : '保存失败' }) } finally { setBusy(false) }
  }
  const remove: RemoveFunction = async (path, id) => { if (!window.confirm('确定删除这项配置吗？')) return; await save(path, 'DELETE', {}, id) }
  const navigate = (id: RouteState['page']) => {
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
    { id: 'developer', label: '开发者', icon: Code2 },
  ]
  if (!data) return <div className="bg-background flex min-h-screen items-center justify-center"><RefreshCw className="text-primary size-6 animate-spin" /></div>
  const activeLabel = nav.find((item) => item.id === active)?.label || '设置概览'
  return (<>
    <div className={active === 'chat' ? 'flex h-svh min-h-0 flex-col overflow-hidden bg-muted/20' : 'hidden'} aria-hidden={active !== 'chat'}>
      <header className="z-40 shrink-0 border-b bg-background/90 backdrop-blur">
        <div className="mx-auto flex min-h-16 max-w-[1440px] items-center justify-between gap-3 px-4 sm:px-6 lg:px-10">
          <div className="flex min-w-0 items-center gap-3"><div className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-primary text-primary-foreground"><Server className="size-5" /></div><div className="min-w-0"><p className="truncate text-sm font-semibold">ComfyUI2API</p><p className="truncate text-xs text-muted-foreground">对话式媒体创作</p></div></div>
          <div className="flex shrink-0 items-center gap-2"><ThemeToggle /><Button variant="outline" size="sm" aria-label="刷新" onClick={() => void refresh()} disabled={busy}><RefreshCw className={cn('size-4', busy && 'animate-spin')} /><span className="hidden sm:inline">刷新</span></Button><Button variant="default" size="sm" onClick={() => navigate('overview')}><Wrench className="size-4" />设置</Button></div>
        </div>
      </header>
      <main className="mx-auto flex h-full min-h-0 w-full max-w-[1440px] flex-1 overflow-hidden px-3 py-0 sm:px-6 lg:px-10"><AssistantGenerationChat models={data.videoModels} maxMediaBytes={data.maxMediaBytes || 100 * 1024 * 1024} onOpenTask={openTask} onOpenSettings={() => navigate('overview')} /></main>
    </div>
    {active !== 'chat' && <div className="bg-muted/20 min-h-svh overflow-x-hidden">
      <div className="mx-auto flex min-h-svh max-w-[1600px]">
        <aside className="bg-sidebar text-sidebar-foreground hidden h-svh w-64 shrink-0 overflow-y-auto border-r p-5 lg:sticky lg:top-0 lg:block">
          <div className="flex items-center gap-3 px-2">
            <div className="bg-sidebar-primary text-sidebar-primary-foreground rounded-xl p-2"><Server className="size-5" /></div>
            <div className="min-w-0"><p className="truncate font-semibold">ComfyUI2API</p><p className="text-sidebar-foreground/60 truncate text-xs">创意生成 API 网关 for ComfyUI</p></div>
          </div>
          <div className="mt-8 space-y-1">
            <button type="button" onClick={() => navigate('chat')} className="text-sidebar-foreground/80 hover:bg-sidebar-accent hover:text-sidebar-accent-foreground flex w-full items-center gap-3 rounded-lg border border-sidebar-border/70 px-3 py-2.5 text-sm transition"><MessageCircle className="size-4" />返回对话</button>
            {nav.map(({ id, label, icon: Icon }) => <button key={id} onClick={() => navigate(id)} className={cn('text-sidebar-foreground/70 hover:bg-sidebar-accent hover:text-sidebar-accent-foreground flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-sm transition', active === id && 'bg-sidebar-accent text-sidebar-accent-foreground font-medium')}><Icon className="size-4" />{label}</button>)}
          </div>
          <div className="border-sidebar-border bg-sidebar-accent/40 mt-8 rounded-xl border p-4">
            <div className="flex items-center gap-2 text-sm font-medium"><Gauge className="size-4" />运行状态</div>
            <div className="mt-3 flex items-center gap-2 text-xs"><span className="size-2 rounded-full bg-emerald-500" />配置中心在线</div>
            <p className="text-sidebar-foreground/60 mt-2 text-xs">版本 {data.version}</p>
          </div>
        </aside>
        {mobileNavOpen && <div className="fixed inset-0 z-50 lg:hidden">
          <button type="button" aria-label="关闭导航" className="absolute inset-0 bg-slate-950/45 backdrop-blur-[2px]" onClick={() => setMobileNavOpen(false)} />
          <aside className="relative flex h-full w-[min(86vw,320px)] flex-col overflow-y-auto bg-sidebar p-5 text-sidebar-foreground shadow-2xl">
            <div className="flex items-center justify-between gap-3 px-1">
              <div className="flex min-w-0 items-center gap-3"><div className="bg-sidebar-primary text-sidebar-primary-foreground rounded-xl p-2"><Server className="size-5" /></div><div className="min-w-0"><p className="truncate font-semibold">ComfyUI2API</p><p className="text-sidebar-foreground/60 truncate text-xs">创意生成 API 网关 for ComfyUI</p></div></div>
              <button type="button" aria-label="关闭导航" className="text-sidebar-foreground/70 hover:bg-sidebar-accent rounded-lg p-2" onClick={() => setMobileNavOpen(false)}><X className="size-5" /></button>
            </div>
            <div className="mt-8 space-y-1">
              {nav.map(({ id, label, icon: Icon }) => <button key={id} onClick={() => navigate(id)} className={cn('text-sidebar-foreground/70 hover:bg-sidebar-accent hover:text-sidebar-accent-foreground flex w-full items-center gap-3 rounded-lg px-3 py-3 text-sm transition', active === id && 'bg-sidebar-accent text-sidebar-accent-foreground font-medium')}><Icon className="size-4" />{label}</button>)}
            </div>
            <div className="border-sidebar-border bg-sidebar-accent/40 mt-8 rounded-xl border p-4"><div className="flex items-center gap-2 text-sm font-medium"><Gauge className="size-4" />运行状态</div><div className="mt-3 flex items-center gap-2 text-xs"><span className="size-2 rounded-full bg-emerald-500" />配置中心在线</div><p className="text-sidebar-foreground/60 mt-2 text-xs">版本 {data.version}</p></div>
          </aside>
        </div>}
        <main className="min-w-0 flex-1">
          <div className="sticky top-0 z-40 border-b bg-background/90 backdrop-blur lg:hidden">
            <div className="flex min-h-14 items-center justify-between gap-3 px-3 sm:px-5">
              <div className="flex min-w-0 items-center gap-2"><Button variant="ghost" size="icon" aria-label="打开导航" aria-expanded={mobileNavOpen} onClick={() => setMobileNavOpen(true)}><Menu className="size-5" /></Button><div className="min-w-0"><p className="truncate text-sm font-semibold">ComfyUI2API</p><p className="text-muted-foreground truncate text-[11px]">{activeLabel}</p></div></div>
              <div className="flex shrink-0 items-center gap-2"><ThemeToggle /><Button variant="outline" size="sm" aria-label="返回对话" onClick={() => navigate('chat')}><MessageCircle className="size-4" /><span className="hidden sm:inline">返回对话</span></Button><Button variant="outline" size="sm" aria-label="刷新" onClick={() => void refresh()} disabled={busy}><RefreshCw className={cn('size-4', busy && 'animate-spin')} /><span className="hidden sm:inline">刷新</span></Button></div>
            </div>
          </div>
          <div className="min-w-0 overflow-x-hidden p-3 sm:p-6 lg:p-10">
            <header className="mb-5 hidden items-start justify-between gap-4 lg:mb-7 lg:flex"><div className="min-w-0"><p className="text-muted-foreground truncate text-sm">设置 / {activeLabel}</p><h1 className="mt-1 truncate text-2xl font-semibold tracking-tight">{activeLabel}</h1></div><div className="flex items-center gap-2"><ThemeToggle /><Button variant="outline" size="sm" aria-label="返回对话" onClick={() => navigate('chat')}><MessageCircle className="size-4" />返回对话</Button><Button variant="outline" size="sm" aria-label="刷新" onClick={() => void refresh()} disabled={busy}><RefreshCw className={cn('size-4', busy && 'animate-spin')} />刷新</Button></div></header>
            <div className="mb-5 flex min-w-0 items-end justify-between gap-3 lg:hidden"><div className="min-w-0"><p className="text-muted-foreground truncate text-xs">控制台 / {activeLabel}</p><h1 className="mt-1 truncate text-xl font-semibold tracking-tight">{activeLabel}</h1></div><Badge variant="outline" className="shrink-0 text-[10px]">在线</Badge></div>
            {notice && <div className={cn('mb-5 flex min-w-0 items-start gap-2 rounded-lg border px-3 py-3 text-sm sm:px-4', notice.kind === 'ok' ? 'border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-200' : 'border-destructive/30 bg-destructive/10 text-destructive')}><CircleAlert className="mt-0.5 size-4 shrink-0" /><span className="break-words">{notice.text}</span></div>}
            <div className={active === 'overview' ? 'min-w-0' : 'hidden'}><Overview data={data} onNavigate={navigate} /></div>
            {active === 'models' && <ModelEditor data={data} value={selectedModel} setValue={setSelectedModel} save={save} remove={remove} />}
            {active === 'instances' && <ComfyUIInstances items={data.comfyuiInstances || []} onRefresh={refresh} />}
            {active === 'providers' && <ProviderPanel data={data} value={selectedProvider} setValue={setSelectedProvider} save={save} remove={remove} />}
            {active === 'guides' && <GuideEditor items={data.modelGuides || []} save={save} remove={remove} />}
            {active === 'logs' && <RequestLogs taskId={logTask} onBack={() => { setLogTask(''); location.hash = 'logs' }} />}
            {active === 'developer' && <DeveloperPanel setNotice={setNotice} />}
          </div>
        </main>
      </div>
    </div>}
  </>)
}

function Overview({ data, onNavigate }: { data: Bootstrap; onNavigate: (id: RouteState['page']) => void }) {
  const cards: Array<{ label: string; value: number; hint: string; page: RouteState['page'] }> = [
    { label: '生成模型', value: data.videoModels.filter((item) => item.enabled).length, hint: '已启用的生成模型', page: 'models' },
    { label: 'LLM 提供商', value: data.llmProviders.filter((item) => item.enabled !== false).length, hint: 'Context IR 可选提供商', page: 'providers' },
    { label: '模型指南', value: data.modelGuides.filter((item) => item.enabled !== false).length, hint: '提示词与编排技能', page: 'guides' },
    { label: '请求记录', value: data.counts.requests || 0, hint: '可查看完整链路', page: 'logs' },
  ]
  return <div className="space-y-6"><Card><CardHeader><CardTitle>设置概览</CardTitle><CardDescription>生成从对话入口开始，设置页用于管理模型、工作流、模型指南和请求记录。</CardDescription></CardHeader><CardContent><div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">{cards.map((card) => <button key={card.page} type="button" onClick={() => onNavigate(card.page)} className="rounded-xl border bg-muted/20 p-4 text-left transition hover:border-primary/50 hover:bg-muted/40"><p className="text-sm font-medium">{card.label}</p><p className="mt-2 text-2xl font-semibold">{card.value}</p><p className="mt-1 text-xs text-muted-foreground">{card.hint}</p></button>)}</div></CardContent></Card><div className="grid gap-4 lg:grid-cols-2"><Card><CardHeader><CardTitle>常用设置</CardTitle><CardDescription>配置完成后返回对话入口开始生成。</CardDescription></CardHeader><CardContent className="flex flex-wrap gap-2"><Button onClick={() => onNavigate('models')}><FileJson className="size-4" />生成模型</Button><Button variant="outline" onClick={() => onNavigate('providers')}><Bot className="size-4" />LLM 提供商</Button><Button variant="outline" onClick={() => onNavigate('guides')}><Wrench className="size-4" />模型指南</Button></CardContent></Card><Card><CardHeader><CardTitle>运行状态</CardTitle><CardDescription>统一 API 和 ComfyUI 任务状态由后端记录。</CardDescription></CardHeader><CardContent className="space-y-2 text-sm"><p className="flex items-center gap-2"><span className="size-2 rounded-full bg-emerald-500" />配置中心在线</p><p className="text-xs text-muted-foreground">版本 {data.version} · {data.counts.requests || 0} 条请求记录</p></CardContent></Card></div></div>
}

function ProviderPanel({ data, value, setValue, save, remove }: { data: Bootstrap; value: any | null; setValue: (value: any | null) => void; save: SaveFunction; remove: RemoveFunction }) {
  const current = value
  const [visible, setVisible] = useState(false)
  const update = (patch: any) => setValue(current ? { ...current, ...patch } : current)
  const saveProvider = () => { if (!current) return; const payload = { ...current }; if (!payload.api_key && payload.api_key_configured) delete payload.api_key; void save('/admin/llm-providers', current.id ? 'PATCH' : 'POST', payload, current.id || undefined) }
  return <div className="grid min-w-0 gap-4 sm:gap-6 xl:grid-cols-[300px_1fr]"><Card className="h-fit"><CardHeader><div className="flex items-center justify-between"><div><CardTitle>LLM 提供商</CardTitle><CardDescription className="mt-1">OpenAI 兼容接口</CardDescription></div><Button size="icon" variant="outline" onClick={() => { setVisible(false); setValue({ id: '', name: '', kind: 'openai_compatible', base_url: 'http://host.docker.internal:14000/v1', chat_path: '/chat/completions', model: '', api_key: '', enabled: true }) }}><Plus className="size-4" /></Button></div></CardHeader><CardContent className="space-y-2">{data.llmProviders.map((item) => <button key={item.id} onClick={() => { setVisible(false); setValue(item) }} className={cn('hover:bg-muted flex w-full items-start rounded-lg p-3 text-left', current?.id === item.id && 'bg-muted')}><div><p className="text-sm font-medium">{item.name}</p><p className="text-muted-foreground mt-1 text-xs">{item.model}</p></div><Badge className="ml-auto" variant={item.api_key_configured || item.kind === 'local' ? 'default' : 'secondary'}>{item.kind === 'local' ? '本地' : item.api_key_configured ? '已配置' : '待配置'}</Badge></button>)}</CardContent></Card><Card><CardHeader><CardTitle>{current?.id ? '编辑 LLM 提供商' : '新增 LLM 提供商'}</CardTitle><CardDescription>API Key 仅保存于网关，不会返回给页面。留空保存会保留已有密钥。</CardDescription></CardHeader><CardContent>{!current ? <EmptyState title="选择一个提供商" text="左侧选择现有提供商，或点击加号创建配置。" /> : <div className="space-y-5"><div className="grid min-w-0 gap-4 md:grid-cols-2"><TextField label="提供商 ID" value={current.id || ''} onChange={(id) => update({ id })} /><TextField label="名称" value={current.name || ''} onChange={(name) => update({ name })} /><TextField label="接口地址" value={current.base_url || ''} onChange={(base_url) => update({ base_url })} /><TextField label="模型名称" value={current.model || ''} onChange={(model) => update({ model })} /><TextField label="Chat 路径" value={current.chat_path || ''} onChange={(chat_path) => update({ chat_path })} /><SecretField label="API Key（留空保留原值）" value={current.api_key || ''} onChange={(api_key) => update({ api_key })} visible={visible} setVisible={setVisible} placeholder={current.api_key_configured ? '已配置，输入新值可替换' : '请输入 API Key'} /></div><div className="flex items-center justify-between rounded-xl bg-muted/40 p-4"><div><p className="text-sm font-medium">启用</p><p className="text-muted-foreground mt-1 text-xs">禁用后 Context IR 不会调用它。</p></div><Switch checked={current.enabled !== false} onCheckedChange={(enabled) => update({ enabled })} /></div><div className="flex justify-end gap-2 border-t pt-5"><Button variant="destructive" onClick={() => current.id && void remove('/admin/llm-providers', current.id)}><Trash2 className="size-4" />删除</Button><Button onClick={saveProvider}><Save className="size-4" />保存提供商</Button></div></div>}</CardContent></Card></div>
}

function DeveloperPanel({ setNotice }: { setNotice: (notice: Notice | null) => void }) {
  const [busy, setBusy] = useState(false)
  const runDownload = async (path: string, filename: string) => { setBusy(true); try { await downloadFile(path, filename); setNotice({ kind: 'ok', text: filename + ' 已开始下载' }) } catch (error) { setNotice({ kind: 'error', text: error instanceof Error ? error.message : '下载失败' }) } finally { setBusy(false) } }
  return <div className="grid min-w-0 gap-4 sm:gap-6 xl:grid-cols-2"><Card><CardHeader><CardTitle>API 文档</CardTitle><CardDescription>查看统一媒体生成接口的 Swagger UI，或下载当前服务生成的 OpenAPI 规范。</CardDescription></CardHeader><CardContent className="space-y-4"><div className="flex flex-wrap gap-2"><Button asChild><a href="/docs" target="_blank" rel="noreferrer"><ExternalLink className="size-4" />打开 Swagger UI</a></Button><Button variant="outline" onClick={() => void runDownload('/openapi.json', 'openapi.json')} disabled={busy}><Download className="size-4" />下载 openapi.json</Button></div><div className="bg-muted/40 rounded-lg p-4 font-mono text-xs"><p>Swagger UI：/docs</p><p className="mt-1">OpenAPI：/openapi.json</p><p className="mt-1">ReDoc：/redoc</p></div></CardContent></Card><Card><CardHeader><CardTitle>Toonflow 适配器</CardTitle><CardDescription>导出配套的 TypeScript 供应商文件，导入 Toonflow 后配置服务地址；只有网关开启鉴权时才需要填写 Gateway Token。</CardDescription></CardHeader><CardContent className="space-y-4"><Button onClick={() => void runDownload('/admin/export/toonflow.ts', 'mediaGateway.ts')} disabled={busy}><Download className="size-4" />导出 Toonflow TS</Button><div className="bg-muted/40 rounded-lg p-4 text-xs"><p className="font-medium">供应商 ID：mediaGateway</p><p className="text-muted-foreground mt-1">包含 4 个图片模型与 3 个 H3 视频配置，使用统一任务接口查询、取消和下载结果。</p></div></CardContent></Card></div>
}

export default App

