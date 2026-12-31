import { useEffect, useLayoutEffect, useState, type FormEvent } from 'react'
import { Activity, Check, CircleAlert, Eye, EyeOff, Loader2, Trash2 } from 'lucide-react'
import { toast } from 'sonner'
import { api } from '@/lib/api'
import { routeHash, type EditorNavigation } from '@/lib/settings-route'
import { cn } from '@/lib/utils'
import { EditorHeader, MissingItem, SettingsList, SettingsRow } from '@/components/layout/SettingsLayout'
import { AdminSelect } from '@/components/ui/admin-select'
import { Button } from '@/components/ui/button'
import { ConfirmOptions, useConfirm } from '@/components/ui/confirm-dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { Switch } from '@/components/ui/switch'

export type ComfyUIInstance = {
  kind?: 'comfyui' | 'tela'
  resource_group?: string
  id: string
  name: string
  base_url: string
  description: string
  enabled: boolean
  auth_mode?: 'bearer' | 'basic' | 'none'
  auth_username?: string
  proxy_url?: string
  tls_verify?: boolean
  comfyui_token_configured?: boolean
  comfyui_token?: string
  clear_token?: boolean
  models?: { id: string; name: string }[]
}

type Health = {
  kind?: 'comfyui' | 'tela'
  models?: { id: string }[]
  checked_at?: string
  ok: boolean
  latency_ms?: number
  message: string
  version?: string
  queue?: { running: number; pending: number }
  devices?: { name: string; type: string; vram_total?: number; vram_free?: number }[]
}

type Props = {
  items: ComfyUIInstance[]
  onRefresh: () => Promise<void>
  navigation: EditorNavigation
}

const memory = (bytes?: number) => (bytes == null ? '未知' : `${(bytes / 1024 ** 3).toFixed(1)} GB`)

const endpoint = '/admin/generation-backends'

function HealthButton({
  item,
  checking,
  onCheck,
  disabled,
}: {
  item: ComfyUIInstance
  checking: boolean
  onCheck: (item: ComfyUIInstance) => void
  disabled?: boolean
}) {
  return (
    <Button
      type="button"
      variant="ghost"
      size="sm"
      className="h-9"
      disabled={checking || disabled}
      aria-label={'健康检查 ' + item.name}
      onClick={() => onCheck(item)}
    >
      {checking ? <Loader2 className="animate-spin" /> : <Activity />}
      {checking ? '检查中…' : '健康检查'}
    </Button>
  )
}

function HealthResult({ result }: { result: Health }) {
  return (
    <div className="space-y-2 text-sm" role="status">
      <div className={cn('flex flex-wrap items-center gap-2', result.ok ? 'text-success' : 'text-destructive-soft')}>
        {result.ok ? <Check className="size-4" /> : <CircleAlert className="size-4" />}
        <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">{result.message}</span>
        {result.latency_ms != null && <span className="text-xs tabular-nums text-muted-foreground">{result.latency_ms} ms</span>}
      </div>
      {result.ok && (
        <>
          {result.queue && (
            <p className="tabular-nums">
              运行中 {result.queue.running} · 排队中 {result.queue.pending}
            </p>
          )}
          {result.version && <p className="text-xs text-muted-foreground">{result.kind === 'tela' ? 'Tela' : 'ComfyUI'} {result.version}
            {result.models && ' · ' + result.models.length + ' 个权重'}</p>}
          {result.devices?.map((device, index) => (
            <div key={index} className="flex flex-wrap justify-between gap-x-4 gap-y-1">
              <span className="[overflow-wrap:anywhere]">{device.name}</span>
              <span className="tabular-nums text-muted-foreground">
                可用显存 {memory(device.vram_free)} / {memory(device.vram_total)}
              </span>
            </div>
          ))}
        </>
      )}
      {result.checked_at && <p className="text-xs tabular-nums text-muted-foreground">检查时间 {new Date(result.checked_at).toLocaleString()}</p>}
    </div>
  )
}

