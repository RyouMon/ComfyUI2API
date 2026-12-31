import { AdminSelect } from '@/components/ui/admin-select'
import { useLayoutEffect, useRef, useState } from 'react'
import { Check, Plus, Trash2, Upload, WandSparkles } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { EditorHeader } from '@/components/layout/SettingsLayout'
import type { Page, RemoveFunction, SaveFunction } from '@/lib/settings-route'
import { buildModelSavePayload } from '@/lib/model-editor-config'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { Switch } from '@/components/ui/switch'
import { type ConfirmOptions, useConfirm } from '@/components/ui/confirm-dialog'
import { type ModelProps, emptyWorkflow, imageGeneration, selectBackend, telaDefaults } from './model-defaults'
import { TelaPlanEditor, VideoModes } from './TelaPlanEditor'
import { type DraftRecord, serializeConfig, formatDraftTime, removeDraft, saveDraft } from './drafts'
import { infer } from './bindings'

const fieldClass = 'h-10 w-full min-w-0 rounded-lg border bg-background px-3 text-base md:text-sm'

const videoFields = [
  'prompt',
  'video_1',
  'input_video',
  'video_2',
  'video_3',
  'image_1',
  'audio_1',
  'seed',
  'duration',
  'seconds',
  'ratio',
  'resolution',
  'width',
  'height',
  'mode',
  'media_state',
  'reference_order',
  'filename_prefix',
  'keyframe_role',
  'ref_image_size',
  'generate_audio',
  'sampling_profile',
]

const imageFields = ['prompt', 'negative_prompt', 'seed', 'images', 'image_count', 'n', 'width', 'height', 'ratio', 'resolution', 'filename_prefix']

const videoResolutionChoices = ['360P', '480P', '720P', '1080P', '2K', 'custom']

const defaultVideoResolutions = ['360P', '416P', '480P', '540P', '640P', '720P', '768P', '832P', '928P', '1024P', '1080P', 'custom']

const videoUpscaleGeneration = {
  modes: ['reference'],
  ratios: ['auto', '16:9', '9:16', '4:3', '3:4', '1:1', '2:3', '3:2', '21:9'],
  resolutions: ['1080P', '2K', 'custom'],
  duration: { min: 1, max: 6, step: 1 },
  max_images: 0,
  max_videos: 1,
  max_audios: 0,
  defaults: { mode: 'reference', ratio: 'auto', resolution: '2K', duration: 5 },
}

function Field({ label, children }: any) {
  return (
    <div className="flex min-w-0 flex-col gap-2 text-sm">
      <span className="font-medium">{label}</span>
      {children}
    </div>
  )
}

function parseConfig(text: string) {
  const config = JSON.parse(text)
  if (!config || typeof config !== 'object' || Array.isArray(config)) throw new Error('请填写 JSON 对象')
  for (const key of ['resolutions', 'modes']) {
    const list = config.generation?.[key]
    if (list != null && !Array.isArray(list)) throw new Error('generation.' + key + ' 需要填写数组')
  }
  return config
}

export function ModelForm({
  data,
  navigation,
  save,
  remove,
  onNavigate,
  draftId,
  sourceModel,
  initialModel,
  initialDraft,
  initialError,
}: ModelProps & {
  draftId: string
  sourceModel?: any
  initialModel: any
  initialDraft: DraftRecord | null
  initialError?: string
}) {
  const { confirm, dialog: confirmDialog } = useConfirm()
  const { onBack, onDone, onDirtyChange } = navigation
  const draft = useModelDraft(initialModel, initialDraft, initialError)
  const { current, tabs, tab, setTab, error, setError, saving, draftSavedAt, rawConfigText, draftError } = draft
  const editingExisting = Boolean(sourceModel)
  const config = current.config_json || {}
  const image = config.media_type === 'image'
  const isVideoUpscale = !image && config.role === 'video_upscale'
  const instances = data.comfyuiInstances || []
  const workflows = current.workflows || current.workflows_json || []
  const dirty = draftError ? true : draftSavedAt ? 'draft' : false
  useLayoutEffect(() => onDirtyChange(dirty), [dirty, onDirtyChange])

  const { update, updateAdvancedConfigText } = modelDraftActions({
    ...draft,
    draftId,
    sourceModel,
  })

  const { showSection, changeTab } = modelTabActions(tabs, setTab, rawConfigText, setError)

  const setConfig = (patch: any) => update({ config_json: { ...config, ...patch } })
  const setGeneration = (patch: any) => setConfig({ generation: changeGeneration(config.generation, patch, image) })
  const { updateWorkflow, parse } = workflowActions(workflows, update, setError)

  const { submit, deleteModel, clearDraft } = modelActions({
    ...draft,
    showSection,
    sourceModel,
    data,
    workflows,
    save,
    editingExisting,
    draftId,
    onDone,
    confirm,
    remove,
  })

  const status = draftSavedAt && (
    <>
      <Check className="size-3.5 text-success" />
      本地草稿 · {formatDraftTime(draftSavedAt)}
    </>
  )
  return (
    <>
      <Tabs ref={tabs} value={tab} onValueChange={changeTab} className="gap-6">
        {renderFormHeading({ editingExisting, sourceModel, onBack, saving, submit, status, draftError, error })}
        {renderModelTabs({
          saving,
          current,
          update,
          editingExisting,
          image,
          setConfig,
          config,
          data,
          onNavigate,
          instances,
          dirty,
          deleteModel,
          clearDraft,
          isVideoUpscale,
          setGeneration,
          workflows,
          tab,
          updateWorkflow,
          parse,
          rawConfigText,
          updateAdvancedConfigText,
          setError,
        })}
      </Tabs>
      {confirmDialog}
    </>
  )
}

