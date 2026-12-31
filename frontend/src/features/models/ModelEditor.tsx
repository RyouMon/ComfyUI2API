import { useMemo, useState } from 'react'
import { Copy, Film, Image, Plus, Scaling, ArrowRight } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { toast } from 'sonner'
import { EditButton, EmptyList, MissingItem, SettingsHeading, SettingsSearch } from '@/components/layout/SettingsLayout'
import type { Editor } from '@/lib/settings-route'
import { isVideoUpscaleModel } from '@/lib/generation-input'
import { currentStrategy } from '@/lib/upscale'
import { createId } from '@/lib/ids'
import { cn } from '@/lib/utils'
import { Switch } from '@/components/ui/switch'
import { ModelForm } from './ModelForm'
import { type ModelProps, newModel, newUpscaleWorkflow } from './model-defaults'
import { listDrafts, newDraftId, type DraftEntry, formatDraftTime, saveDraft, clone, readDraft } from './drafts'

function defaultOutput(model: any) {
  return model.config_json?.generation?.defaults?.resolution || model.capabilities?.defaults?.resolution || '自动'
}

function modelSummary(model: any, upscale: boolean, instances: any[]) {
  if (upscale) return currentStrategy(model.config_json)?.label || '自定义'
  return instances.find((item) => item.id === (model.plans?.[0]?.backend_id || model.comfyui_instance_id))?.name || '未指定'
}

const mediaIcons = { 图片: Image, 视频: Film, 视频超分: Scaling }

function modelType(model: any): keyof typeof mediaIcons {
  if (model.config_json?.media_type === 'image') return '图片'
  return isVideoUpscaleModel(model) ? '视频超分' : '视频'
}

function ModelCheck({
  label,
  checked,
  partial,
  disabled,
  onChange,
}: {
  label: string
  checked: boolean
  partial?: boolean
  disabled: boolean
  onChange: () => void
}) {
  return (
    <label className="inline-flex size-10 shrink-0 cursor-pointer items-center justify-center rounded-lg hover:bg-muted">
      <input
        type="checkbox"
        ref={(input) => {
          if (input) input.indeterminate = Boolean(partial)
        }}
        aria-label={label}
        checked={checked}
        disabled={disabled}
        onChange={onChange}
        className="size-4 accent-primary"
      />
    </label>
  )
}

