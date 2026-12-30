import { useMemo, useRef, useState } from 'react'
import { ArrowLeft, AudioLines, ChevronRight, Download, ImageOff, Play, RefreshCw, Trash2 } from 'lucide-react'
import { stateLabel, type GenerationModel } from '@/lib/api'
import { findVideoUpscaleModel } from '@/lib/generation-input'
import { routeHash } from '@/lib/settings-route'
import { Button } from '@/components/ui/button'
import { EmptyList, SettingsHeading, SettingsSearch } from '@/components/layout/SettingsLayout'
import { AdminSelect } from '@/components/ui/admin-select'
import { cn } from '@/lib/utils'
import { Checkbox } from '@/components/ui/checkbox'
import { useConfirm } from '@/components/ui/confirm-dialog'
import { RequestDetail } from './RequestDetail'
import { type LogPreview, type LogRow, type UpscalePresetMode, requestPrefix, batchLimit, ResultOutput } from './records'
import { RequestStatus } from './RequestStatus'
import { OutputDialog } from './OutputDialog'
import {
  type LogPagination,
  loadLogPage,
  upscaleActions,
  useAutoLoadMore,
  usePreview,
  filterLogs,
  bulkLogActions,
  useRequestDetail,
} from './use-log-data'

function OutputPreview({ preview, onClick }: { preview: LogPreview; onClick: () => void }) {
  const [failed, setFailed] = useState(false)
  const label = { image: '生成图片', video: '生成视频首帧', audio: '生成音频' }[preview.type]
  const description = [label, failed && '预览暂不可用', preview.count > 1 && `共 ${preview.count} 个产物`].filter(Boolean).join(' · ')
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={`${description}，查看原文件`}
      title={`${description}，查看原文件`}
      className="relative flex size-14 shrink-0 items-center justify-center overflow-hidden rounded-lg border bg-muted text-muted-foreground transition-colors hover:border-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
    >
      {preview.url && preview.type !== 'audio' && !failed ? (
        <img src={preview.url} alt="" loading="lazy" decoding="async" onError={() => setFailed(true)} className="size-full object-cover" />
      ) : preview.type === 'audio' ? (
        <AudioLines className="size-5" />
      ) : (
        <ImageOff className="size-5" />
      )}
      {preview.type === 'video' && !failed && (
        <span aria-hidden="true" className="absolute bottom-1 left-1 rounded bg-black/70 p-1 text-white">
          <Play className="size-3 fill-current" />
        </span>
      )}
      {preview.count > 1 && (
        <span aria-hidden="true" className="absolute right-1 top-1 rounded bg-black/75 px-1 text-[10px] font-medium leading-4 text-white">
          +{preview.count - 1}
        </span>
      )}
    </button>
  )
}