type ModelActionsOptions = {
  saving: boolean
  showSection: (next: string) => void
  setError: React.Dispatch<React.SetStateAction<string>>
  rawConfigText: string
  current: any
  sourceModel: any
  data: { videoModels: any[]; modelPresets?: any[]; modelGuides: any[]; comfyuiInstances: any[] }
  workflows: any
  setSaving: React.Dispatch<React.SetStateAction<boolean>>
  save: SaveFunction
  editingExisting: boolean
  draftId: string
  onDone: () => void
  confirm: (next: ConfirmOptions) => Promise<boolean>
  setDraftSavedAt: React.Dispatch<React.SetStateAction<string | undefined>>
  setDraftError: React.Dispatch<React.SetStateAction<string>>
  setValue: React.Dispatch<any>
  setRawConfigText: React.Dispatch<React.SetStateAction<string>>
  remove: RemoveFunction
}

type RenderFormHeadingOptions = {
  editingExisting: boolean
  sourceModel: any
  onBack: () => void
  saving: boolean
  submit: () => Promise<void>
  status: '' | React.JSX.Element | undefined
  draftError: string
  error: string
}

function renderFormHeading({ editingExisting, sourceModel, onBack, saving, submit, status, draftError, error }: RenderFormHeadingOptions) {
  return (
    <EditorHeader
      title={editingExisting ? '编辑模型 · ' + sourceModel.name : '新增生成模型'}
      onBack={onBack}
      saving={saving}
      saveLabel="保存模型"
      onSave={() => void submit()}
      status={status}
    >
      <TabsList aria-label="模型配置" className="grid h-10 w-full grid-cols-4 sm:inline-flex sm:w-fit">
        <TabsTrigger className="px-1 sm:px-4" value="basic">
          基本信息
        </TabsTrigger>
        <TabsTrigger className="px-1 sm:px-4" value="capabilities">
          生成能力
        </TabsTrigger>
        <TabsTrigger className="px-1 sm:px-4" value="workflows">
          执行方案
        </TabsTrigger>
        <TabsTrigger className="px-1 sm:px-4" value="advanced">
          高级配置
        </TabsTrigger>
      </TabsList>
      {(draftError || error) && (
        <p role="alert" className="break-words text-sm text-destructive-soft">
          {error || draftError}
        </p>
      )}
    </EditorHeader>
  )
}

type RenderModelTabsOptions = {
  saving: boolean
  current: any
  update: (patch: any) => void
  editingExisting: boolean
  image: boolean
  setConfig: (patch: any) => void
  config: any
  data: { videoModels: any[]; modelPresets?: any[]; modelGuides: any[]; comfyuiInstances: any[] }
  onNavigate: (page: Page) => void
  instances: any[]
  dirty: string | boolean
  deleteModel: () => Promise<void>
  clearDraft: () => Promise<void>
  isVideoUpscale: boolean
  setGeneration: (patch: any) => void
  workflows: any
  tab: string
  updateWorkflow: (index: number, patch: any) => void
  parse: (index: number, text?: string) => void
  rawConfigText: string
  updateAdvancedConfigText: (text: string) => void
  setError: React.Dispatch<React.SetStateAction<string>>
}

function renderModelTabs({
  saving,
  current,
  update,
  editingExisting,
  image,
  setConfig,
  config,
  data,
  onNavigate,
  instances,
  dirty,
  deleteModel,
  clearDraft,
  isVideoUpscale,
  setGeneration,
  workflows,
  tab,
  updateWorkflow,
  parse,
  rawConfigText,
  updateAdvancedConfigText,
  setError,
}: RenderModelTabsOptions) {
  return (
    <fieldset disabled={saving} className="min-w-0">
      {renderBasicModel({
        current,
        update,
        editingExisting,
        image,
        setConfig,
        config,
        data,
        onNavigate,
        instances,
        dirty,
        deleteModel,
        clearDraft,
      })}
      {renderModelCapabilities({ image, isVideoUpscale, setConfig, config, update, setGeneration, tela: Boolean(current.plans?.length) })}
      {current.plans?.[0] ? (
        <TabsContent value="workflows">
          <TelaPlanEditor plan={current.plans[0]} image={image} modes={config.generation?.modes}
            onChange={(plan) => update({ plans: [plan] })} />
        </TabsContent>
      ) : renderModelWorkflows({ update, workflows, tab, image, config, updateWorkflow,
        instances: instances.filter((item: any) => item.kind !== 'tela'), parse })}
      {renderAdvancedModel({ rawConfigText, updateAdvancedConfigText, setError, dirty, clearDraft })}
    </fieldset>
  )
}