export function ModelEditor(props: ModelProps & { upscale?: boolean }) {
  const { data, navigation, save, onRefresh, upscale = false } = props
  const { editor, onOpen } = navigation
  const [search, setSearch] = useState('')
  const [filter, setFilter] = useState('全部')
  const [selectedIds, setSelectedIds] = useState<string[]>([])
  const [bulkSaving, setBulkSaving] = useState(false)
  const [temporary, setTemporary] = useState<{ id: string; model: any; error: string }>()
  const drafts = useMemo(() => (editor ? [] : listDrafts()), [editor, data.videoModels])
  const instances = data.comfyuiInstances || []

  if (editor) {
    return openModelForm(props, editor, temporary, instances)
  }

  const { rows, draftsById, allSelected, selected, selectable, visible, query } = filterModels({ drafts, data, search, filter, selectedIds, upscale })
  const saved = data.videoModels.filter((item) => isVideoUpscaleModel(item) === upscale)
  const hasComfy = instances.some((item) => item.enabled && item.kind !== 'tela')
  const reset = () => {
    setSearch('')
    setFilter('全部')
    setSelectedIds([])
  }

  const { selectPresetModel, createFrom } = modelCreation({ rows, drafts, setTemporary, onOpen, instances, data })
  const createWorkflow = () => createFrom(newUpscaleWorkflow(instances), 'video-upscale')

  const updateEnabled = async (ids: string[], enabled: boolean, bulk = false) => {
    if (!ids.length || bulkSaving) return
    setBulkSaving(true)
    const failed: string[] = []
    try {
      for (const id of ids) {
        const ok = await save('/admin/generation-models', 'PATCH', { enabled }, id, { refresh: false, silent: bulk })
        if (!ok) {
          failed.push(id)
          continue
        }
        // A later draft restore must not silently reverse this status change.
        syncDraftStatus(draftsById, id, enabled)
      }
      if (bulk) {
        setSelectedIds(failed)
        if (failed.length) toast.error(failed.length + ' 个模型更新失败，已保留选中项')
        else toast.success('已' + (enabled ? '启用 ' : '停用 ') + ids.length + ' 个模型')
      }
      await onRefresh()
    } finally {
      setBulkSaving(false)
    }
  }

  const columns =
    'grid grid-cols-[2.5rem_minmax(0,1fr)_auto] items-center sm:grid-cols-[2.5rem_minmax(0,1fr)_6.5rem_7rem_7.5rem] xl:grid-cols-[2.5rem_minmax(0,1.6fr)_7rem_minmax(0,1fr)_7.5rem_8rem]'
  return (
    <div className="space-y-6">
      {upscale ? (
        <SettingsHeading title="ComfyUI 超分工作流" description="处理已有视频可用独立工作流。生成时超分请在 ComfyUI 画布中配置节点和模型。">
          {rows.length > 0 && hasComfy && (
            <WorkflowActions preset={data.modelPresets?.[0]} onCreate={selectPresetModel} onCustom={createWorkflow} disabled={bulkSaving} />
          )}
        </SettingsHeading>
      ) : (
        <SettingsHeading title="生成模型" description={saved.length + ' 个模型，已启用 ' + saved.filter((item) => item.enabled).length + ' 个。图片与视频共用任务队列。'}>
          <Button disabled={bulkSaving} data-focus-key="new" onClick={() => onOpen('new', newDraftId + createId())}>
            <Plus />新增模型
          </Button>
        </SettingsHeading>
      )}
      {upscale && (!rows.length || !hasComfy) && (
        <UpscaleSetup connected={hasComfy} preset={data.modelPresets?.[0]}
          onCreate={selectPresetModel} onCustom={createWorkflow} onConnect={() => props.onNavigate('instances')} />
      )}
      {(!upscale || rows.length > 0) && <div className="space-y-4">
        {upscale ? (
          rows.length > 1 && <SettingsSearch label="搜索工作流名称或 ID" value={search}
            onChange={(value) => { setSearch(value); setSelectedIds([]) }} className="sm:max-w-[20rem]" />
        ) : renderModelFilters({ filter, setFilter, setSelectedIds, search, setSearch })}
        {renderModelList({
          columns,
          allSelected,
          selected,
          bulkSaving,
          selectable,
          setSelectedIds,
          updateEnabled,
          visible,
          draftsById,
          instances,
          createFrom,
          onOpen,
          query,
          filter,
          reset,
          upscale,
        })}
      </div>}
    </div>
  )
}

type WorkflowActionsProps = {
  preset?: { label: string }
  onCreate: (preset: any) => void
  onCustom: () => void
  disabled?: boolean
}

function WorkflowActions({ preset, onCreate, onCustom, disabled }: WorkflowActionsProps) {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Button variant="outline" disabled={disabled} onClick={onCustom}>自定义工作流</Button>
      {preset && <Button disabled={disabled} data-focus-key="new" onClick={() => onCreate(preset)}><Plus />使用内置模板</Button>}
    </div>
  )
}

function UpscaleSetup({ connected, onConnect, ...actions }: WorkflowActionsProps & { connected: boolean; onConnect: () => void }) {
  return (
    <section className="flex items-start gap-4 rounded-xl border bg-card p-5 sm:gap-6 sm:p-7">
      <Scaling className="mt-1 size-6 shrink-0 text-muted-foreground" aria-hidden />
      <div className="min-w-0 flex-1 space-y-3">
        <h3 className="text-base font-semibold">{connected ? '添加独立超分工作流' : '先启用 ComfyUI 后端'}</h3>
        <p className="max-w-xl text-sm leading-6 text-muted-foreground">
          {connected ? '在 ComfyUI 画布中配置超分模型和视频输入，导出 API 格式的工作流后导入。也可使用内置 Open-H3-Regenerate-2K 模板，需先安装对应节点和权重。'
            : '独立工作流需要可用的 ComfyUI 后端。使用 Tela 的模型请在生成模型中配置原生超分。'}
        </p>
        {connected ? <WorkflowActions {...actions} /> :
          <Button variant="outline" onClick={onConnect}>管理生成后端<ArrowRight /></Button>}
      </div>
    </section>
  )
}

type RenderModelListOptions = {
  upscale: boolean
  columns: string
  allSelected: boolean
  selected: string[]
  bulkSaving: boolean
  selectable: string[]
  setSelectedIds: React.Dispatch<React.SetStateAction<string[]>>
  updateEnabled: (ids: string[], enabled: boolean, bulk?: boolean) => Promise<void>
  visible: { model: any; id: string; local: boolean }[]
  draftsById: Map<string, DraftEntry>
  instances: any[]
  createFrom: (model: any, baseId: string) => void
  onOpen: (mode: Editor['mode'], id?: string) => void
  query: string
  filter: string
  reset: () => void
}

