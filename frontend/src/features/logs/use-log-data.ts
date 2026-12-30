import { useEffect, useRef } from 'react'
import { api, terminal, type GenerationModel } from '@/lib/api'
import { buildDirectUpscaleRequest } from '@/lib/chat-generation'
import { type ConfirmOptions } from '@/components/ui/confirm-dialog'
import { toast } from 'sonner'
import { type LogRow, batchLimit, pageSize, type UpscalePresetMode, type ResultOutput, UPSCALE_PRESET_PARAMS } from './records'

export type LogPagination = {
  requested: boolean
  offset: number
  seq: number
  loading: boolean
  loadingMore: boolean
}

export const preloadMargin = '0px 0px 360px 0px'

type UseRequestDetailOptions = {
  path: string
  setPreviewLog: React.Dispatch<React.SetStateAction<LogRow | null>>
  setDetail: React.Dispatch<React.SetStateAction<{ path: string; data: any } | null>>
  setDetailError: React.Dispatch<React.SetStateAction<string>>
  pagination: React.RefObject<LogPagination>
  list: (append?: boolean) => Promise<void>
  setDetailLoading: React.Dispatch<React.SetStateAction<boolean>>
  revision: number
}

export function useRequestDetail({
  path,
  setPreviewLog,
  setDetail,
  setDetailError,
  pagination,
  list,
  setDetailLoading,
  revision,
}: UseRequestDetailOptions) {
  useEffect(() => {
    if (path) setPreviewLog(null)
    else {
      setDetail(null)
      setDetailError('')
      if (!pagination.current.requested) void list()
    }
  }, [path])
  useEffect(() => {
    if (!path) return
    const controller = new AbortController()
    const { signal } = controller
    let timer: ReturnType<typeof setTimeout>
    setDetailError('')
    setDetailLoading(true)
    const load = async () => {
      try {
        const result = await api(path, { signal })
        if (signal.aborted) return
        setDetail({ path, data: result })
        setDetailError('')
        if (!terminal(result.task?.status || result.status)) timer = setTimeout(load, 4000)
      } catch (e) {
        if (!signal.aborted) setDetailError(e instanceof Error ? e.message : String(e))
      } finally {
        if (!signal.aborted) setDetailLoading(false)
      }
    }
    void load()
    return () => {
      controller.abort()
      clearTimeout(timer)
    }
  }, [path, revision])
}

type BulkLogActionsOptions = {
  selectedIds: string[]
  busy: string
  setBusy: React.Dispatch<React.SetStateAction<'' | 'delete' | 'download'>>
  setError: React.Dispatch<React.SetStateAction<string>>
  confirm: (next: ConfirmOptions) => Promise<boolean>
  setSelectedIds: React.Dispatch<React.SetStateAction<string[]>>
  setLogs: React.Dispatch<React.SetStateAction<LogRow[]>>
  list: (append?: boolean) => Promise<void>
}

export function bulkLogActions({ selectedIds, busy, setBusy, setError, confirm, setSelectedIds, setLogs, list }: BulkLogActionsOptions) {
  const downloadSelected = async () => {
    if (!selectedIds.length || busy) return
    setBusy('download')
    setError('')
    try {
      const response = await fetch('/admin/requests/export', {
        method: 'POST',
        headers: { Accept: 'application/zip', 'Content-Type': 'application/json' },
        body: JSON.stringify({ ids: selectedIds }),
      })
      if (!response.ok) {
        let payload: any = {}
        try {
          payload = await response.json()
        } catch {
          /* the server may return plain text */
        }
        const detail = payload?.error || payload?.detail
        throw new Error(typeof detail === 'object' ? detail.message || JSON.stringify(detail) : detail || `HTTP ${response.status}`)
      }
      const url = URL.createObjectURL(await response.blob())
      const anchor = document.createElement('a')
      anchor.href = url
      anchor.download = 'request-logs.zip'
      document.body.appendChild(anchor)
      anchor.click()
      anchor.remove()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
      toast.success('请求日志归档已开始下载', { description: `已打包 ${selectedIds.length} 条记录` })
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
      toast.error('下载请求日志失败', { description: e instanceof Error ? e.message : String(e) })
    } finally {
      setBusy('')
    }
  }
  const deleteSelected = async () => {
    if (!selectedIds.length || busy) return
    const accepted = await confirm({
      title: `永久删除 ${selectedIds.length} 条请求日志？`,
      description: '请求日志将被永久删除，对应的任务、输入素材和输出文件会继续保留。',
      confirmLabel: '确认删除',
      destructive: true,
    })
    if (!accepted) return
    setBusy('delete')
    setError('')
    try {
      const ids = [...selectedIds]
      const result = await api('/admin/requests', { method: 'DELETE', body: JSON.stringify({ ids }) })
      setSelectedIds([])
      setLogs((current) => current.filter((row) => !ids.includes(row.id)))
      await list(false)
      toast.success('请求日志已永久删除', { description: `已删除 ${result.count ?? ids.length} 条日志，原始任务和产物仍保留` })
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
      toast.error('删除请求日志失败', { description: e instanceof Error ? e.message : String(e) })
    } finally {
      setBusy('')
    }
  }
  return { downloadSelected, deleteSelected }
}

