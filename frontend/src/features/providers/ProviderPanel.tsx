import { useId, useLayoutEffect, useRef, useState } from 'react'
import { Activity, Eye, EyeOff, Plus, Trash2 } from 'lucide-react'
import { toast } from 'sonner'
import { api } from '@/lib/api'
import {
  buildProviderSaveRequest,
  buildProviderTestPayload,
  normalizeProviderModels,
  providerEditorFields,
  providerModelsForSave,
  validateProviderModels,
  type ProviderModel,
} from '@/lib/provider-models'
import type { EditorNavigation, SaveFunction, RemoveFunction } from '@/lib/settings-route'
import { EditorHeader, MissingItem, SettingsList, SettingsRow } from '@/components/layout/SettingsLayout'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Switch } from '@/components/ui/switch'
import { cn } from '@/lib/utils'

function TextField({
  label,
  value,
  onChange,
  placeholder,
  type = 'text',
}: {
  label: string
  value: string
  onChange: (value: string) => void
  placeholder?: string
  type?: string
}) {
  const id = useId()
  return (
    <div className="min-w-0 space-y-2">
      <Label htmlFor={id}>{label}</Label>
      <Input id={id} type={type} value={value} placeholder={placeholder} onChange={(event) => onChange(event.target.value)} />
    </div>
  )
}

function positiveInteger(value: string): number | undefined {
  const parsed = Number(value.trim())
  return Number.isInteger(parsed) && parsed > 0 ? parsed : undefined
}

function SecretField({
  label,
  value,
  onChange,
  visible,
  setVisible,
  placeholder,
}: {
  label: string
  value: string
  onChange: (value: string) => void
  visible: boolean
  setVisible: (visible: boolean) => void
  placeholder?: string
}) {
  const id = useId()
  return (
    <div className="min-w-0 space-y-2">
      <Label htmlFor={id}>{label}</Label>
      <div className="relative min-w-0">
        <Input
          id={id}
          className="pr-10"
          type={visible ? 'text' : 'password'}
          value={value}
          placeholder={placeholder}
          onChange={(event) => onChange(event.target.value)}
        />
        <button
          type="button"
          className="text-muted-foreground hover:text-foreground absolute inset-y-0 right-0 flex w-10 items-center justify-center rounded-r-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          onClick={() => setVisible(!visible)}
          aria-label={visible ? '隐藏密钥' : '显示密钥'}
          title={visible ? '隐藏密钥' : '显示密钥'}
        >
          {visible ? <EyeOff className="size-4" /> : <Eye className="size-4" />}
        </button>
      </div>
    </div>
  )
}

type Props = {
  items: any[]
  navigation: EditorNavigation
  save: SaveFunction
  remove: RemoveFunction
}

function blankProvider() {
  return {
    id: '',
    _savedId: '',
    name: '',
    kind: 'openai_compatible',
    base_url: 'http://host.docker.internal:14000/v1',
    chat_path: '/chat/completions',
    model: '',
    models: [{ model: '', name: '' }],
    api_key: '',
    config_json: {},
    enabled: true,
  }
}

function modelNames(provider: any) {
  return normalizeProviderModels(provider.models || [provider.model])
    .map((item) => item.model)
    .join('、')
}

export function ProviderPanel({ items, navigation, save, remove }: Props) {
  const [search, setSearch] = useState('')
  const { editor, onOpen, onBack } = navigation
  if (editor) {
    const source = items.find((item) => item.id === editor.id)
    if (!source && editor.mode === 'edit') return <MissingItem onBack={onBack} />
    return <ProviderForm key={editor.id} source={source} navigation={navigation} save={save} remove={remove} />
  }
  const matches = items.filter((item) =>
    [item.id, item.name, item.base_url, modelNames(item)].join(' ').toLowerCase().includes(search.trim().toLowerCase()),
  )
  return (
    <SettingsList
      title="LLM 提供商"
      description="为 Context IR 配置 OpenAI 兼容接口和可用模型。"
      createLabel="新增提供商"
      onNew={() => onOpen('new')}
      searchLabel="搜索提供商、地址或模型 ID"
      search={search}
      setSearch={setSearch}
      count={matches.length}
    >
      {matches.map((item) => (
        <SettingsRow
          key={item.id}
          id={item.id}
          name={item.name || item.id}
          detail={item.base_url}
          enabled={item.enabled !== false}
          summary={<span className="block break-all text-xs leading-5">{modelNames(item)}</span>}
          onEdit={() => onOpen('edit', item.id)}
        />
      ))}
    </SettingsList>
  )
}