type RenderModelFiltersOptions = {
  filter: string
  setFilter: React.Dispatch<React.SetStateAction<string>>
  setSelectedIds: React.Dispatch<React.SetStateAction<string[]>>
  search: string
  setSearch: React.Dispatch<React.SetStateAction<string>>
}

function renderModelFilters({ filter, setFilter, setSelectedIds, search, setSearch }: RenderModelFiltersOptions) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div role="group" aria-label="按媒体类型筛选" className="flex max-w-full items-center gap-0.5 rounded-lg bg-muted p-1">
        {['全部', '图片', '视频'].map((type) => (
          <button
            key={type}
            type="button"
            aria-pressed={filter === type}
            className={cn(
              'rounded-md px-3 py-2 text-sm font-medium text-muted-foreground transition-colors hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring',
              filter === type && 'bg-background text-foreground shadow-sm',
            )}
            onClick={() => {
              setFilter(type)
              setSelectedIds([])
            }}
          >
            {type}
          </button>
        ))}
      </div>
      <SettingsSearch
        label="搜索名称或模型 ID"
        value={search}
        onChange={(value) => {
          setSearch(value)
          setSelectedIds([])
        }}
        className="sm:max-w-[17rem]"
      />
    </div>
  )
}

function renderModelList({
  columns,
  allSelected,
  selected,
  bulkSaving,
  selectable,
  setSelectedIds,
  updateEnabled,
  visible,
  draftsById,
  instances,
  createFrom,
  onOpen,
  query,
  filter,
  reset,
  upscale,
}: RenderModelListOptions) {
  return (
    <div className="divide-y rounded-xl border bg-card">
      {renderSelectionActions({ columns, allSelected, selected, bulkSaving, selectable, setSelectedIds, updateEnabled, upscale })}
      {visible.map(({ model, id, local }) => {
        const draft = draftsById.get(id)
        const type = modelType(model)
        const Icon = mediaIcons[type]
        const name = model.name || '新模型草稿'
        const typeLabel = (
          <span className="inline-flex items-center gap-1.5 text-muted-foreground">
            <Icon className="size-4" />
            {upscale ? defaultOutput(model) : type}
          </span>
        )
        const status = local ? (
          <span className="text-xs text-warning">未发布</span>
        ) : (
          <label className="inline-flex min-h-9 cursor-pointer items-center gap-2 text-xs">
            <Switch
              disabled={bulkSaving}
              aria-label={'启用 ' + name}
              checked={model.enabled !== false}
              onCheckedChange={(enabled) => void updateEnabled([id], enabled)}
            />
            <span className={model.enabled === false ? 'text-muted-foreground' : 'text-success'}>
              {model.enabled === false ? '已停用' : '已启用'}
            </span>
          </label>
        )
        return (
          <div
            key={id}
            className={cn(columns, 'px-1 py-3 text-sm last:rounded-b-xl hover:bg-muted/25 sm:px-3 sm:py-4', selected.includes(id) && 'bg-muted/50')}
          >
            {local ? (
              <span />
            ) : (
              <ModelCheck
                label={(upscale ? '选择工作流 ' : '选择模型 ') + name}
                checked={selected.includes(id)}
                disabled={bulkSaving}
                onChange={() => setSelectedIds(selected.includes(id) ? selected.filter((item) => item !== id) : [...selected, id])}
              />
            )}
            <div className="min-w-0 space-y-1 pl-2 pr-3">
              <p className="font-medium [overflow-wrap:anywhere]">{name}</p>
              <p className="break-all text-xs leading-5 text-muted-foreground">{model.id || '尚未填写 ID'}</p>
              {draft && <p className="text-xs text-warning">草稿 · {formatDraftTime(draft.savedAt)}</p>}
            </div>
            <div className="col-start-2 row-start-2 flex items-center pl-2 text-xs sm:col-start-auto sm:row-start-auto sm:pl-0 sm:text-sm">
              {typeLabel}
            </div>
            <span className="hidden pr-4 text-sm text-muted-foreground [overflow-wrap:anywhere] xl:block">
              {modelSummary(model, upscale, instances)}
            </span>
            <div className="col-start-3 row-start-2 justify-self-end pr-3 sm:col-start-auto sm:row-start-auto sm:justify-self-start sm:pr-0">
              {status}
            </div>
            {renderRowActions({ bulkSaving, name, createFrom, model, id, onOpen, local })}
          </div>
        )
      })}
      {!visible.length && (
        <EmptyList filtered={!!query || filter !== '全部'} onReset={reset}>
          {upscale ? '没有匹配的超分工作流。' : '还没有模型。新增模型后，可选择 Tela 权重或导入 ComfyUI 工作流。'}
        </EmptyList>
      )}
    </div>
  )
}