function modelActions({
  saving,
  showSection,
  setError,
  rawConfigText,
  current,
  sourceModel,
  data,
  workflows,
  setSaving,
  save,
  editingExisting,
  draftId,
  onDone,
  confirm,
  setDraftSavedAt,
  setDraftError,
  setValue,
  setRawConfigText,
  remove,
}: ModelActionsOptions) {
  const submit = async () => {
    if (saving) return
    const invalid = (message: string, section = 'basic') => {
      showSection(section)
      setError(message)
    }
    try {
      parseConfig(rawConfigText)
    } catch {
      return invalid('高级能力配置格式有误，请检查 JSON 和生成参数。', 'advanced')
    }
    let payload: ReturnType<typeof buildModelSavePayload>
    try {
      payload = buildModelSavePayload(current, sourceModel, data.videoModels)
    } catch (cause) {
      return invalid(cause instanceof Error ? cause.message : '模型配置无效')
    }
    if (!current.plans?.length && workflows.some((workflow: any) => !workflow.api_json?.trim() && !workflow.path && !workflow.api_json_configured)) {
      return invalid('请为每个工作流导入或粘贴 ComfyUI 导出的 API JSON。', 'workflows')
    }
    setError('')
    setSaving(true)
    try {
      const ok = await save('/admin/generation-models', editingExisting ? 'PATCH' : 'POST', payload, sourceModel?.id)
      if (ok) {
        removeDraft(draftId)
        onDone()
      }
    } finally {
      setSaving(false)
    }
  }

  const clearDraft = async () => {
    if (
      !(await confirm({
        title: '清除本地草稿？',
        description: editingExisting ? '恢复最近保存到服务的配置，当前修改将丢失。' : '此草稿尚未保存到服务，清除后无法恢复。',
        confirmLabel: '清除草稿',
        destructive: true,
      }))
    )
      return
    removeDraft(draftId)
    if (!sourceModel) {
      onDone()
      return
    }
    setDraftSavedAt(undefined)
    setDraftError('')
    setValue(sourceModel)
    setRawConfigText(serializeConfig(sourceModel.config_json))
    setError('')
  }

  const deleteModel = async () => {
    if (!sourceModel) return
    setSaving(true)
    try {
      if (await remove('/admin/generation-models', sourceModel.id, sourceModel.name)) {
        removeDraft(draftId)
        onDone()
      }
    } finally {
      setSaving(false)
    }
  }
  return { submit, deleteModel, clearDraft }
}

function workflowActions(workflows: any, update: (patch: any) => void, setError: React.Dispatch<React.SetStateAction<string>>) {
  const updateWorkflow = (index: number, patch: any) => {
    const next = workflows.map((workflow: any, itemIndex: number) => (itemIndex === index ? { ...workflow, ...patch } : workflow))
    update({ workflows: next, workflows_json: next })
  }

  const parse = (index: number, text?: string) => {
    try {
      const graph = JSON.parse(text ?? workflows[index].api_json)
      if (!Object.keys(graph).length || Object.values<any>(graph).some((node) => !node.class_type || !node.inputs))
        throw new Error('请选择 ComfyUI 导出的 API JSON。画布 JSON 无法用于执行工作流。')
      const output = Object.keys(graph).find((key) => ['SaveImage', 'SaveVideo', 'VHS_VideoCombine'].includes(graph[key].class_type))
      updateWorkflow(index, {
        api_json: JSON.stringify(graph, null, 2),
        input_bindings: infer(graph),
        output_node_id: output || workflows[index].output_node_id,
      })
      setError('')
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'JSON 无效')
    }
  }
  return { updateWorkflow, parse }
}

function modelTabActions(
  tabs: React.RefObject<HTMLDivElement | null>,
  setTab: React.Dispatch<React.SetStateAction<string>>,
  rawConfigText: string,
  setError: React.Dispatch<React.SetStateAction<string>>,
) {
  const showSection = (next: string) => {
    tabs.current?.closest('[data-settings-scroll]')?.scrollTo({ top: 0 })
    setTab(next)
  }
  const changeTab = (next: string) => {
    if (next !== 'advanced') {
      try {
        parseConfig(rawConfigText)
      } catch {
        showSection('advanced')
        setError('高级能力配置格式有误，请修正 JSON 后再切换。')
        return
      }
    }
    setError('')
    showSection(next)
  }
  return { showSection, changeTab }
}

type ModelDraftActionsOptions = {
  draftId: string
  sourceModel: any
  setDraftSavedAt: React.Dispatch<React.SetStateAction<string | undefined>>
  setDraftError: React.Dispatch<React.SetStateAction<string>>
  current: any
  rawConfigText: string
  setValue: React.Dispatch<any>
  setRawConfigText: React.Dispatch<React.SetStateAction<string>>
  setError: React.Dispatch<React.SetStateAction<string>>
}

function modelDraftActions({
  draftId,
  sourceModel,
  setDraftSavedAt,
  setDraftError,
  current,
  rawConfigText,
  setValue,
  setRawConfigText,
  setError,
}: ModelDraftActionsOptions) {
  const storeDraft = (model: any, text: string) => {
    const result = saveDraft(draftId, model, sourceModel?.id, text)
    setDraftSavedAt(result.savedAt)
    setDraftError(result.error || '')
  }

  const update = (patch: any) => {
    const next = { ...current, ...patch, ...(patch.workflows ? { workflows_json: patch.workflows } : {}) }
    const text = patch.config_json ? serializeConfig(next.config_json) : rawConfigText
    setValue(next)
    setRawConfigText(text)
    storeDraft(next, text)
    setError('')
  }

  const updateAdvancedConfigText = (text: string) => {
    setRawConfigText(text)
    try {
      const next = { ...current, config_json: parseConfig(text) }
      setValue(next)
      storeDraft(next, text)
      setError('')
    } catch {
      storeDraft(current, text)
    }
  }
  return { update, updateAdvancedConfigText }
}

type RenderAdvancedModelOptions = {
  rawConfigText: string
  updateAdvancedConfigText: (text: string) => void
  setError: React.Dispatch<React.SetStateAction<string>>
  dirty: string | boolean
  clearDraft: () => Promise<void>
}

function renderAdvancedModel({ rawConfigText, updateAdvancedConfigText, setError, dirty, clearDraft }: RenderAdvancedModelOptions) {
  return (
    <TabsContent value="advanced" className="space-y-3">
      <h3 className="font-semibold">高级能力配置</h3>
      <p className="text-sm text-muted-foreground">直接编辑模型能力的 JSON。修改会同步到其他选项卡，保存模型后生效。</p>
      <Textarea
        aria-label="高级能力 JSON"
        rows={18}
        spellCheck={false}
        className="min-h-80 resize-y font-mono text-sm"
        value={rawConfigText}
        onChange={(event) => updateAdvancedConfigText(event.target.value)}
      />
      <Button
        variant="outline"
        type="button"
        onClick={() => {
          try {
            updateAdvancedConfigText(serializeConfig(parseConfig(rawConfigText)))
          } catch {
            setError('高级能力配置格式有误，请检查 JSON 和生成参数。')
          }
        }}
      >
        格式化 JSON
      </Button>
      {dirty && (
        <Button type="button" variant="ghost" className="ml-2" onClick={() => void clearDraft()}>
          清除草稿
        </Button>
      )}
    </TabsContent>
  )
}