function ProviderForm({ source, navigation, save, remove }: Omit<Props, 'items'> & { source?: any }) {
  const [current, setValue] = useState(() => (source ? { ...source, _savedId: source.id } : blankProvider()))
  const [saving, setSaving] = useState(false)
  const [initialFields] = useState(() => providerEditorFields(current))
  const fields = providerEditorFields(current)
  const dirty = JSON.stringify(initialFields) !== JSON.stringify(fields)
  const { onDirtyChange, onBack, onDone } = navigation
  useLayoutEffect(() => onDirtyChange(dirty), [dirty, onDirtyChange])
  const savedId = typeof current?._savedId === 'string' ? current._savedId : ''
  const [visible, setVisible] = useState(false)
  const [testing, setTesting] = useState(false)
  const update = (patch: any) => setValue(current ? { ...current, ...patch } : current)
  const { providerConfig, updateProviderConfig } = providerSettings(current, update)
  const providerModels = fields.models
  const [showErrors, setShowErrors] = useState(false)
  const modelInputs = useRef<(HTMLInputElement | null)[]>([])
  const issue = validateProviderModels(providerModels)
  const updateModels = (models: ProviderModel[]) => update({ models })
  const updateModel = (index: number, patch: Partial<ProviderModel>) => {
    updateModels(providerModels.map((item, itemIndex) => (itemIndex === index ? { ...item, ...patch } : item)))
  }
  const { saveProvider, testProvider } = providerActions({
    issue,
    setShowErrors,
    modelInputs,
    providerModels,
    saving,
    testing,
    current,
    setSaving,
    save,
    onDone,
    setTesting,
  })
  const pendingRename = Boolean(savedId && String(current?.id || '').trim() && String(current?.id || '').trim() !== savedId)
  return (
    <div className="space-y-6">
      <EditorHeader
        title={savedId ? '编辑提供商 · ' + (source.name || savedId) : '新增 LLM 提供商'}
        status={dirty && '有未保存的修改'}
        onBack={onBack}
        saving={saving}
        disabled={testing}
        saveLabel="保存提供商"
        onSave={() => void saveProvider()}
      />
      <fieldset disabled={saving || testing} className="min-w-0 space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h3 className="font-semibold">接口设置</h3>
          <Button type="button" variant="outline" onClick={() => void testProvider()}>
            <Activity className={cn('size-4', testing && 'animate-pulse')} />
            {testing ? '测试中…' : '测试连接'}
          </Button>
        </div>
        {renderProviderConnection({ savedId, current, update, pendingRename, visible, setVisible, providerConfig, updateProviderConfig })}
        {renderProviderModels({ updateModels, providerModels, modelInputs, showErrors, issue, updateModel })}
        <CertificateCheck enabled={providerConfig.tls_verify !== false} update={updateProviderConfig} />
        <div className="flex items-center justify-between gap-3 rounded-xl bg-muted/40 p-4">
          <div>
            <Label htmlFor="provider-enabled" className="text-sm font-medium">
              启用
            </Label>
            <p className="text-muted-foreground mt-1 text-xs">禁用后 Context IR 不会调用它。</p>
          </div>
          <Switch id="provider-enabled" checked={current.enabled !== false} onCheckedChange={(enabled) => update({ enabled })} />
        </div>
        {savedId && (
          <div className="border-t pt-5">
            <Button
              type="button"
              variant="outline"
              className="text-destructive-soft"
              onClick={async () => {
                setSaving(true)
                try {
                  if (await remove('/admin/llm-providers', savedId, source.name || savedId)) onDone()
                } finally {
                  setSaving(false)
                }
              }}
            >
              <Trash2 />
              删除提供商
            </Button>
          </div>
        )}
      </fieldset>
    </div>
  )
}