type ModelCreationOptions = {
  rows: { model: any; id: string; local: boolean }[]
  drafts: DraftEntry[]
  setTemporary: React.Dispatch<React.SetStateAction<{ id: string; model: any; error: string } | undefined>>
  onOpen: (mode: Editor['mode'], id?: string) => void
  instances: any[]
  data: { videoModels: any[]; modelPresets?: any[]; modelGuides: any[]; comfyuiInstances: any[] }
}

type RenderRowActionsOptions = {
  bulkSaving: boolean
  name: any
  createFrom: (model: any, baseId: string) => void
  model: any
  id: string
  onOpen: (mode: Editor['mode'], id?: string) => void
  local: boolean
}

function renderRowActions({ bulkSaving, name, createFrom, model, id, onOpen, local }: RenderRowActionsOptions) {
  return (
    <div className="col-start-3 row-start-1 flex items-center justify-end gap-1 pr-1 sm:col-start-auto sm:row-start-auto">
      <Button
        type="button"
        variant="ghost"
        size="icon"
        disabled={bulkSaving}
        aria-label={(isVideoUpscaleModel(model) ? '复制工作流 ' : '复制模型 ') + name}
        title={isVideoUpscaleModel(model) ? '复制为新工作流' : '复制为新模型'}
        onClick={() => createFrom({ ...model, name: name + ' 副本', enabled: false }, (model.id || 'model') + '-copy')}
      >
        <Copy />
      </Button>
      <EditButton id={id} name={name} disabled={bulkSaving} onClick={() => onOpen(local ? 'draft' : 'edit', id)} />
    </div>
  )
}

type RenderSelectionActionsOptions = {
  upscale: boolean
  columns: string
  allSelected: boolean
  selected: string[]
  bulkSaving: boolean
  selectable: string[]
  setSelectedIds: React.Dispatch<React.SetStateAction<string[]>>
  updateEnabled: (ids: string[], enabled: boolean, bulk?: boolean) => Promise<void>
}

function renderSelectionActions({
  columns,
  allSelected,
  selected,
  bulkSaving,
  selectable,
  setSelectedIds,
  updateEnabled,
  upscale,
}: RenderSelectionActionsOptions) {
  return (
    <div className={cn(columns, 'sticky top-0 z-10 min-h-12 rounded-t-xl bg-card px-1 py-1 text-xs font-medium text-muted-foreground sm:px-3')}>
      <ModelCheck
        label={upscale ? '全选当前列表中的工作流' : '全选当前列表中的模型'}
        checked={allSelected}
        partial={!allSelected && selected.length > 0}
        disabled={bulkSaving || !selectable.length}
        onChange={() => setSelectedIds(allSelected ? [] : selectable)}
      />
      {selected.length ? (
        <div className="col-start-2 -col-end-1 flex flex-wrap items-center gap-2">
          <span role="status" className="mr-1 text-foreground">
            已选 {selected.length} 个
          </span>
          <Button type="button" size="sm" variant="outline" disabled={bulkSaving} onClick={() => void updateEnabled(selected, true, true)}>
            批量启用
          </Button>
          <Button type="button" size="sm" variant="outline" disabled={bulkSaving} onClick={() => void updateEnabled(selected, false, true)}>
            批量停用
          </Button>
        </div>
      ) : (
        <>
          <span className="pl-2">{upscale ? '工作流名称 / ID' : '模型名称 / ID'}</span>
          <span className="hidden sm:block">{upscale ? '默认输出' : '类型'}</span>
          <span className="hidden xl:block">{upscale ? '默认处理方式' : '生成后端'}</span>
          <span className="hidden sm:block">启用状态</span>
          <span className="pr-3 text-right">操作</span>
        </>
      )}
    </div>
  )
}