export function ComfyUIInstances({ items, onRefresh, navigation }: Props) {
  const [search, setSearch] = useState('')
  // Keys are the saved records so a check cannot report on a newer version of the same connection.
  const [health, setHealth] = useState(() => new Map<ComfyUIInstance, Health | null>())
  useEffect(() => {
    setHealth(new Map())
  }, [items])
  const check = async (item: ComfyUIInstance) => {
    setHealth((current) => new Map(current).set(item, null))
    try {
      const result = await api(endpoint + '/' + encodeURIComponent(item.id) + '/health')
      setHealth((current) => new Map(current).set(item, result))
    } catch (error) {
      const message = error instanceof Error ? error.message : '健康检查失败，请重试。'
      setHealth((current) => new Map(current).set(item, { ok: false, message }))
    }
  }
  const { editor } = navigation
  if (editor) {
    const saved = editor.mode === 'edit' ? items.find((item) => item.id === editor.id) : undefined
    if (!saved && editor.mode !== 'new') return <MissingItem onBack={navigation.onBack} />
    return (
      <InstanceForm
        key={editor.mode + '/' + editor.id}
        saved={saved}
        onRefresh={onRefresh}
        navigation={navigation}
        result={saved ? health.get(saved) : undefined}
        onCheck={check}
      />
    )
  }

  const query = search.trim().toLowerCase()
  const filtered = items.filter((item) => [item.name, item.base_url, item.id].some((value) => value.toLowerCase().includes(query)))
  return (
    <SettingsList
      title="生成后端"
      description="管理生成模型使用的连接。健康检查会从网关访问已保存的实例。"
      createLabel="新增实例"
      onNew={() => navigation.onOpen('new')}
      searchLabel="搜索实例名称、地址或 ID"
      search={search}
      setSearch={setSearch}
      count={filtered.length}
    >
      {filtered.map((item) => {
        const result = health.get(item)
        return (
          <SettingsRow
            key={item.id}
            id={item.id}
            name={item.name}
            detail={(item.kind === 'tela' ? 'Tela' : 'ComfyUI') + ' · ' + item.base_url}
            enabled={item.enabled}
            onEdit={() => navigation.onOpen('edit', item.id)}
            action={<HealthButton item={item} checking={result === null} onCheck={check} />}
            summary={
              <>
                <span className="tabular-nums">{item.models?.length || 0} 个模型引用</span>
                <span
                  role="status"
                  className={cn(
                    'block text-xs leading-5 tabular-nums [overflow-wrap:anywhere]',
                    result && (result.ok ? 'text-success' : 'text-destructive-soft'),
                  )}
                >
                  {result === null
                    ? '正在检查连接…'
                    : result && (
                        <>
                          {result.message}
                          {result.latency_ms != null && ' · ' + result.latency_ms + ' ms'}
                        </>
                      )}
                </span>
              </>
            }
          />
        )
      })}
    </SettingsList>
  )
}

function makeDraft(item?: ComfyUIInstance) {
  return {
    kind: item?.kind ?? 'comfyui',
    resource_group: item?.resource_group ?? '',
    name: item?.name ?? '',
    description: item?.description ?? '',
    base_url: item?.base_url ?? '',
    enabled: item?.enabled ?? true,
    auth_mode: item?.auth_mode ?? 'bearer',
    auth_username: item?.auth_username ?? 'comfyui',
    proxy_url: item?.proxy_url ?? '',
    tls_verify: item?.tls_verify ?? true,
    comfyui_token: '',
    clear_token: false,
  }
}

type InstanceFormProps = Omit<Props, 'items'> & {
  saved?: ComfyUIInstance
  result?: Health | null
  onCheck: (item: ComfyUIInstance) => void
}