type FilterLogsOptions = {
  search: string
  logs: LogRow[]
  filter: string
  selectedIds: string[]
  setSelectedIds: React.Dispatch<React.SetStateAction<string[]>>
  setSearch: React.Dispatch<React.SetStateAction<string>>
  setFilter: React.Dispatch<React.SetStateAction<string>>
}

export function filterLogs({ search, logs, filter, selectedIds, setSelectedIds, setSearch, setFilter }: FilterLogsOptions) {
  const query = search.trim().toLowerCase()
  const visibleLogs = logs.filter((log) => {
    const status = log.task?.status || log.status
    if (filter && (filter === 'active' ? terminal(status) : status !== filter)) return false
    return !query || [log.model_id, log.task_id, log.id].some((value) => value?.toLowerCase().includes(query))
  })
  const selected = new Set(selectedIds)
  const toggleSelected = (id: string) =>
    setSelectedIds((current) => (current.includes(id) ? current.filter((item) => item !== id) : [...current, id]))
  const allSelected = visibleLogs.length > 0 && visibleLogs.every((log) => selected.has(log.id))
  const toggleAll = () => {
    if (visibleLogs.length > batchLimit) {
      toast.info(`一次最多处理 ${batchLimit} 条请求，请先筛选或分批选择`)
      return
    }
    setSelectedIds(allSelected ? [] : visibleLogs.map((log) => log.id))
  }
  const resetFilters = () => {
    setSearch('')
    setFilter('')
    setSelectedIds([])
  }
  return { query, allSelected, visibleLogs, toggleAll, selected, toggleSelected, resetFilters }
}

type UsePreviewOptions = {
  previewLog: LogRow | null
  setPreviewDetail: React.Dispatch<any>
  setPreviewError: React.Dispatch<React.SetStateAction<string>>
  setPreviewLoading: React.Dispatch<React.SetStateAction<boolean>>
  setPreviewLog: React.Dispatch<React.SetStateAction<LogRow | null>>
}

export function usePreview({ previewLog, setPreviewDetail, setPreviewError, setPreviewLoading, setPreviewLog }: UsePreviewOptions) {
  useEffect(() => {
    if (!previewLog) return
    const controller = new AbortController()
    const { signal } = controller
    api(`/admin/requests/${encodeURIComponent(previewLog.id)}`, { signal })
      .then((result) => {
        if (!signal.aborted) setPreviewDetail(result)
      })
      .catch((e) => {
        if (!signal.aborted) setPreviewError(e instanceof Error ? e.message : String(e))
      })
      .finally(() => {
        if (!signal.aborted) setPreviewLoading(false)
      })
    return () => controller.abort()
  }, [previewLog])
  const openPreview = (log: LogRow) => {
    setPreviewLog(log)
    setPreviewDetail(null)
    setPreviewError('')
    setPreviewLoading(true)
  }
  return openPreview
}

function mergeLogRows(current: LogRow[], rows: LogRow[], append: boolean): LogRow[] {
  if (!append) return rows
  const existing = new Set(current.map((row) => row.id))
  return [...current, ...rows.filter((row) => !existing.has(row.id))]
}

type LoadLogPageOptions = {
  pagination: React.RefObject<LogPagination>
  setLoading: React.Dispatch<React.SetStateAction<boolean>>
  setLoadingMore: React.Dispatch<React.SetStateAction<boolean>>
  setError: React.Dispatch<React.SetStateAction<string>>
  setLogs: React.Dispatch<React.SetStateAction<LogRow[]>>
  setHasMore: React.Dispatch<React.SetStateAction<boolean>>
  setSelectedIds: React.Dispatch<React.SetStateAction<string[]>>
}

