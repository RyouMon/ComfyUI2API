import { useEffect, useState } from 'react'
import { Activity, Check, CircleAlert, Eye, EyeOff, Loader2, Plus, Save, Server, Trash2 } from 'lucide-react'
import { api } from '@/lib/api'
import { cn } from '@/lib/utils'
import { Button } from './ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from './ui/card'
import { Input } from './ui/input'
import { Label } from './ui/label'
import { Textarea } from './ui/textarea'
import { Switch } from './ui/switch'
import { Badge } from './ui/badge'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from './ui/dialog'

export type ComfyUIInstance = {
  id: string; name: string; base_url: string; description: string; enabled: boolean
  auth_mode?: 'bearer' | 'basic' | 'none'; auth_username?: string; proxy_url?: string; tls_verify?: boolean
  comfyui_token_configured?: boolean; comfyui_token?: string; clear_token?: boolean
  models?: { id: string; name: string }[]
}
type Health = {
  instance_id: string; checked_at: string; ok: boolean; latency_ms: number; message: string; version?: string
  queue?: { running: number; pending: number }
  devices?: { name: string; type: string; vram_total?: number; vram_free?: number }[]
}
const empty = (): ComfyUIInstance => ({ id: '', name: '', base_url: '', description: '', enabled: true })
const memory = (bytes?: number) => bytes == null ? '未知' : `${(bytes / 1024 ** 3).toFixed(1)} GB`