function modelCreation({ rows, drafts, setTemporary, onOpen, instances, data }: ModelCreationOptions) {
  const createFrom = (model: any, baseId: string) => {
    const usedIds = new Set([...data.videoModels.map((model: any) => model.id), ...rows.map((row) => row.model.id), ...drafts.map((entry) => entry.model.id)])
    let id = baseId
    let suffix = 2
    while (usedIds.has(id)) {
      id = baseId + '-' + suffix
      suffix += 1
    }
    const next = { ...model, id }
    const key = newDraftId + createId()
    const result = saveDraft(key, next)
    setTemporary(result.error ? { id: key, model: next, error: result.error } : undefined)
    onOpen('draft', key)
  }

  const selectPresetModel = (preset: any) => {
    if (!preset?.model) return
    const baseId = String(preset.model.id || 'minimax-h3-upscale-2k')
    const next = clone(preset.model)
    const enabledInstances = instances.filter((item: any) => item.enabled && item.kind !== 'tela')
    next.comfyui_instance_id = enabledInstances.length === 1 ? enabledInstances[0].id : ''
    const enabledGuides = (data.modelGuides || []).filter((guide: any) => guide.enabled)
    const preferredGuide =
      enabledGuides.find((guide: any) => guide.id === 'open-h3-regenerate-2k') ||
      enabledGuides.find((guide: any) => guide.id === next.config_json?.guide_id) ||
      enabledGuides.find((guide: any) => guide.id === 'minimax-h3') ||
      enabledGuides[0]
    if (preferredGuide) next.config_json = { ...(next.config_json || {}), guide_id: preferredGuide.id }
    next.workflows_json = next.workflows
    createFrom(next, baseId)
  }
  return { selectPresetModel, createFrom }
}

type FilterModelsOptions = {
  upscale: boolean
  drafts: DraftEntry[]
  data: { videoModels: any[]; modelPresets?: any[]; modelGuides: any[]; comfyuiInstances: any[] }
  search: string
  filter: string
  selectedIds: string[]
}

function filterModels({ drafts, data, search, filter, selectedIds, upscale }: FilterModelsOptions) {
  const draftsById = new Map(drafts.map((entry) => [entry.id, entry]))
  const serverIds = new Set(data.videoModels.map((model) => model.id))
  const rows = [
    ...drafts.filter((entry) => !serverIds.has(entry.id)).map((entry) => ({ model: entry.model, id: entry.id, local: true })),
    ...data.videoModels.map((model) => ({ model, id: model.id as string, local: false })),
  ]
  const scopedRows = rows.filter(({ model }) => isVideoUpscaleModel(model) === upscale)
  const query = search.trim().toLowerCase()
  const visible = scopedRows.filter(
    ({ model }) => (filter === '全部' || filter === modelType(model)) && [model.name, model.id].join(' ').toLowerCase().includes(query),
  )
  const selectable = visible.filter((row) => !row.local).map((row) => row.id)
  const selected = selectable.filter((id) => selectedIds.includes(id))
  const allSelected = selectable.length > 0 && selected.length === selectable.length
  return { rows: scopedRows, draftsById, allSelected, selected, selectable, visible, query }
}

function syncDraftStatus(draftsById: Map<string, DraftEntry>, id: string, enabled: boolean) {
  const draft = draftsById.get(id)
  if (draft) {
    const result = saveDraft(id, { ...draft.model, enabled }, id, draft.rawConfigText)
    if (result.error) toast.error('已更新模型状态，但未能同步本地草稿')
  }
}

function createBlank(upscale: boolean | undefined, instances: any[]) {
  return upscale ? newUpscaleWorkflow(instances) : newModel(instances)
}

function openModelForm(props: ModelProps & { upscale?: boolean }, editor: Editor, temporary: { id: string; model: any; error: string } | undefined, instances: any[]) {
  const {
    data,
    navigation: { onBack },
  } = props
  const id = editor.id || newDraftId
  if (editor.mode === 'new' && !id.startsWith(newDraftId)) return <MissingItem onBack={onBack} />
  const draft = readDraft(id)
  const source = editor.mode === 'edit' ? data.videoModels.find((item) => item.id === id) : undefined
  const fallback = temporary?.id === id ? temporary : undefined
  const initialModel = draft?.model || fallback?.model || source || (editor.mode === 'new' ? createBlank(props.upscale, instances) : undefined)
  if (!initialModel || (editor.mode === 'edit' && !source)) return <MissingItem onBack={onBack} />
  if (props.upscale && !isVideoUpscaleModel(initialModel)) return <MissingItem onBack={onBack} />
  return (
    <ModelForm
      key={editor.mode + ':' + id}
      {...props}
      draftId={id}
      sourceModel={source}
      initialDraft={draft}
      initialError={fallback?.error}
      initialModel={initialModel}
    />
  )
}