export function loadLogPage({
  pagination,
  setLoading,
  setLoadingMore,
  setError,
  setLogs,
  setHasMore,
  setSelectedIds,
}: LoadLogPageOptions) {
  return async (append = false) => {
    const page = pagination.current
    if (append && (page.loading || page.loadingMore)) return
    page.requested = true
    const seq = ++page.seq
    const offset = append ? page.offset : 0
    page.loading = !append
    page.loadingMore = append
    setLoading(!append)
    setLoadingMore(append)
    setError('')
    try {
      const result = await api(`/admin/requests?limit=${pageSize}&offset=${offset}`)
      if (seq !== page.seq) return
      const rows: LogRow[] = result.data
      page.offset = offset + rows.length
      setLogs((current) => mergeLogRows(current, rows, append))
      setHasMore(rows.length === pageSize)
      if (!append) setSelectedIds([])
    } catch (e) {
      if (seq === page.seq) setError(e instanceof Error ? e.message : String(e))
    } finally {
      if (seq === page.seq) {
        page.loading = false
        page.loadingMore = false
        setLoading(false)
        setLoadingMore(false)
      }
    }
  }
}

type UseAutoLoadMoreOptions = {
  sentinelRef: React.RefObject<HTMLDivElement | null>
  enabled: boolean
  onLoadMore: () => void
}

export function useAutoLoadMore({ sentinelRef, enabled, onLoadMore }: UseAutoLoadMoreOptions) {
  const loadMoreRef = useRef(onLoadMore)
  loadMoreRef.current = onLoadMore
  useEffect(() => {
    const sentinel = sentinelRef.current
    if (!enabled || !sentinel || typeof IntersectionObserver === 'undefined') return
    const root = sentinel.closest('[data-settings-scroll]')
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) loadMoreRef.current()
      },
      { root, rootMargin: preloadMargin },
    )
    observer.observe(sentinel)
    return () => observer.disconnect()
  }, [sentinelRef, enabled])
}

type UpscaleActionsOptions = {
  onOpenTask: ((taskId: string) => void) | undefined
  setLocalRoute: React.Dispatch<React.SetStateAction<string>>
  upscaleModel: GenerationModel | undefined
  upscaling: boolean
  setUpscaling: React.Dispatch<React.SetStateAction<boolean>>
  upscalePreset: UpscalePresetMode
  setPreviewLog: React.Dispatch<React.SetStateAction<LogRow | null>>
  setPreviewDetail: React.Dispatch<any>
  setPreviewError: React.Dispatch<React.SetStateAction<string>>
  path: string
  setRevision: React.Dispatch<React.SetStateAction<number>>
  list: (append?: boolean) => Promise<void>
}

export function upscaleActions({
  onOpenTask,
  setLocalRoute,
  upscaleModel,
  upscaling,
  setUpscaling,
  upscalePreset,
  setPreviewLog,
  setPreviewDetail,
  setPreviewError,
  path,
  setRevision,
  list,
}: UpscaleActionsOptions) {
  const navigateToTask = (nextTaskId: string) => {
    if (onOpenTask) onOpenTask(nextTaskId)
    else setLocalRoute(nextTaskId)
  }
  const upscaleOutput = async (output: ResultOutput, sourceTaskId?: string) => {
    if (!upscaleModel || upscaling || output.type !== 'video' || !output.url) return
    setUpscaling(true)
    try {
      const { body, idempotencyKey, resolution } = buildDirectUpscaleRequest({
        sourceVideoUrl: output.url,
        sourceVideoName: output.filename || `${sourceTaskId || output.id}.mp4`,
        sourceTaskId,
        model: upscaleModel,
        parameters: UPSCALE_PRESET_PARAMS[upscalePreset],
        clientId: 'comfyui2api-logs',
      })
      const task = await api('/v1/videos/generations', {
        method: 'POST',
        headers: { 'Idempotency-Key': idempotencyKey },
        body: JSON.stringify(body),
      })
      setPreviewLog(null)
      setPreviewDetail(null)
      setPreviewError('')
      toast.success(`已提交 ${resolution} 超分任务`, { description: `使用 ${upscaleModel.name} 处理视频` })
      if (task?.id) navigateToTask(String(task.id))
      else if (path) setRevision((x) => x + 1)
      else void list()
    } catch (e) {
      toast.error('提交 2K 超分失败', { description: e instanceof Error ? e.message : String(e) })
    } finally {
      setUpscaling(false)
    }
  }
  return { upscaleOutput, navigateToTask }
}