export function RequestLogs({
  taskId,
  models = [],
  onOpenTask,
  onEditRegenerate,
  onBack,
}: {
  taskId?: string
  models?: GenerationModel[]
  onOpenTask?: (taskId: string) => void
  onEditRegenerate?: (detail: any) => void
  onBack: () => void
}) {
  const { confirm, dialog: confirmDialog } = useConfirm()
  const upscaleModel = useMemo(() => findVideoUpscaleModel(models), [models])
  const state = useLogState(taskId)
  const {
    path,
    detail,
    detailError,
    setLocalRoute,
    previewLog,
    setPreviewLog,
    setPreviewDetail,
    setPreviewError,
    setPreviewLoading,
    upscalePreset,
    setUpscalePreset,
    upscaling,
    setRevision,
    revision,
  } = state
  const list = loadLogPage(state)
  const { upscaleOutput, navigateToTask } = upscaleActions({ ...state, onOpenTask, upscaleModel, list })
  const openPreview = usePreview({ previewLog, setPreviewDetail, setPreviewError, setPreviewLoading, setPreviewLog })
  const selection = filterLogs(state)
  const bulk = bulkLogActions({ ...state, confirm, list })
  useRequestDetail({ ...state, revision, list })
  useAutoLoadMore({
    sentinelRef: state.sentinelRef,
    enabled: !path && state.hasMore && !state.loading && !state.loadingMore && !state.busy && !state.error,
    onLoadMore: () => void list(true),
  })
  const feedback = requestFeedback({ ...state, query: selection.query, list })
  const { currentError, refreshButton } = feedback
  const playback = { upscaleModel, upscaling, upscalePreset, setUpscalePreset, upscaleOutput, onEditRegenerate }
  return (
    <>
      <div className="min-w-0 space-y-6" style={{ '--detail-sticky-top': 'calc(3.75rem + 1px)' } as React.CSSProperties}>
        {renderLogHeading(path, setLocalRoute, onBack, refreshButton)}
        {currentError && (
          <p role="alert" className="rounded-lg bg-destructive-surface p-3 text-sm break-words text-destructive-soft">
            {currentError}
          </p>
        )}
        {path ? (
          detail?.path === path ? (
            <RequestDetail
              key={path}
              detail={detail.data}
              upscaleModel={upscaleModel}
              upscaling={upscaling}
              upscalePreset={upscalePreset}
              onUpscalePresetChange={setUpscalePreset}
              onUpscale={(output, sourceTaskId) => void upscaleOutput(output, sourceTaskId)}
              onOpenTask={navigateToTask}
              onEditRegenerate={onEditRegenerate}
              onRetried={() => setRevision((x) => x + 1)}
            />
          ) : (
            !detailError && (
              <p role="status" className="py-10 text-center text-sm text-muted-foreground">
                正在读取请求详情…
              </p>
            )
          )
        ) : (
          renderLogList({ ...state, ...selection, ...bulk, ...feedback, list, navigateToTask, openPreview })
        )}
      </div>
      {renderOutputDialog({ ...state, ...playback })}
      {confirmDialog}
    </>
  )
}

type LogRefreshButtonOptions = {
  currentLoading: boolean
  busy: string
  path: string
  setRevision: React.Dispatch<React.SetStateAction<number>>
  list: (append?: boolean) => Promise<void>
}

type RequestFeedbackOptions = {
  path: string
  detailError: string
  error: string
  detailLoading: boolean
  loading: boolean
  busy: string
  query: string
  filter: string
  setRevision: React.Dispatch<React.SetStateAction<number>>
  list: (append?: boolean) => Promise<void>
}

function requestFeedback({ path, detailError, error, detailLoading, loading, busy, query, filter, setRevision, list }: RequestFeedbackOptions) {
  const currentError = path ? detailError : error
  const currentLoading = path ? detailLoading : loading
  const locked = Boolean(busy || loading)
  const filtered = Boolean(query || filter)
  const refreshButton = logRefreshButton({ currentLoading, busy, path, setRevision, list })
  return { refreshButton, currentError, locked, filtered }
}

function requestPath(localRoute: string, taskId: string | undefined) {
  const route = localRoute || taskId
  const path = !route
    ? ''
    : route.startsWith(requestPrefix)
      ? `/admin/requests/${encodeURIComponent(route.slice(requestPrefix.length))}`
      : `/admin/tasks/${encodeURIComponent(route)}/detail`
  return path
}

type RenderOutputDialogOptions = {
  previewLog: LogRow | null
  previewDetail: any
  previewLoading: boolean
  previewError: string
  upscaleModel: GenerationModel | undefined
  upscaling: boolean
  upscalePreset: UpscalePresetMode
  setUpscalePreset: React.Dispatch<React.SetStateAction<UpscalePresetMode>>
  upscaleOutput: (output: ResultOutput, sourceTaskId?: string) => Promise<void>
  onEditRegenerate: ((detail: any) => void) | undefined
  setPreviewLog: React.Dispatch<React.SetStateAction<LogRow | null>>
  setPreviewDetail: React.Dispatch<any>
  setPreviewError: React.Dispatch<React.SetStateAction<string>>
}