type RenderModelWorkflowsOptions = {
  update: (patch: any) => void
  workflows: any
  tab: string
  image: boolean
  config: any
  updateWorkflow: (index: number, patch: any) => void
  instances: any[]
  parse: (index: number, text?: string) => void
}

function renderModelWorkflows({ update, workflows, tab, image, config, updateWorkflow, instances, parse }: RenderModelWorkflowsOptions) {
  return (
    <TabsContent value="workflows">
      <section className="min-w-0 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h3 className="font-medium">ComfyUI 工作流</h3>
          <Button variant="outline" onClick={() => update({ workflows: [...workflows, { ...emptyWorkflow(), id: 'workflow-' + Date.now() }] })}>
            <Plus className="size-4" />
            添加工作流
          </Button>
        </div>
        <p className="text-xs text-muted-foreground">直接导入 ComfyUI 导出的 API JSON。解析后从节点列表中确认输出节点和输入绑定。</p>
        {tab === 'workflows' &&
          workflows.map((workflow: any, index: number) => {
            let graph: any = {}
            try {
              const nodes = JSON.parse(workflow.api_json || '{}')
              if (nodes && typeof nodes === 'object' && Object.values(nodes).every((node) => node && typeof node === 'object')) graph = nodes
            } catch {
              /* show the editable JSON */
            }
            const bindings = workflow.input_bindings || []
            const fields = [
              ...(image ? imageFields : videoFields),
              ...Object.keys(config.parameters_schema?.properties || {}).map((key) => 'parameters.' + key),
            ]
            return (
              <div key={index} className="min-w-0 space-y-4 rounded-xl border p-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <h4 className="min-w-0 break-all text-sm font-medium">
                    {index + 1}. {workflow.name}
                  </h4>
                  {workflows.length > 1 && (
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => update({ workflows: workflows.filter((_: any, itemIndex: number) => itemIndex !== index) })}
                    >
                      移除
                    </Button>
                  )}
                </div>
                {renderWorkflowIdentity({ index, workflow, updateWorkflow, workflows, instances })}
                {renderWorkflowImport({ index, parse, graph, workflow, updateWorkflow })}
                <Field label="输出节点">
                  <AdminSelect
                    aria-label={'输出节点 ' + (index + 1)}
                    className={fieldClass}
                    value={workflow.output_node_id || ''}
                    onChange={(event) => updateWorkflow(index, { output_node_id: event.target.value })}
                  >
                    <option value="">选择保存产物的节点</option>
                    {Object.entries<any>(graph)
                      .filter(([, node]) => /Save|Combine/.test(node.class_type))
                      .map(([id, node]) => (
                        <option key={id} value={id}>
                          {id} · {node._meta?.title || node.class_type}
                        </option>
                      ))}
                  </AdminSelect>
                </Field>
                {renderBindings({ updateWorkflow, index, bindings, fields, graph })}
              </div>
            )
          })}
      </section>
    </TabsContent>
  )
}

type RenderModelCapabilitiesOptions = {
  tela: boolean
  image: boolean
  isVideoUpscale: boolean
  setConfig: (patch: any) => void
  config: any
  update: (patch: any) => void
  setGeneration: (patch: any) => void
}

type RenderBindingsOptions = { updateWorkflow: (index: number, patch: any) => void; index: number; bindings: any; fields: string[]; graph: any }

function renderBindings({ updateWorkflow, index, bindings, fields, graph }: RenderBindingsOptions) {
  return (
    <div className="min-w-0 space-y-3">
      <div className="flex items-center justify-between">
        <h4 className="text-sm font-medium">输入绑定</h4>
        <Button
          variant="ghost"
          size="sm"
          onClick={() => updateWorkflow(index, { input_bindings: [...bindings, { key: 'prompt', label: 'prompt', node_id: '', field: '' }] })}
        >
          添加绑定
        </Button>
      </div>
      {bindings.map((binding: any, bindingIndex: number) => {
        const patch = (next: any) =>
          updateWorkflow(index, {
            input_bindings: bindings.map((item: any, itemIndex: number) => (bindingIndex === itemIndex ? { ...item, ...next } : item)),
          })
        return (
          <div
            key={bindingIndex}
            className="grid min-w-0 grid-cols-1 gap-2 rounded-lg bg-muted/30 p-2 sm:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)_minmax(0,1fr)_auto]"
          >
            <AdminSelect
              aria-label={'统一字段 ' + (index + 1) + '-' + (bindingIndex + 1)}
              className={fieldClass}
              value={binding.key}
              onChange={(event) => patch({ key: event.target.value, label: event.target.value })}
            >
              {!fields.includes(binding.key) && <option>{binding.key}</option>}
              {fields.map((field) => (
                <option key={field}>{field}</option>
              ))}
            </AdminSelect>
            <AdminSelect
              aria-label={'节点 ' + (index + 1) + '-' + (bindingIndex + 1)}
              className={fieldClass}
              value={binding.node_id}
              onChange={(event) => patch({ node_id: event.target.value, field: Object.keys(graph[event.target.value]?.inputs || {})[0] || '' })}
            >
              <option value="">选择节点</option>
              {Object.entries<any>(graph).map(([id, node]) => (
                <option key={id} value={id}>
                  {id} · {node._meta?.title || node.class_type}
                </option>
              ))}
            </AdminSelect>
            <AdminSelect
              aria-label={'节点输入 ' + (index + 1) + '-' + (bindingIndex + 1)}
              className={fieldClass}
              value={binding.field}
              onChange={(event) => patch({ field: event.target.value })}
            >
              {Object.keys(graph[binding.node_id]?.inputs || {}).map((field) => (
                <option key={field}>{field}</option>
              ))}
            </AdminSelect>
            <Button
              aria-label={'删除绑定 ' + (bindingIndex + 1)}
              variant="ghost"
              size="icon"
              onClick={() => updateWorkflow(index, { input_bindings: bindings.filter((_: any, itemIndex: number) => bindingIndex !== itemIndex) })}
            >
              <Trash2 className="size-4" />
            </Button>
          </div>
        )
      })}
    </div>
  )
}