type ProviderActionsOptions = {
  issue: { index: number; message: string } | null
  setShowErrors: React.Dispatch<React.SetStateAction<boolean>>
  modelInputs: React.RefObject<(HTMLInputElement | null)[]>
  providerModels: ProviderModel[]
  saving: boolean
  testing: boolean
  current: any
  setSaving: React.Dispatch<React.SetStateAction<boolean>>
  save: SaveFunction
  onDone: () => void
  setTesting: React.Dispatch<React.SetStateAction<boolean>>
}

function providerActions({
  issue,
  setShowErrors,
  modelInputs,
  providerModels,
  saving,
  testing,
  current,
  setSaving,
  save,
  onDone,
  setTesting,
}: ProviderActionsOptions) {
  const checkedModels = () => {
    if (issue) {
      setShowErrors(true)
      modelInputs.current[issue.index]?.focus()
      return null
    }
    return providerModelsForSave(providerModels)
  }
  const saveProvider = async () => {
    if (saving || testing) return
    const models = checkedModels()
    if (!models) return
    const request = buildProviderSaveRequest(current, models)
    setSaving(true)
    try {
      if (await save('/admin/llm-providers', request.method, request.payload, request.targetId)) onDone()
    } finally {
      setSaving(false)
    }
  }
  const testProvider = async () => {
    if (!current || testing) return
    const models = checkedModels()
    if (!models) return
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
    } finally {
      setTesting(false)
    }
  }
  return { saveProvider, testProvider }
}

function providerSettings(current: any, update: (patch: any) => void) {
  const providerConfig =
    current?.config_json && typeof current.config_json === 'object' && !Array.isArray(current.config_json) ? current.config_json : {}
  const updateProviderConfig = (patch: Record<string, unknown>) => update({ config_json: { ...providerConfig, ...patch } })
  return { providerConfig, updateProviderConfig }
}

type RenderProviderConnectionOptions = {
  savedId: any
  current: any
  update: (patch: any) => void
  pendingRename: boolean
  visible: boolean
  setVisible: React.Dispatch<React.SetStateAction<boolean>>
  providerConfig: any
  updateProviderConfig: (patch: Record<string, unknown>) => void
}

function renderProviderConnection({
  savedId,
  current,
  update,
  pendingRename,
  visible,
  setVisible,
  providerConfig,
  updateProviderConfig,
}: RenderProviderConnectionOptions) {
  return (
    <div className="grid min-w-0 gap-4 md:grid-cols-2">
      <div className="min-w-0 space-y-1.5">
        <TextField label={savedId ? '提供商 ID' : '提供商 ID（留空自动生成）'} value={current.id || ''} onChange={(id) => update({ id })} />
        {pendingRename && (
          <p className="break-all text-muted-foreground text-xs leading-relaxed">
            保存后将把 ID 从 {savedId} 重命名为 {String(current.id || '').trim()}，并保留原 API Key 与模型关联。
          </p>
        )}
      </div>
      <TextField label="名称" value={current.name || ''} onChange={(name) => update({ name })} />
      <TextField label="接口地址" value={current.base_url || ''} onChange={(base_url) => update({ base_url })} />
      <TextField label="Chat 路径" value={current.chat_path || ''} onChange={(chat_path) => update({ chat_path })} />
      <SecretField
        label={current.api_key_configured ? 'API Key（留空保留原值）' : 'API Key'}
        value={current.api_key || ''}
        onChange={(api_key) => update({ api_key })}
        visible={visible}
        setVisible={setVisible}
        placeholder={current.api_key_configured ? '已配置，输入新值可替换' : '请输入 API Key'}
      />
      <div className="min-w-0 space-y-2">
        <Label htmlFor="provider-proxy-url">网关代理（可选）</Label>
        <Input
          id="provider-proxy-url"
          type="url"
          value={String(providerConfig.proxy_url || '')}
          placeholder="http://host.docker.internal:7890"
          onChange={(event) => updateProviderConfig({ proxy_url: event.target.value })}
        />
        <p className="text-muted-foreground text-xs leading-relaxed">
          Docker 无法直连远程局域网 LLM 时，填写网关容器可访问的 HTTP / HTTPS 代理地址。
        </p>
      </div>
    </div>
  )
}

