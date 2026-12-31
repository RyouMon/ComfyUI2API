import { videoSourceId } from '@/lib/tela-upscale'
import { Download, RotateCcw } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { cn } from '@/lib/utils'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { type LogRow, type RenderUpscale, type ResultOutput, isAlreadyUpscaled } from './records'

export function outputDownloadUrl(url: string) {
  return `${url}${url.includes('?') ? '&' : '?'}download=true`
}

export function OutputDialog({
  log,
  detail,
  loading,
  error,
  renderUpscale,
  onEditRegenerate,
  onOpenChange,
}: {
  log: LogRow | null
  detail: any
  loading: boolean
  error: string
  renderUpscale?: RenderUpscale
  onEditRegenerate?: (detail: any) => void
  onOpenChange: (open: boolean) => void
}) {
  const outputs: ResultOutput[] = detail?.task?.outputs || detail?.task?.output?.assets || []
  const canUpscale = canUpscaleVideo(detail)
  const triggerEditRegenerate = () => {
    if (!detail || !onEditRegenerate) return
    onOpenChange(false)
    onEditRegenerate(detail)
  }
  return (
    <Dialog open={Boolean(log)} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90dvh] max-w-5xl overflow-y-auto p-4 [overflow-wrap:anywhere] sm:p-6">
        {renderOutputTitle(log)}
        <PreviewStatus loading={loading} error={error} />
        {!loading && detail && outputs.length > 0 && (
          <div className={cn('grid min-w-0 gap-4', outputs.length > 1 && 'sm:grid-cols-2')}>
            {outputs.map(function renderOutput(output, index) {
              const title = outputTitle(output, outputs, index)
              return (
                <Card key={output.id} className="min-w-0">
                  <CardContent className="space-y-3 p-3">
                    <p className="text-sm font-medium">
                      {title}
                      {output.filename ? ` · ${output.filename}` : ''}
                    </p>
                    {output.type === 'image' && (
                      <img loading="lazy" src={output.url} alt={title} className="max-h-[62vh] w-full rounded-lg bg-muted/20 object-contain" />
                    )}
                    {output.type === 'video' && (
                      <video controls preload="metadata" src={output.url} aria-label={title} className="max-h-[62vh] w-full rounded-lg bg-black" />
                    )}
                    {output.type === 'audio' && <audio controls preload="metadata" src={output.url} aria-label={title} className="w-full" />}
                    {renderPreviewActions({
                      output,
                      upscaleAction: canUpscale && output.type === 'video' && output.url && renderUpscale?.(output, detail.task_id || log?.task_id || undefined, videoSourceId(detail)),
                      outputs,
                      onEditRegenerate,
                      triggerEditRegenerate,
                    })}
                  </CardContent>
                </Card>
              )
            })}
          </div>
        )}
        {!loading && detail && !outputs.length && (
          <p className="text-sm text-muted-foreground">此请求没有可播放或下载的生成产物，完整任务数据仍可在详情中查看。</p>
        )}
        {!loading && detail && outputs.length !== 1 && onEditRegenerate && (
          <div className="flex justify-end border-t pt-3">
            <Button
              type="button"
              size="sm"
              variant="outline"
              title="跳转到对话工作台并恢复原始提示词、参数与参考素材，修改后再生成"
              onClick={triggerEditRegenerate}
            >
              <RotateCcw className="size-4" />
              编辑并重新生成
            </Button>
          </div>
        )}
      </DialogContent>
    </Dialog>
  )
}

type RenderPreviewActionsOptions = {
  output: ResultOutput
  upscaleAction?: React.ReactNode
  outputs: ResultOutput[]
  onEditRegenerate: ((detail: any) => void) | undefined
  triggerEditRegenerate: () => void
}

function renderPreviewActions({
  output,
  upscaleAction,
  outputs,
  onEditRegenerate,
  triggerEditRegenerate,
}: RenderPreviewActionsOptions) {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Button asChild size="sm">
        <a href={outputDownloadUrl(output.url)} download={output.filename || true}>
          <Download className="size-4" />
          下载原文件
        </a>
      </Button>
      {upscaleAction}
      {outputs.length === 1 && onEditRegenerate && (
        <Button
          type="button"
          size="sm"
          variant="outline"
          title="跳转到对话工作台并恢复原始提示词、参数与参考素材，修改后再生成"
          onClick={triggerEditRegenerate}
        >
          <RotateCcw className="size-4" />
          编辑并重新生成
        </Button>
      )}
    </div>
  )
}

function renderOutputTitle(log: LogRow | null) {
  return (
    <DialogHeader className="min-w-0 pr-9 text-left">
      <DialogTitle>{log?.model_id || '生成产物'}</DialogTitle>
      <DialogDescription>{log ? `${new Date(log.created_at).toLocaleString()} · ${log.task_id || log.id}` : '查看原始生成文件'}</DialogDescription>
    </DialogHeader>
  )
}

function outputTitle(output: ResultOutput, outputs: ResultOutput[], index: number) {
  const label = ({ image: '图片', video: '视频', audio: '音频' } as Record<string, string>)[output.type] || '文件'
  const title = `生成${label}${outputs.length > 1 ? ` ${index + 1}` : ''}`
  return title
}

function canUpscaleVideo(detail: any) {
  return (detail?.task?.status || detail?.status) === 'completed' && !isAlreadyUpscaled(detail)
}

function PreviewStatus({ loading, error }: { loading: boolean; error: string }) {
  return (
    <>
      {' '}
      {loading && (
        <p role="status" className="py-6 text-center text-sm text-muted-foreground">
          正在读取生成文件…
        </p>
      )}
      {error && (
        <p role="alert" className="rounded-lg bg-destructive/5 p-3 text-sm text-destructive">
          {error}
        </p>
      )}
    </>
  )
}