function InstanceForm({ saved, navigation, onRefresh, result, onCheck }: InstanceFormProps) {
  const { onBack, onDone, onDirtyChange } = navigation
  const { confirm, dialog } = useConfirm()
  const [initial] = useState(() => makeDraft(saved))
  const [draft, setDraft] = useState(initial)
  const [showToken, setShowToken] = useState(false)
  const [busy, setBusy] = useState<'save' | 'remove' | null>(null)
  const dirty = JSON.stringify(draft) !== JSON.stringify(initial)
  useLayoutEffect(() => {
    onDirtyChange(dirty)
  }, [dirty, onDirtyChange])
  const update = (patch: Partial<typeof draft>) => setDraft((current) => ({ ...current, ...patch }))

  const { save, remove } = instanceActions({ busy, draft, confirm, setBusy, saved, onRefresh, onDone })

  return (
    <>
      <EditorHeader
        title={saved ? '编辑实例 · ' + saved.name : '新增实例'}
        onBack={onBack}
        form="instance-form"
        status={busy === 'remove' ? '正在删除…' : dirty ? '有未保存的修改' : undefined}
        saving={busy === 'save'}
        disabled={busy === 'remove'}
        saveLabel="保存实例"
      />
      <form id="instance-form" onSubmit={save} className="mt-6 min-w-0">
        <fieldset disabled={!!busy} className="min-w-0 space-y-6">
          {renderConnection(draft, update, !!saved)}
          {renderAuthentication({ draft, busy, update, showToken, saved, setShowToken })}
          {saved && (
            <>
              <section className="space-y-3 border-t pt-6">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <h3 className="font-semibold">连接状态</h3>
                  <HealthButton item={saved} checking={result === null} onCheck={onCheck} disabled={dirty || !!busy} />
                </div>
                <p className="text-xs leading-5 text-muted-foreground">
                  {dirty ? '请保存修改后，在列表中检查新配置。' : '使用已保存的服务地址和认证信息检查连接。'}
                </p>
                {result && <HealthResult result={result} />}
              </section>
              <section className="space-y-3 border-t pt-6">
                <h3 className="font-semibold">引用此实例的模型</h3>
                <p className="break-all text-xs text-muted-foreground">
                  实例 ID <code>{saved.id}</code>
                </p>
                {saved.models?.length ? (
                  <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
                    {saved.models.map((model) => (
                      <a
                        key={model.id}
                        href={routeHash({ page: 'models', editor: { mode: 'edit', id: model.id } })}
                        className="min-w-0 rounded-sm py-2 text-sm underline hover:no-underline focus-visible:ring-2 focus-visible:ring-ring [overflow-wrap:anywhere]"
                      >
                        {model.name}
                      </a>
                    ))}
                  </div>
                ) : (
                  <p className="text-sm text-muted-foreground">暂无模型引用</p>
                )}
                <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
                  {!!saved.models?.length && <p className="text-xs leading-5 text-muted-foreground">删除前请先将以上模型切换到其他实例。</p>}
                  <Button
                    type="button"
                    variant="outline"
                    className="ml-auto text-destructive-soft"
                    disabled={!!saved.models?.length || !!busy}
                    onClick={() => void remove()}
                  >
                    <Trash2 />
                    删除实例
                  </Button>
                </div>
              </section>
            </>
          )}
        </fieldset>
      </form>
      {dialog}
    </>
  )
}

type RenderAuthenticationOptions = {
  draft: ReturnType<typeof makeDraft>
  busy: string | null
  update: (patch: Partial<ReturnType<typeof makeDraft>>) => void
  showToken: boolean
  saved: ComfyUIInstance | undefined
  setShowToken: React.Dispatch<React.SetStateAction<boolean>>
}

type InstanceActionsOptions = {
  busy: string | null
  draft: {
    name: string
    description: string
    base_url: string
    enabled: boolean
    auth_mode: 'bearer' | 'basic' | 'none'
    auth_username: string
    proxy_url: string
    tls_verify: boolean
    comfyui_token: string
    clear_token: boolean
  }
  confirm: (next: ConfirmOptions) => Promise<boolean>
  setBusy: React.Dispatch<React.SetStateAction<'save' | 'remove' | null>>
  saved: ComfyUIInstance | undefined
  onRefresh: () => Promise<void>
  onDone: () => void
}

