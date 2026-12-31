export function TaskFailure({ message, upscale = false }: { message: string; upscale?: boolean }) {
  const readFailure = message.includes('hostbuf_file_reader_read failed')
  const backendFailure = /ComfyUI|Tela/i.test(message)
  const truncated = backendFailure && message.length > 400
  const summary = readFailure ? '读取模型权重失败。请检查模型文件和后端日志。'
    : upscale && truncated ? '视频超分失败。请在任务详情中查看出错节点和原因。'
    : truncated ? '工作流执行失败。请在后端日志中查看出错节点和原因。'
    : null
  return (
    <div role="alert" className="min-w-0 rounded-lg bg-destructive-surface p-3 text-sm leading-6 text-destructive-soft [overflow-wrap:anywhere]">
      {summary || message}
      {summary && (
        <details className="mt-2">
          <summary className="cursor-pointer text-xs">查看原始错误</summary>
          <pre className="mt-2 max-h-40 overflow-auto whitespace-pre-wrap text-xs">{message}</pre>
        </details>
      )}
    </div>
  )
}