type RenderWorkflowImportOptions = {
  index: number
  parse: (index: number, text?: string) => void
  graph: any
  workflow: any
  updateWorkflow: (index: number, patch: any) => void
}

function renderWorkflowImport({ index, parse, graph, workflow, updateWorkflow }: RenderWorkflowImportOptions) {
  return (
    <>
      <div className="flex flex-wrap items-center gap-2">
        <label className="inline-flex cursor-pointer items-center gap-2 rounded-lg border px-3 py-2 text-sm hover:bg-muted focus-within:ring-2 focus-within:ring-ring">
          <Upload className="size-4" />
          导入 API JSON
          <input
            aria-label={'导入 API JSON ' + (index + 1)}
            type="file"
            accept=".json,application/json"
            className="sr-only"
            onChange={async (event) => {
              const file = event.target.files?.[0]
              if (file) parse(index, await file.text())
            }}
          />
        </label>
        <Button variant="outline" size="sm" onClick={() => parse(index)}>
          <WandSparkles className="size-4" />
          解析与建议绑定
        </Button>
        <span className="text-xs text-muted-foreground">{Object.keys(graph).length} 个节点</span>
      </div>
      <details className="min-w-0">
        <summary className="cursor-pointer text-sm text-muted-foreground">查看 / 粘贴 API JSON</summary>
        <Textarea
          aria-label={'API JSON ' + (index + 1)}
          className="mt-3 min-w-0 max-w-full resize-y font-mono text-xs"
          style={{ overflowWrap: 'anywhere' }}
          rows={8}
          value={workflow.api_json || ''}
          onChange={(event) => updateWorkflow(index, { api_json: event.target.value })}
        />
      </details>
    </>
  )
}

type RenderWorkflowIdentityOptions = {
  index: number
  workflow: any
  updateWorkflow: (index: number, patch: any) => void
  workflows: any
  instances: any[]
}

function renderWorkflowIdentity({ index, workflow, updateWorkflow, workflows, instances }: RenderWorkflowIdentityOptions) {
  return (
    <div className="grid min-w-0 gap-3 sm:grid-cols-2">
      <Field label="工作流 ID">
        <Input aria-label={'工作流 ID ' + (index + 1)} value={workflow.id} onChange={(event) => updateWorkflow(index, { id: event.target.value })} />
      </Field>
      <Field label="工作流名称">
        <Input
          aria-label={'工作流名称 ' + (index + 1)}
          value={workflow.name}
          onChange={(event) => updateWorkflow(index, { name: event.target.value })}
        />
      </Field>
      {(workflows.length > 1 || workflow.comfyui_instance_id) && (
        <Field label="执行实例">
          <AdminSelect
            aria-label={'执行实例 ' + (index + 1)}
            value={workflow.comfyui_instance_id || ''}
            onChange={(event) => updateWorkflow(index, { comfyui_instance_id: event.target.value || null })}
          >
            <option value="">使用模型默认实例</option>
            {instances.map((item: any) => (
              <option key={item.id} value={item.id} disabled={!item.enabled && item.id !== workflow.comfyui_instance_id}>
                {item.name}
                {item.enabled ? '' : '（已停用）'}
              </option>
            ))}
          </AdminSelect>
        </Field>
      )}
    </div>
  )
}

function changeGeneration(previous: any, patch: any, image: boolean) {
  const next = { ...previous, ...patch }
  if (patch.modes?.length) {
    if (next.defaults?.mode && !patch.modes.includes(next.defaults.mode)) next.defaults = { ...next.defaults, mode: patch.modes[0] }
    if (image && patch.modes.includes('reference') && !next.max_images) next.max_images = 1
  }
  return next
}