function renderOutputDialog({
  previewLog,
  previewDetail,
  previewLoading,
  previewError,
  upscaleModel,
  upscaling,
  upscalePreset,
  setUpscalePreset,
  upscaleOutput,
  onEditRegenerate,
  setPreviewLog,
  setPreviewDetail,
  setPreviewError,
}: RenderOutputDialogOptions) {
  return (
    <OutputDialog
      log={previewLog}
      detail={previewDetail}
      loading={previewLoading}
      error={previewError}
      upscaleModel={upscaleModel}
      upscaling={upscaling}
      upscalePreset={upscalePreset}
      onUpscalePresetChange={setUpscalePreset}
      onUpscale={(output, sourceTaskId) => void upscaleOutput(output, sourceTaskId)}
      onEditRegenerate={onEditRegenerate}
      onOpenChange={(open) => {
        if (!open) {
          setPreviewLog(null)
          setPreviewDetail(null)
          setPreviewError('')
        }
      }}
    />
  )
}

type RenderLogListOptions = {
  busy: string
  search: string
  setSearch: React.Dispatch<React.SetStateAction<string>>
  setSelectedIds: React.Dispatch<React.SetStateAction<string[]>>
  filter: string
  setFilter: React.Dispatch<React.SetStateAction<string>>
  allSelected: boolean
  selectedIds: string[]
  locked: boolean
  visibleLogs: LogRow[]
  toggleAll: () => void
  downloadSelected: () => Promise<void>
  deleteSelected: () => Promise<void>
  filtered: boolean
  logs: LogRow[]
  loading: boolean
  loadingMore: boolean
  selected: Set<string>
  toggleSelected: (id: string) => void
  navigateToTask: (nextTaskId: string) => void
  openPreview: (log: LogRow) => void
  error: string
  resetFilters: () => void
  hasMore: boolean
  sentinelRef: React.RefObject<HTMLDivElement | null>
  list: (append?: boolean) => Promise<void>
}

function renderLogList({
  busy,
  search,
  setSearch,
  setSelectedIds,
  filter,
  setFilter,
  allSelected,
  selectedIds,
  locked,
  visibleLogs,
  toggleAll,
  downloadSelected,
  deleteSelected,
  filtered,
  logs,
  loading,
  loadingMore,
  selected,
  toggleSelected,
  navigateToTask,
  openPreview,
  error,
  resetFilters,
  hasMore,
  sentinelRef,
  list,
}: RenderLogListOptions) {
  return (
    <div className="space-y-3">
      {renderFilters({ busy, search, setSearch, setSelectedIds, filter, setFilter })}
      <div className="rounded-xl border bg-card">
        {renderBulkControls({
          allSelected,
          selectedIds,
          locked,
          visibleLogs,
          toggleAll,
          setSelectedIds,
          downloadSelected,
          busy,
          deleteSelected,
          filtered,
          logs,
        })}
        {renderLogRows({ loading: loading || loadingMore, visibleLogs, selected, locked, selectedIds, toggleSelected, busy, navigateToTask, openPreview })}
        {renderListFooter({ loading, loadingMore, logs, visibleLogs, error, filtered, resetFilters, hasMore, locked, sentinelRef, list })}
      </div>
    </div>
  )
}

function renderLogHeading(
  path: string,
  setLocalRoute: React.Dispatch<React.SetStateAction<string>>,
  onBack: () => void,
  refreshButton: React.JSX.Element,
) {
  return (
    <>
      {path ? (
        <div className="sticky top-0 z-20 flex flex-wrap items-center justify-between gap-2 border-b bg-background py-3">
          <Button
            variant="ghost"
            className="-ml-2 px-2 text-muted-foreground"
            onClick={() => {
              setLocalRoute('')
              onBack()
            }}
          >
            <ArrowLeft className="size-4" />
            返回请求列表
          </Button>
          {refreshButton}
        </div>
      ) : (
        <SettingsHeading title="请求与日志" description="查看任务各阶段的记录，点击缩略图预览或下载原文件。">
          {refreshButton}
        </SettingsHeading>
      )}
    </>
  )
}