function instanceActions({ busy, draft, confirm, setBusy, saved, onRefresh, onDone }: InstanceActionsOptions) {
  const save = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (busy) return
    if (
      draft.clear_token &&
      !(await confirm({
        title: '清除已保存的 Token？',
        description: '保存后将移除该实例的 Token。如需恢复，请重新输入。',
        confirmLabel: '清除并保存',
        destructive: true,
      }))
    )
      return
    setBusy('save')
    try {
      await api(endpoint + (saved ? '/' + encodeURIComponent(saved.id) : ''), {
        method: saved ? 'PATCH' : 'POST',
        body: JSON.stringify({
          ...draft,
          id: saved?.id,
          comfyui_token: draft.clear_token || draft.auth_mode === 'none' ? '' : draft.comfyui_token,
        }),
      })
      await onRefresh()
      toast.success('实例已保存', { description: '可在列表中检查连接。' })
      onDone()
    } catch (error) {
      toast.error('保存实例失败', { description: error instanceof Error ? error.message : '请稍后重试' })
    } finally {
      setBusy(null)
    }
  }
  const remove = async () => {
    if (!saved || busy || saved.models?.length) return
    if (
      !(await confirm({
        title: '删除生成后端？',
        description: '将删除“' + saved.name + '”的网关连接配置。上游服务及其文件不受影响。',
        confirmLabel: '确认删除',
        destructive: true,
      }))
    )
      return
    setBusy('remove')
    try {
      await api(endpoint + '/' + encodeURIComponent(saved.id), { method: 'DELETE' })
      await onRefresh()
      toast.success('实例已删除')
      onDone()
    } catch (error) {
      toast.error('删除实例失败', { description: error instanceof Error ? error.message : '请稍后重试' })
    } finally {
      setBusy(null)
    }
  }
  return { save, remove }
}

function renderAuthentication({ draft, busy, update, showToken, saved, setShowToken }: RenderAuthenticationOptions) {
  return (
    <section className="space-y-4 border-t pt-6">
      <h3 className="font-semibold">连接与认证</h3>
      <div className="grid min-w-0 gap-4 sm:grid-cols-2">
        <div className="min-w-0 space-y-2">
          <Label htmlFor="instance-auth-mode">认证方式</Label>
          <AdminSelect
            id="instance-auth-mode"
            value={draft.auth_mode}
            disabled={!!busy}
            onChange={(event) => update({ auth_mode: event.target.value as typeof draft.auth_mode })}
          >
            <option value="bearer">Bearer Token</option>
            {draft.kind !== 'tela' && <option value="basic">HTTP Basic</option>}
            <option value="none">无认证</option>
          </AdminSelect>
        </div>
        {draft.auth_mode === 'basic' && (
          <div className="min-w-0 space-y-2">
            <Label htmlFor="instance-auth-username">Basic 用户名</Label>
            <Input
              id="instance-auth-username"
              value={draft.auth_username}
              required
              placeholder="comfyui"
              onChange={(event) => update({ auth_username: event.target.value })}
            />
          </div>
        )}
        {draft.auth_mode !== 'none' && (
          <div className="min-w-0 space-y-2">
            <Label htmlFor="instance-token">{draft.auth_mode === 'basic' ? 'Token（用作 Basic 密码）' : 'Token'}</Label>
            <div className="relative">
              <Input
                id="instance-token"
                className="pr-10"
                type={showToken ? 'text' : 'password'}
                autoComplete="new-password"
                value={draft.clear_token ? '' : draft.comfyui_token}
                disabled={draft.clear_token}
                placeholder={draft.clear_token ? '保存后将清除 Token' : saved?.comfyui_token_configured ? '已配置，留空保持原值' : '可选'}
                onChange={(event) => update({ comfyui_token: event.target.value })}
              />
              <Button
                type="button"
                variant="ghost"
                size="icon"
                className="absolute right-0 top-0"
                disabled={draft.clear_token}
                aria-label={showToken ? '隐藏 Token' : '显示 Token'}
                onClick={() => setShowToken(!showToken)}
              >
                {showToken ? <EyeOff /> : <Eye />}
              </Button>
            </div>
          </div>
        )}
        <div className="min-w-0 space-y-2">
          <Label htmlFor="instance-proxy">网关代理（可选）</Label>
          <Input
            id="instance-proxy"
            type="url"
            value={draft.proxy_url}
            placeholder="http://host.docker.internal:7890"
            aria-describedby="instance-proxy-help"
            onChange={(event) => update({ proxy_url: event.target.value })}
          />
          <p id="instance-proxy-help" className="text-xs leading-5 text-muted-foreground">
            网关无法直连时，填写 HTTP 或 HTTPS 代理地址。
          </p>
        </div>
      </div>
      {saved?.comfyui_token_configured && (
        <div className="flex min-h-9 items-center justify-between gap-3">
          <Label htmlFor="instance-clear-token">清除已保存的 Token</Label>
          <Switch id="instance-clear-token" checked={draft.clear_token} onCheckedChange={(clear_token) => update({ clear_token })} />
        </div>
      )}
      <div className="flex items-center justify-between gap-3">
        <div>
          <Label htmlFor="instance-tls-verify">验证 HTTPS 证书</Label>
          <p className="mt-1 text-xs leading-5 text-muted-foreground">仅影响 HTTPS 地址。关闭后将跳过服务器证书验证。</p>
        </div>
        <Switch id="instance-tls-verify" checked={draft.tls_verify} onCheckedChange={(tls_verify) => update({ tls_verify })} />
      </div>
    </section>
  )
}