function renderModelCapabilities({ tela, image, isVideoUpscale, setConfig, config, update, setGeneration }: RenderModelCapabilitiesOptions) {
  return (
    <TabsContent value="capabilities">
      {!image && (
        <section className="space-y-5">
          <h3 className="font-semibold">视频能力</h3>
          {tela && <VideoModes modes={config.generation?.modes} onChange={(modes) => setGeneration({ modes })} />}
          <div className="grid min-w-0 gap-4 sm:grid-cols-2">
            <Field label="模型用途">
              <AdminSelect
                aria-label="模型用途"
                className={fieldClass}
                value={isVideoUpscale ? 'video_upscale' : 'video_generation'}
                onChange={(event) => {
                  const nextRole = event.target.value
                  if (nextRole === 'video_upscale') {
                    setConfig({
                      role: 'video_upscale',
                      default_context_ir: config.default_context_ir ?? false,
                      auto_chunk: config.auto_chunk ?? true,
                      chunk_duration: config.chunk_duration ?? 5,
                      chunk_overlap: config.chunk_overlap ?? 0.5,
                      max_input_duration: config.max_input_duration ?? 60,
                      ensure_audio_track: config.ensure_audio_track ?? true,
                      generation: config.generation?.resolutions?.includes('2K') ? config.generation : videoUpscaleGeneration,
                    })
                  } else {
                    const nextConfig = { ...config, role: 'video_generation' }
                    delete nextConfig.default_context_ir
                    delete nextConfig.auto_chunk
                    delete nextConfig.chunk_duration
                    delete nextConfig.chunk_overlap
                    delete nextConfig.max_input_duration
                    delete nextConfig.ensure_audio_track
                    update({ config_json: nextConfig })
                  }
                }}
              >
                <option value="video_generation">常规视频生成</option>
                {!tela && <option value="video_upscale">视频超分（2K）</option>}
              </AdminSelect>
            </Field>
            <Field label="分辨率档位">
              <div className="flex flex-wrap gap-3 pt-1">
                {videoResolutionChoices.map((tier) => {
                  const activeList: string[] =
                    Array.isArray(config.generation?.resolutions) && config.generation.resolutions.length
                      ? config.generation.resolutions
                      : isVideoUpscale
                        ? ['1080P', '2K', 'custom']
                        : defaultVideoResolutions
                  const checked = activeList.includes(tier)
                  return (
                    <label key={tier} className="flex min-h-8 cursor-pointer items-center gap-1.5 text-sm">
                      <input
                        type="checkbox"
                        className="size-4 accent-primary"
                        checked={checked}
                        onChange={(event) => {
                          const nextResolutions = event.target.checked ? [...activeList, tier] : activeList.filter((item) => item !== tier)
                          if (!nextResolutions.length) return
                          const currentDefault = config.generation?.defaults?.resolution
                          const nextDefault = currentDefault && nextResolutions.includes(currentDefault) ? currentDefault : nextResolutions[0]
                          setGeneration({
                            resolutions: nextResolutions,
                            defaults: { ...(config.generation?.defaults || {}), resolution: nextDefault },
                          })
                        }}
                      />
                      {tier === 'custom' ? '自定义' : tier}
                    </label>
                  )
                })}
              </div>
            </Field>
            {renderChunkSettings(isVideoUpscale, config, setConfig)}
          </div>
        </section>
      )}
      {image && renderImageCapabilities(config, setGeneration, tela)}
    </TabsContent>
  )
}

function renderImageCapabilities(config: any, setGeneration: (patch: any) => void, tela: boolean) {
  return (
    <section className="space-y-5">
      <h3 className="font-semibold">图片能力</h3>
      <div className="grid min-w-0 gap-4 sm:grid-cols-2">
        <Field label="生成模式">
          <div className="flex flex-wrap gap-3">
            {[
              ['text', '文本生成'],
              ['reference', '参考图生成'],
            ].map(([mode, label]) => (
              <label key={mode} className="flex min-h-9 items-center gap-2">
                <input
                  type="checkbox"
                  className="size-4 accent-primary"
                  checked={(config.generation?.modes || ['text']).includes(mode)}
                  disabled={config.generation?.modes?.length === 1 && config.generation.modes[0] === mode}
                  onChange={(event) => {
                    const modes = config.generation?.modes || ['text']
                    setGeneration({ modes: event.target.checked ? [...modes, mode] : modes.filter((item: string) => item !== mode) })
                  }}
                />
                {label}
              </label>
            ))}
          </div>
        </Field>
        <Field label="最大参考图数量">
          <Input
            aria-label="最大参考图数量"
            type="number"
            min={0}
            max={16}
            value={config.generation?.max_images ?? 0}
            onChange={(event) => setGeneration({ max_images: Number(event.target.value) })}
          />
        </Field>
        <Field label="分辨率档位（逗号分隔）">
          <Input
            aria-label="分辨率档位"
            defaultValue={(config.generation?.resolutions || ['1MP', 'custom']).join(', ')}
            onChange={(event) => {
              const resolutions = event.target.value
                .split(/[,，]/)
                .map((item) => item.trim())
                .filter(Boolean)
              setGeneration({ resolutions, defaults: { ...config.generation?.defaults, resolution: resolutions[0] } })
            }}
          />
        </Field>
        {renderDimensionLimits(config, setGeneration)}
        <Field label="最大边长">
          <Input
            aria-label="最大边长"
            type="number"
            value={config.generation?.custom_dimensions?.max ?? 4096}
            onChange={(event) => setGeneration({ custom_dimensions: { ...config.generation?.custom_dimensions, max: Number(event.target.value) } })}
          />
        </Field>
        <Field label="尺寸步长">
          <AdminSelect
            aria-label="尺寸步长"
            className={fieldClass}
            value={config.generation?.custom_dimensions?.step ?? 16}
            onChange={(event) => setGeneration({ custom_dimensions: { ...config.generation?.custom_dimensions, step: Number(event.target.value) } })}
          >
            {[8, 16, 32, 64].map((size) => (
              <option key={size} value={size}>
                {size} 像素
              </option>
            ))}
          </AdminSelect>
        </Field>
        <Field label="反向提示词">
          <Switch
            aria-label="支持反向提示词"
            disabled={tela}
            checked={Boolean(config.generation?.negative_prompt)}
            onCheckedChange={(enabled) => setGeneration({ negative_prompt: enabled })}
          />
        </Field>
        <Field label="最多输出张数">
          <Input
            aria-label="最多输出张数"
            type="number"
            min={1}
            max={16}
            value={config.generation?.max_outputs ?? 4}
            onChange={(event) => setGeneration({ max_outputs: Number(event.target.value) })}
          />
        </Field>
      </div>
    </section>
  )
}