type RenderProviderModelsOptions = {
  updateModels: (models: ProviderModel[]) => void
  providerModels: ProviderModel[]
  modelInputs: React.RefObject<(HTMLInputElement | null)[]>
  showErrors: boolean
  issue: { index: number; message: string } | null
  updateModel: (index: number, patch: Partial<ProviderModel>) => void
}

function renderProviderModels({ updateModels, providerModels, modelInputs, showErrors, issue, updateModel }: RenderProviderModelsOptions) {
  return (
    <section className="space-y-4 border-t pt-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h3 className="font-semibold">模型目录</h3>
        <Button type="button" variant="outline" onClick={() => updateModels([...providerModels, { model: '', name: '' }])}>
          <Plus />
          添加模型
        </Button>
      </div>
      <p className="text-sm text-muted-foreground">第一个模型是默认模型。输出额度留空时使用 4096 tokens。</p>
      {providerModels.map((item, index) => (
        <div
          key={index}
          className="grid min-w-0 gap-3 rounded-xl border p-4 sm:grid-cols-2 xl:grid-cols-[1fr_1fr_0.7fr_0.7fr_auto] xl:items-end xl:border-0 xl:p-0"
        >
          <label className="block min-w-0 space-y-2 text-sm font-medium">
            模型 ID {index + 1}
            <Input
              ref={(node) => {
                modelInputs.current[index] = node
              }}
              placeholder="例如 deepseek-chat"
              value={item.model}
              aria-invalid={showErrors && issue?.index === index}
              aria-describedby={showErrors && issue?.index === index ? 'provider-model-error' : undefined}
              onChange={(event) => updateModel(index, { model: event.target.value })}
            />
          </label>
          <TextField label="显示名称" placeholder="默认与模型 ID 相同" value={item.name} onChange={(name) => updateModel(index, { name })} />
          <label className="block space-y-2 text-sm font-medium">
            输出额度
            <Input
              type="number"
              min={1}
              step={1}
              inputMode="numeric"
              aria-label={'模型输出额度 ' + (index + 1)}
              placeholder="4096"
              value={item.max_tokens ?? ''}
              onChange={(event) => updateModel(index, { max_tokens: positiveInteger(event.target.value) })}
            />
          </label>
          <label className="block space-y-2 text-sm font-medium">
            上下文长度
            <Input
              type="number"
              min={1}
              step={1}
              inputMode="numeric"
              aria-label={'模型上下文长度 ' + (index + 1)}
              placeholder="32768"
              value={item.context_length ?? ''}
              onChange={(event) => updateModel(index, { context_length: positiveInteger(event.target.value) })}
            />
          </label>
          <Button
            type="button"
            className="justify-self-end sm:col-span-2 xl:col-span-1"
            aria-label={'删除模型 ' + (index + 1)}
            variant="ghost"
            size="icon"
            disabled={providerModels.length <= 1}
            onClick={() => updateModels(providerModels.filter((_, itemIndex) => itemIndex !== index))}
          >
            <Trash2 />
          </Button>
          {showErrors && issue?.index === index && (
            <p id="provider-model-error" role="alert" className="col-span-full text-sm text-destructive-soft">
              {issue.message}
            </p>
          )}
        </div>
      ))}
      <p className="text-xs leading-5 text-muted-foreground">输出额度用于请求的 max_tokens。上下文长度用于调用统计，实际窗口由上游模型服务决定。</p>
    </section>
  )
}

function CertificateCheck({ enabled, update }: { enabled: boolean; update: (patch: Record<string, unknown>) => void }) {
  return (
    <div className="flex items-center justify-between gap-3 rounded-xl bg-muted/40 p-4">
      <div>
        <Label htmlFor="provider-tls-verify" className="text-sm font-medium">
          验证 HTTPS 证书
        </Label>
        <p className="text-muted-foreground mt-1 text-xs">仅影响 HTTPS LLM 地址；HTTP 地址不受影响。</p>
      </div>
      <Switch id="provider-tls-verify" checked={enabled} onCheckedChange={(tls_verify) => update({ tls_verify })} />
    </div>
  )
}