export function ComfyUIInstances({ items, onRefresh }: { items: ComfyUIInstance[]; onRefresh: () => Promise<void> }) {
  const [draft, setDraft] = useState<ComfyUIInstance | null>(null)
  const [search, setSearch] = useState('')
  const [showToken, setShowToken] = useState(false)
  const [busy, setBusy] = useState(false)
  const [checking, setChecking] = useState<string | null>(null)
  const [health, setHealth] = useState<Record<string, Health>>({})
  const [notice, setNotice] = useState<{ ok: boolean; text: string } | null>(null)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const saved = draft?.id ? items.find(item => item.id === draft.id) : undefined
  const result = draft?.id ? health[draft.id] : undefined
  useEffect(() => { setHealth({}) }, [items])
  const select = (item: ComfyUIInstance) => { setDraft({ ...item, comfyui_token: '', clear_token: false }); setShowToken(false); setNotice(null) }
  const update = (patch: Partial<ComfyUIInstance>) => setDraft(current => current ? { ...current, ...patch } : current)
  const save = async () => {
    if (!draft) return
    setBusy(true); setNotice(null)
    try {
      const item = await api('/admin/comfyui-instances' + (saved ? '/' + encodeURIComponent(draft.id) : ''), {
        method: saved ? 'PATCH' : 'POST', body: JSON.stringify({
          ...(draft.id ? { id: draft.id } : {}), name: draft.name, base_url: draft.base_url,
          description: draft.description, enabled: draft.enabled,
          auth_mode: draft.auth_mode || 'bearer', auth_username: draft.auth_username || 'comfyui',
          proxy_url: draft.proxy_url || '', tls_verify: draft.tls_verify !== false,
          comfyui_token: draft.comfyui_token || '', clear_token: !!draft.clear_token,
        }),
      })
      await onRefresh(); select(item); setNotice({ ok: true, text: '实例已保存。可执行健康检查，确认网关能够连接。' })
    } catch (error) { setNotice({ ok: false, text: error instanceof Error ? error.message : '保存失败' }) }
    finally { setBusy(false) }
  }
  const check = async (id: string) => {
    setChecking(id); setNotice(null)
    try { const value = await api('/admin/comfyui-instances/' + encodeURIComponent(id) + '/health'); setHealth(current => ({ ...current, [id]: value })) }
    catch (error) { setNotice({ ok: false, text: error instanceof Error ? error.message : '健康检查失败' }) }
    finally { setChecking(null) }
  }
  const remove = async () => {
    if (!saved) return
    setBusy(true)
    try { await api('/admin/comfyui-instances/' + encodeURIComponent(saved.id), { method: 'DELETE' }); await onRefresh(); setDraft(null); setConfirmDelete(false); setNotice({ ok: true, text: '实例已删除' }) }
    catch (error) { setConfirmDelete(false); setNotice({ ok: false, text: error instanceof Error ? error.message : '删除失败' }) }
    finally { setBusy(false) }
  }
  return <div className="min-w-0 space-y-5">
    <div className="flex min-w-0 flex-wrap items-center justify-between gap-3">
      <p className="max-w-2xl text-sm text-muted-foreground">集中管理 ComfyUI 连接，图片和视频模型引用同一套实例配置。</p>
      <Button onClick={() => select(empty())}><Plus className="size-4" />新增实例</Button>
    </div>
    {notice && <div role="status" className={cn('flex items-start gap-2 rounded-lg border p-3 text-sm', notice.ok ? 'border-success-border bg-success-surface text-success' : 'border-destructive/30 bg-destructive/10 text-destructive')}><CircleAlert className="mt-0.5 size-4 shrink-0" /><span className="break-words">{notice.text}</span></div>}
    <div className="grid min-w-0 gap-5 xl:grid-cols-[minmax(240px,320px)_minmax(0,1fr)]">
      <Card className="h-fit min-w-0"><CardHeader><CardTitle>ComfyUI 实例</CardTitle><CardDescription>{items.length} 个连接</CardDescription><Input aria-label="搜索实例" placeholder="搜索实例名称或地址" value={search} onChange={event => setSearch(event.target.value)} /></CardHeader>
        <CardContent className="min-w-0 space-y-2">{items.filter(item => (item.name + item.base_url).toLowerCase().includes(search.toLowerCase())).map(item => <div key={item.id} className={cn('min-w-0 rounded-xl border transition', draft?.id === item.id ? 'border-primary/40 bg-muted/60' : 'border-transparent hover:bg-muted/40')}>
          <button type="button" className="flex w-full min-w-0 items-start gap-3 rounded-xl p-3 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring" onClick={() => select(item)} aria-label={'编辑实例 ' + item.name}><Server className="mt-0.5 size-4 shrink-0 text-muted-foreground" /><span className="min-w-0 flex-1"><span className="block break-words text-sm font-medium">{item.name}</span><span className="mt-1 block break-all text-xs text-muted-foreground">{item.base_url}</span><span className="mt-2 flex flex-wrap gap-2"><Badge variant="secondary">{item.enabled ? '已启用' : '已停用'}</Badge><Badge variant="outline">{item.models?.length || 0} 个模型引用</Badge>{health[item.id] && <Badge variant={health[item.id].ok ? 'secondary' : 'destructive'}>{health[item.id].ok ? '连接正常' : '连接异常'}</Badge>}</span></span></button>
        </div>)}{!items.length && <p className="py-6 text-center text-sm text-muted-foreground">添加第一个 ComfyUI 实例</p>}</CardContent>
      </Card>
      <Card className="min-w-0"><CardHeader><CardTitle>{draft ? saved ? '编辑实例' : '新增实例' : '选择一个实例'}</CardTitle><CardDescription>健康检查从网关容器发出，反映生成任务实际使用的连接。</CardDescription></CardHeader>
      <CardContent className="min-w-0">{draft && <form className="min-w-0 space-y-5" onSubmit={event => { event.preventDefault(); void save() }}>
        <div className="space-y-2"><Label htmlFor="instance-name">实例名称</Label><Input id="instance-name" required value={draft.name} placeholder="例如：本机 ComfyUI、工作站 4090" onChange={event => update({ name: event.target.value })} /></div>
        <div className="space-y-2"><Label htmlFor="instance-url">服务地址</Label><Input id="instance-url" type="url" required value={draft.base_url} placeholder="http://host.docker.internal:18888" onChange={event => update({ base_url: event.target.value })} /><p className="text-xs leading-relaxed text-muted-foreground">Docker 中访问宿主机时使用 host.docker.internal；远程实例填写可访问的 HTTP / HTTPS 地址。</p></div>
        <div className="grid min-w-0 gap-4 md:grid-cols-2">
          <div className="space-y-2"><Label htmlFor="instance-auth-mode">认证方式</Label><select id="instance-auth-mode" className="border-input bg-background ring-offset-background focus:ring-ring flex h-10 w-full rounded-md border px-3 py-2 text-base focus:outline-none focus:ring-2 focus:ring-offset-2 md:text-sm" value={draft.auth_mode || 'bearer'} onChange={event => update({ auth_mode: event.target.value as ComfyUIInstance['auth_mode'] })}><option value="bearer">Bearer Token</option><option value="basic">HTTP Basic（Token 作为密码）</option><option value="none">无认证</option></select></div>
          {draft.auth_mode === 'basic' && <div className="space-y-2"><Label htmlFor="instance-auth-username">Basic 用户名</Label><Input id="instance-auth-username" value={draft.auth_username || 'comfyui'} placeholder="comfyui" onChange={event => update({ auth_username: event.target.value })} /></div>}
        </div>
        <div className="space-y-2"><Label htmlFor="instance-token">Token</Label><div className="relative"><Input id="instance-token" className="pr-10" type={showToken ? 'text' : 'password'} autoComplete="new-password" value={draft.comfyui_token || ''} placeholder={draft.comfyui_token_configured ? '已配置，留空保持' : '可选，未启用鉴权时留空'} disabled={draft.clear_token} onChange={event => update({ comfyui_token: event.target.value })} /><Button type="button" variant="ghost" size="icon" className="absolute right-0 top-0" aria-label={showToken ? '隐藏 Token' : '显示 Token'} onClick={() => setShowToken(!showToken)}>{showToken ? <EyeOff className="size-4" /> : <Eye className="size-4" />}</Button></div>{draft.comfyui_token_configured && <div className="flex items-center justify-between gap-3 rounded-lg bg-muted/40 p-3"><Label htmlFor="instance-clear-token" className="text-xs">清除已保存的 Token</Label><Switch id="instance-clear-token" checked={!!draft.clear_token} onCheckedChange={value => update({ clear_token: value })} /></div>}</div>
        <div className="space-y-2"><Label htmlFor="instance-proxy">网关代理（可选）</Label><Input id="instance-proxy" type="url" value={draft.proxy_url || ''} placeholder="http://host.docker.internal:7890" onChange={event => update({ proxy_url: event.target.value })} /><p className="text-xs leading-relaxed text-muted-foreground">Docker 无法直接访问局域网时，填写网关容器可访问的 HTTP/HTTPS 代理地址。</p></div>
        <div className="flex items-center justify-between gap-3 rounded-lg bg-muted/40 p-3"><div><Label htmlFor="instance-tls-verify">验证 HTTPS 证书</Label><p className="mt-1 text-xs text-muted-foreground">自签名或局域网 CA 未安装时可关闭。</p></div><Switch id="instance-tls-verify" checked={draft.tls_verify !== false} onCheckedChange={value => update({ tls_verify: value })} /></div>
        <div className="space-y-2"><Label htmlFor="instance-description">说明</Label><Textarea id="instance-description" rows={2} value={draft.description || ''} placeholder="用途或部署位置（可选）" onChange={event => update({ description: event.target.value })} /></div>
        <div className="flex items-center justify-between gap-3 rounded-lg bg-muted/40 p-3"><div><Label htmlFor="instance-enabled">启用实例</Label><p className="mt-1 text-xs text-muted-foreground">停用后不接受新任务，已提交的任务继续执行。</p></div><Switch id="instance-enabled" checked={draft.enabled} onCheckedChange={value => update({ enabled: value })} /></div>
        {saved && <section className="min-w-0 space-y-3 rounded-xl border p-4"><div className="flex flex-wrap items-center justify-between gap-3"><h3 className="text-sm font-medium">连接状态</h3><Button type="button" variant="outline" size="sm" disabled={checking !== null || busy} onClick={() => void check(saved.id)}>{checking === saved.id ? <Loader2 className="size-4 animate-spin" /> : <Activity className="size-4" />}健康检查</Button></div>
          {result ? <div className="space-y-3 text-sm" role="status"><p className={cn('flex items-center gap-2', result.ok ? 'text-success' : 'text-destructive')}>{result.ok ? <Check className="size-4" /> : <CircleAlert className="size-4" />}{result.message}<span className="ml-auto text-xs text-muted-foreground tabular-nums">{result.latency_ms} ms</span></p>{result.ok && <><div className="grid grid-cols-2 gap-2 text-xs tabular-nums"><div className="rounded-lg bg-muted/50 p-3">运行中 <strong className="ml-2">{result.queue?.running}</strong></div><div className="rounded-lg bg-muted/50 p-3">排队中 <strong className="ml-2">{result.queue?.pending}</strong></div></div>{result.version && <p className="text-xs text-muted-foreground">ComfyUI {result.version}</p>}{result.devices?.map((device, index) => <div key={index} className="min-w-0 text-xs tabular-nums"><p className="break-words font-medium">{device.name}</p><p className="mt-1 text-muted-foreground">可用显存 {memory(device.vram_free)} / {memory(device.vram_total)}</p></div>)}</>}<p className="text-xs text-muted-foreground tabular-nums">检查时间：{new Date(result.checked_at).toLocaleString()}</p></div> : <p className="text-xs text-muted-foreground">检查已保存的地址和 Token。修改连接后请先保存。</p>}
        </section>}
        {saved && <div className="space-y-2"><p className="text-sm font-medium">引用此实例的模型</p><div className="flex flex-wrap gap-2">{saved.models?.length ? saved.models.map(model => <Badge key={model.id} variant="secondary" className="max-w-full whitespace-normal break-words">{model.name}</Badge>) : <span className="text-xs text-muted-foreground">暂无模型引用</span>}</div><p className="break-all font-mono text-xs text-muted-foreground">{saved.id}</p></div>}
        <div className="flex flex-wrap items-center justify-between gap-3 border-t pt-4"><Button type="button" variant="outline" disabled={!saved || !!saved.models?.length || busy} title={saved?.models?.length ? '请先将引用此实例的模型切换到其他实例' : '删除实例'} onClick={() => setConfirmDelete(true)}><Trash2 className="size-4" />删除实例</Button><Button type="submit" disabled={busy}>{busy ? <Loader2 className="size-4 animate-spin" /> : <Save className="size-4" />}保存实例</Button></div>
      </form>}</CardContent></Card>
    </div>
    <Dialog open={confirmDelete} onOpenChange={setConfirmDelete}><DialogContent><DialogHeader><DialogTitle>删除 ComfyUI 实例？</DialogTitle><DialogDescription>删除“{saved?.name}”的网关连接配置。ComfyUI 服务及其文件不受影响。</DialogDescription></DialogHeader><DialogFooter><Button variant="outline" onClick={() => setConfirmDelete(false)}>返回</Button><Button variant="destructive" disabled={busy} onClick={() => void remove()}>确认删除</Button></DialogFooter></DialogContent></Dialog>
  </div>
}