function renderDimensionLimits(config: any, setGeneration: (patch: any) => void) {
  return (
    <>
      <Field label="最小边长">
        <Input
          aria-label="最小边长"
          type="number"
          value={config.generation?.custom_dimensions?.min ?? 512}
          onChange={(event) =>
            setGeneration({
              custom_dimensions: {
                min: Number(event.target.value),
                max: config.generation?.custom_dimensions?.max || 4096,
                step: config.generation?.custom_dimensions?.step || 16,
              },
            })
          }
        />
      </Field>
    </>
  )
}

function renderChunkSettings(isVideoUpscale: boolean, config: any, setConfig: (patch: any) => void) {
  return (
    <>
      {isVideoUpscale && (
        <>
          <Field label="最大输入总时长（秒）">
            <Input
              aria-label="最大输入总时长"
              type="number"
              min={1}
              max={600}
              step={1}
              value={config.max_input_duration ?? (config.auto_chunk !== false ? 60 : 6)}
              onChange={(event) => {
                const parsed = Math.max(1, Math.min(600, Number(event.target.value) || 60))
                setConfig({ max_input_duration: parsed })
              }}
            />
          </Field>
          {renderVideoToggles(config, setConfig)}
          {Boolean(config.auto_chunk) && (
            <>
              <Field label="单段窗口时长（秒，建议 5）">
                <Input
                  aria-label="单段窗口时长"
                  type="number"
                  min={2}
                  max={15}
                  step={0.5}
                  value={config.chunk_duration ?? 5}
                  onChange={(event) => {
                    const parsed = Math.max(2, Math.min(15, Number(event.target.value) || 5))
                    const overlap = Math.min(Number(config.chunk_overlap ?? 0.5), Math.max(0, parsed / 2 - 0.1))
                    setConfig({ chunk_duration: parsed, chunk_overlap: Number(overlap.toFixed(2)) })
                  }}
                />
              </Field>
              <Field label="相邻分片重叠时长（秒，建议 0.5）">
                <Input
                  aria-label="相邻分片重叠时长"
                  type="number"
                  min={0}
                  max={Math.max(0, Number(config.chunk_duration ?? 5) / 2 - 0.1)}
                  step={0.1}
                  value={config.chunk_overlap ?? 0.5}
                  onChange={(event) => {
                    const maxOv = Math.max(0, Number(config.chunk_duration ?? 5) / 2 - 0.1)
                    const raw = Number(event.target.value)
                    const parsed = Number.isFinite(raw) ? Math.max(0, Math.min(maxOv, raw)) : 0.5
                    setConfig({ chunk_overlap: Number(parsed.toFixed(2)) })
                  }}
                />
              </Field>
            </>
          )}
          <div className="sm:col-span-2">
            <Field label="默认保真提示词（用户留空或一键超分时自动使用）">
              <Textarea
                aria-label="默认保真提示词"
                rows={3}
                value={config.default_prompt || ''}
                placeholder="<Video 1> is the exact reference video. Faithfully upscale..."
                onChange={(event) => setConfig({ default_prompt: event.target.value })}
              />
            </Field>
          </div>
        </>
      )}
    </>
  )
}

type RenderBasicModelOptions = {
  current: any
  update: (patch: any) => void
  editingExisting: boolean
  image: boolean
  setConfig: (patch: any) => void
  config: any
  data: { videoModels: any[]; modelPresets?: any[]; modelGuides: any[]; comfyuiInstances: any[] }
  onNavigate: (page: Page) => void
  instances: any[]
  dirty: string | boolean
  deleteModel: () => Promise<void>
  clearDraft: () => Promise<void>
}

function renderVideoToggles(config: any, setConfig: (patch: any) => void) {
  return (
    <div className="flex flex-col justify-center gap-3">
      <label className="flex items-center justify-between gap-3 text-sm">
        <span className="font-semibold">超长视频自动重叠分片超分</span>
        <Switch
          aria-label="超长视频自动重叠分片超分"
          checked={Boolean(config.auto_chunk)}
          onCheckedChange={(auto_chunk) =>
            setConfig({
              auto_chunk,
              ...(auto_chunk
                ? {
                    chunk_duration: config.chunk_duration ?? 5,
                    chunk_overlap: config.chunk_overlap ?? 0.5,
                    max_input_duration: Math.max(Number(config.max_input_duration || 6), 60),
                  }
                : {}),
            })
          }
        />
      </label>
      <label className="flex items-center justify-between gap-3 text-sm">
        <span className="font-semibold">无音轨视频自动补静音轨</span>
        <Switch
          aria-label="无音轨视频自动补静音轨"
          checked={config.ensure_audio_track !== false}
          onCheckedChange={(ensure_audio_track) => setConfig({ ensure_audio_track })}
        />
      </label>
      <label className="flex items-center justify-between gap-3 text-sm">
        <span className="font-semibold">对话默认关闭 Context IR</span>
        <Switch
          aria-label="对话默认关闭 Context IR"
          checked={config.default_context_ir === false}
          onCheckedChange={(direct) => setConfig({ default_context_ir: !direct })}
        />
      </label>
    </div>
  )
}

function renderContextIr(current: any, update: (patch: any) => void) {
  return (
    <>
      {current.plans?.length > 0 && (
        <label className="flex items-center gap-2 text-sm">
          <Switch aria-label="启用 Context IR" checked={Boolean(current.context_ir_enabled)}
            onCheckedChange={(enabled) => update({ context_ir_enabled: enabled })} />
          启用 Context IR
        </label>
      )}
      <p className="text-sm leading-6 text-muted-foreground">
        Context IR 使用已配置的 LLM 和模型指南处理提示词。请求时可传入 <code>context_ir=false</code> 关闭。
      </p>
    </>
  )
}