function logRefreshButton({ currentLoading, busy, path, setRevision, list }: LogRefreshButtonOptions) {
  return (
    <Button variant="outline" disabled={currentLoading || Boolean(busy)} onClick={() => (path ? setRevision((x) => x + 1) : void list())}>
      <RefreshCw className={cn('size-4', currentLoading && 'motion-safe:animate-spin')} />
      {path ? '刷新详情' : '刷新记录'}
    </Button>
  )
}

type RenderListFooterOptions = {
  loading: boolean
  loadingMore: boolean
  logs: LogRow[]
  visibleLogs: LogRow[]
  error: string
  filtered: boolean
  resetFilters: () => void
  hasMore: boolean
  locked: boolean
  sentinelRef: React.RefObject<HTMLDivElement | null>
  list: (append?: boolean) => Promise<void>
}

function renderListFooter({
  loading,
  loadingMore,
  logs,
  visibleLogs,
  error,
  filtered,
  resetFilters,
  hasMore,
  locked,
  sentinelRef,
  list,
}: RenderListFooterOptions) {
  return (
    <>
      {loading && !logs.length && (
        <p role="status" className="py-10 text-center text-sm text-muted-foreground">
          正在读取请求记录…
        </p>
      )}
      {!visibleLogs.length && !loading && !loadingMore && !hasMore && !error && (
        <EmptyList filtered={filtered} onReset={resetFilters}>
          暂无请求记录。提交生成任务后，可在这里查看请求详情。
        </EmptyList>
      )}
      {hasMore && (
        <>
          <div ref={sentinelRef} aria-hidden="true" className="h-px w-full" />
          {loadingMore ? (
            <div role="status" className="flex items-center justify-center gap-2 border-t py-3 text-xs text-muted-foreground">
              <RefreshCw aria-hidden="true" className="size-3.5 motion-safe:animate-spin" />
              <span>正在加载更多请求…</span>
            </div>
          ) : (
            error &&
            logs.length > 0 && (
              <div className="flex justify-center border-t p-3">
                <Button variant="ghost" size="sm" disabled={locked} onClick={() => void list(true)}>
                  重试加载更多
                </Button>
              </div>
            )
          )}
        </>
      )}
    </>
  )
}

type RenderLogRowsOptions = {
  loading: boolean
  visibleLogs: LogRow[]
  selected: Set<string>
  locked: boolean
  selectedIds: string[]
  toggleSelected: (id: string) => any
  busy: string
  navigateToTask: (nextTaskId: string) => void
  openPreview: (log: LogRow) => void
}