function renderConnection(draft: ReturnType<typeof makeDraft>, update: (patch: Partial<ReturnType<typeof makeDraft>>) => void, saved: boolean) {
  const tela = draft.kind === 'tela'
  return (
    <section className="space-y-4">
      <h3 className="font-semibold">基本信息</h3>
      <div className="grid min-w-0 gap-4 sm:grid-cols-2">
        <div className="min-w-0 space-y-2">
          <Label htmlFor="instance-kind">后端类型</Label>
          <AdminSelect id="instance-kind" value={draft.kind} disabled={saved}
            onChange={(event) => update({ kind: event.target.value as typeof draft.kind, auth_mode: 'bearer' })}>
            <option value="comfyui">ComfyUI</option>
            <option value="tela">Tela API</option>
          </AdminSelect>
        </div>
        <div className="min-w-0 space-y-2">
          <Label htmlFor="instance-group">资源组（可选）</Label>
          <Input id="instance-group" placeholder="例如 gpu-0" value={draft.resource_group}
            onChange={(event) => update({ resource_group: event.target.value })} />
          <p className="text-xs leading-5 text-muted-foreground">共用显卡的实例填写相同组名，网关将依次执行任务。</p>
        </div>
        <div className="min-w-0 space-y-2">
          <Label htmlFor="instance-name">实例名称</Label>
          <Input
            id="instance-name"
            required
            value={draft.name}
            placeholder={tela ? '例如本机 Tela' : '例如本机 ComfyUI'}
            onChange={(event) => update({ name: event.target.value })}
          />
        </div>
        <div className="min-w-0 space-y-2">
          <Label htmlFor="instance-url">服务地址</Label>
          <Input
            id="instance-url"
            type="url"
            required
            value={draft.base_url}
            placeholder={tela ? 'http://host.docker.internal:8765' : 'http://host.docker.internal:18888'}
            aria-describedby="instance-url-help"
            onChange={(event) => update({ base_url: event.target.value })}
          />
          <p id="instance-url-help" className="text-xs leading-5 text-muted-foreground">
            {tela ? '填写 Tela 服务根地址，省略 /v1。' : '请填写网关可访问的 HTTP 或 HTTPS 地址。'}Docker 容器访问宿主机可使用 host.docker.internal。
          </p>
        </div>
      </div>
      <div className="space-y-2">
        <Label htmlFor="instance-description">说明（可选）</Label>
        <Textarea
          id="instance-description"
          rows={2}
          value={draft.description}
          placeholder="用途或部署位置"
          onChange={(event) => update({ description: event.target.value })}
        />
      </div>
      <div className="flex items-center justify-between gap-3">
        <div>
          <Label htmlFor="instance-enabled">启用实例</Label>
          <p className="mt-1 text-xs leading-5 text-muted-foreground">停用后不再接收新任务，已提交的任务继续执行。</p>
        </div>
        <Switch id="instance-enabled" checked={draft.enabled} onCheckedChange={(enabled) => update({ enabled })} />
      </div>
    </section>
  )
}