function renderBasicModel({
  current,
  update,
  editingExisting,
  image,
  setConfig,
  config,
  data,
  onNavigate,
  instances,
  dirty,
  deleteModel,
  clearDraft,
}: RenderBasicModelOptions) {
  return (
    <TabsContent value="basic" className="space-y-5">
      <div className="flex items-center justify-between gap-3">
        <h3 className="font-semibold">模型信息</h3>
        <label className="flex items-center gap-2 text-sm">
          <Switch aria-label="启用模型" checked={current.enabled !== false} onCheckedChange={(enabled) => update({ enabled })} />
          启用模型
        </label>
      </div>
      <div className="grid min-w-0 gap-5 sm:grid-cols-2">
        <Field label="模型 ID">
          <Input
            aria-label="模型 ID"
            readOnly={editingExisting}
            className="read-only:bg-muted/50 read-only:text-muted-foreground"
            value={current.id}
            onChange={(event) => update({ id: event.target.value })}
          />
          {editingExisting && <span className="text-xs text-muted-foreground">ID 固定。如需更换，请在列表中复制模型。</span>}
        </Field>
        <Field label="显示名称">
          <Input aria-label="显示名称" value={current.name} onChange={(event) => update({ name: event.target.value })} />
        </Field>
        <Field label="媒体类型">
          <AdminSelect
            aria-label="媒体类型"
            className={fieldClass}
            value={image ? 'image' : 'video'}
            onChange={(event) =>
              current.plans?.[0]
                ? update(telaDefaults(current.plans[0].backend_id, event.target.value === 'image'))
                : setConfig({ media_type: event.target.value, generation: event.target.value === 'image' ? imageGeneration : undefined })
            }
          >
            <option value="image">图片</option>
            <option value="video">视频</option>
          </AdminSelect>
        </Field>
        <Field label="模型指南">
          <AdminSelect
            aria-label="模型指南"
            className={fieldClass}
            value={config.guide_id || ''}
            onChange={(event) => setConfig({ guide_id: event.target.value })}
          >
            <option value="">选择模型指南</option>
            {(data.modelGuides || [])
              .filter((guide) => guide.enabled)
              .map((guide) => (
                <option key={guide.id} value={guide.id}>
                  {guide.name}
                </option>
              ))}
          </AdminSelect>
        </Field>
      </div>
      {renderModelInstance(onNavigate, current, update, instances, editingExisting)}
      <Field label="说明">
        <Textarea
          aria-label="模型说明"
          rows={2}
          value={current.description || ''}
          onChange={(event) => update({ description: event.target.value })}
        />
      </Field>
      {renderContextIr(current, update)}
      {(editingExisting || dirty) && (
        <div className="flex flex-wrap items-center justify-between gap-3 border-t pt-5">
          {editingExisting && (
            <Button type="button" variant="outline" className="text-destructive-soft" onClick={() => void deleteModel()}>
              <Trash2 />
              删除模型
            </Button>
          )}
          {dirty && (
            <Button type="button" variant="ghost" onClick={() => void clearDraft()}>
              清除草稿
            </Button>
          )}
        </div>
      )}
    </TabsContent>
  )
}

function renderModelInstance(onNavigate: (page: Page) => void, current: any, update: (patch: any) => void, instances: any[], editing: boolean) {
  const plan = current.plans?.[0]
  return (
    <div className="min-w-0 space-y-2">
      <div className="flex items-center justify-between gap-2">
        <Label htmlFor="model-comfyui-instance">生成后端</Label>
        <Button type="button" variant="link" size="sm" onClick={() => onNavigate?.('instances')}>
          管理实例
        </Button>
      </div>
      <AdminSelect
        id="model-comfyui-instance"
        aria-label="生成后端"
        value={plan?.backend_id || current.comfyui_instance_id || ''}
        onChange={(event) => {
          const backend = instances.find((item) => item.id === event.target.value)
          if (backend) update(selectBackend(current, backend))
        }}
      >
        <option value="" disabled>选择生成后端</option>
        {instances.filter((item) => !editing || (item.kind === 'tela') === Boolean(plan)).map((item: any) => (
          <option key={item.id} value={item.id} disabled={!item.enabled && item.id !== (plan?.backend_id || current.comfyui_instance_id)}>
            {item.name} · {item.kind === 'tela' ? 'Tela' : 'ComfyUI'}
            {item.enabled ? '' : '（已停用）'}
          </option>
        ))}
      </AdminSelect>
      <p className="text-xs text-muted-foreground">{plan ? '在执行方案中选择 Tela 权重，可为不同生成模式指定独立权重。' : '地址与 Token 在实例中集中维护。工作流默认使用此实例。'}</p>
    </div>
  )
}

function useModelDraft(initialModel: any, initialDraft: DraftRecord | null, initialError?: string) {
  const [current, setValue] = useState(initialModel)
  const tabs = useRef<HTMLDivElement>(null)
  const [tab, setTab] = useState(() => {
    if (initialDraft?.rawConfigText != null) {
      try {
        parseConfig(initialDraft.rawConfigText)
      } catch {
        return 'advanced'
      }
    }
    return 'basic'
  })
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const [draftSavedAt, setDraftSavedAt] = useState(initialDraft?.savedAt)
  const [rawConfigText, setRawConfigText] = useState(() => initialDraft?.rawConfigText ?? serializeConfig(current.config_json))
  const [draftError, setDraftError] = useState(initialError || '')

  return {
    current,
    setValue,
    tabs,
    tab,
    setTab,
    error,
    setError,
    saving,
    setSaving,
    draftSavedAt,
    setDraftSavedAt,
    rawConfigText,
    setRawConfigText,
    draftError,
    setDraftError,
  }
}