function renderLogRows({
  loading,
  visibleLogs,
  selected,
  locked,
  selectedIds,
  toggleSelected,
  busy,
  navigateToTask,
  openPreview,
}: RenderLogRowsOptions) {
  return (
    <ul className="divide-y" aria-label="请求记录" aria-busy={loading}>
      {visibleLogs.map((log) => {
        const status = log.task?.status || log.status
        const message = log.task?.error?.message || log.error_message
        const checked = selected.has(log.id)
        return (
          <li
            key={log.id}
            className={cn(
              'flex min-w-0 items-center gap-2 px-2 py-2 transition-colors last:rounded-b-xl hover:bg-muted/50 sm:gap-3 sm:px-4',
              checked && 'bg-muted/60',
            )}
          >
            <label className="inline-flex h-11 w-9 shrink-0 cursor-pointer items-center justify-center rounded-md hover:bg-muted">
              <Checkbox
                checked={checked}
                disabled={locked || (!checked && selectedIds.length >= batchLimit)}
                onCheckedChange={() => toggleSelected(log.id)}
                aria-label={`选择 ${log.model_id} ${log.id}`}
              />
            </label>
            <a
              href={routeHash({ page: 'logs', taskId: requestPrefix + log.id })}
              onClick={(event) => {
                if (event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return
                event.preventDefault()
                if (!busy) navigateToTask(requestPrefix + log.id)
              }}
              aria-disabled={Boolean(busy)}
              aria-label={`打开 ${log.model_id} 请求详情，${stateLabel(status)}，${log.id}`}
              className="flex min-w-0 flex-1 items-center gap-2 rounded-md py-1.5 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring sm:gap-4"
            >
              <span className="min-w-0 flex-1">
                <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
                  <span title={log.model_id} className="max-w-full truncate text-sm font-medium">
                    {log.model_id}
                  </span>
                  <RequestStatus status={status} />
                  <span className="text-xs text-muted-foreground">{log.mode === 'context-ir' ? 'Context IR' : '直连'}</span>
                </span>
                <span className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-xs text-muted-foreground sm:flex-nowrap">
                  <time dateTime={log.created_at} className="tabular-nums sm:shrink-0">
                    {new Date(log.created_at).toLocaleString()}
                  </time>
                  <span className="truncate" title={log.task_id || log.id}>
                    {log.task_id || log.id}
                  </span>
                </span>
                {message && (
                  <span className="mt-1 block truncate text-xs text-destructive-soft" title={message}>
                    {message}
                  </span>
                )}
              </span>
              <span className="flex shrink-0 items-center gap-1 text-sm text-muted-foreground">
                <span className="sr-only sm:not-sr-only">详情</span>
                <ChevronRight aria-hidden="true" className="size-4" />
              </span>
            </a>
            {log.preview && <OutputPreview preview={log.preview} onClick={() => openPreview(log)} />}
          </li>
        )
      })}
    </ul>
  )
}

type RenderBulkControlsOptions = {
  allSelected: boolean
  selectedIds: string[]
  locked: boolean
  visibleLogs: LogRow[]
  toggleAll: () => void
  setSelectedIds: React.Dispatch<React.SetStateAction<string[]>>
  downloadSelected: () => Promise<void>
  busy: string
  deleteSelected: () => Promise<void>
  filtered: boolean
  logs: LogRow[]
}

function renderBulkControls({
  allSelected,
  selectedIds,
  locked,
  visibleLogs,
  toggleAll,
  setSelectedIds,
  downloadSelected,
  busy,
  deleteSelected,
  filtered,
  logs,
}: RenderBulkControlsOptions) {
  return (
    <div className="sticky top-0 z-20 flex flex-wrap items-center justify-between gap-x-3 gap-y-1 rounded-t-xl border-b bg-card px-2 py-1.5 sm:px-4">
      <label className="inline-flex min-h-10 cursor-pointer items-center gap-2 text-sm">
        <span className="inline-flex size-9 items-center justify-center">
          <Checkbox
            checked={allSelected ? true : selectedIds.length ? 'indeterminate' : false}
            disabled={locked || !visibleLogs.length}
            onCheckedChange={toggleAll}
            aria-label="全选当前列表"
          />
        </span>
        {selectedIds.length ? (
          <span className="tabular-nums">
            已选 {selectedIds.length} 条{selectedIds.length === batchLimit && '（已达上限）'}
          </span>
        ) : (
          '全选'
        )}
      </label>
      {selectedIds.length > 0 ? (
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" variant="ghost" disabled={locked} onClick={() => setSelectedIds([])}>
            取消选择
          </Button>
          <Button size="sm" variant="outline" disabled={locked} onClick={() => void downloadSelected()}>
            <Download className="size-4" />
            {busy === 'download' ? '打包中…' : '批量下载'}
          </Button>
          <Button
            size="sm"
            variant="outline"
            className="text-destructive-soft hover:bg-destructive-surface hover:text-destructive-soft"
            disabled={locked}
            onClick={() => void deleteSelected()}
          >
            <Trash2 className="size-4" />
            {busy === 'delete' ? '删除中…' : '永久删除'}
          </Button>
        </div>
      ) : (
        <span role="status" className="pr-2 text-xs text-muted-foreground tabular-nums">
          {filtered && `匹配 ${visibleLogs.length} 条 · `}已加载 {logs.length} 条
        </span>
      )}
    </div>
  )
}

type RenderFiltersOptions = {
  busy: string
  search: string
  setSearch: React.Dispatch<React.SetStateAction<string>>
  setSelectedIds: React.Dispatch<React.SetStateAction<string[]>>
  filter: string
  setFilter: React.Dispatch<React.SetStateAction<string>>
}

function renderFilters({ busy, search, setSearch, setSelectedIds, filter, setFilter }: RenderFiltersOptions) {
  return (
    <fieldset disabled={Boolean(busy)} className="flex min-w-0 flex-wrap items-center gap-2">
      <SettingsSearch
        label="搜索模型、任务 ID 或请求 ID"
        value={search}
        className="min-w-0 flex-[1_1_16rem]"
        onChange={(value) => {
          setSearch(value)
          setSelectedIds([])
        }}
      />
      <AdminSelect
        aria-label="按任务状态筛选"
        className="h-10 w-full sm:w-36"
        value={filter}
        disabled={Boolean(busy)}
        onChange={(event) => {
          setFilter(event.target.value)
          setSelectedIds([])
        }}
      >
        <option value="">全部状态</option>
        <option value="active">进行中</option>
        <option value="completed">已完成</option>
        <option value="failed">失败</option>
        <option value="cancelled">已停止</option>
      </AdminSelect>
    </fieldset>
  )
}

function useLogState(taskId?: string) {
  const [logs, setLogs] = useState<LogRow[]>([])
  const [detail, setDetail] = useState<{ path: string; data: any } | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [detailError, setDetailError] = useState('')
  const [localRoute, setLocalRoute] = useState('')
  const [search, setSearch] = useState('')
  const [filter, setFilter] = useState('')
  const [selectedIds, setSelectedIds] = useState<string[]>([])
  const [previewLog, setPreviewLog] = useState<LogRow | null>(null),
    [previewDetail, setPreviewDetail] = useState<any>(null)
  const [previewLoading, setPreviewLoading] = useState(false),
    [previewError, setPreviewError] = useState('')
  const [loading, setLoading] = useState(!taskId),
    [loadingMore, setLoadingMore] = useState(false),
    [error, setError] = useState('')
  const [busy, setBusy] = useState<'delete' | 'download' | ''>('')
  const [upscaling, setUpscaling] = useState(false)
  const [upscalePreset, setUpscalePreset] = useState<UpscalePresetMode>('fidelity')
  const [revision, setRevision] = useState(0),
    [hasMore, setHasMore] = useState(false)
  const pagination = useRef<LogPagination>({ requested: false, offset: 0, seq: 0, loading: false, loadingMore: false })
  const sentinelRef = useRef<HTMLDivElement>(null)
  const path = requestPath(localRoute, taskId)

  return {
    path,
    pagination,
    sentinelRef,
    logs,
    setLogs,
    detail,
    setDetail,
    detailLoading,
    setDetailLoading,
    detailError,
    setDetailError,
    localRoute,
    setLocalRoute,
    search,
    setSearch,
    filter,
    setFilter,
    selectedIds,
    setSelectedIds,
    previewLog,
    setPreviewLog,
    previewDetail,
    setPreviewDetail,
    previewLoading,
    setPreviewLoading,
    previewError,
    setPreviewError,
    loading,
    setLoading,
    loadingMore,
    setLoadingMore,
    error,
    setError,
    busy,
    setBusy,
    upscaling,
    setUpscaling,
    upscalePreset,
    setUpscalePreset,
    revision,
    setRevision,
    hasMore,
    setHasMore,
  }
}
