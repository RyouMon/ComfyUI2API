import { useEffect, useRef, useState } from 'react'
import { Check, Copy, Download, ExternalLink, Loader2 } from 'lucide-react'
import { Button } from '@/components/ui/button'

type Notice = { kind: 'ok' | 'error'; text: string }
type Props = { setNotice: (notice: Notice | null) => void }

async function downloadFile(path: string, filename: string) {
  const response = await fetch(path)
  if (!response.ok) {
    const text = await response.text()
    let detail = text
    try {
      const payload = JSON.parse(text)
      detail = typeof payload?.detail === 'string' ? payload.detail : payload?.detail?.message || payload?.message || text
    } catch {
      /* Keep plain-text errors. */
    }
    throw new Error(detail || '下载失败（HTTP ' + response.status + '）')
  }
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  URL.revokeObjectURL(url)
}

function DownloadButton({ path, filename, label, setNotice }: Props & { path: string; filename: string; label: string }) {
  const [busy, setBusy] = useState(false)
  const download = async () => {
    setBusy(true)
    try {
      await downloadFile(path, filename)
      setNotice({ kind: 'ok', text: filename + ' 已开始下载' })
    } catch (error) {
      setNotice({ kind: 'error', text: error instanceof Error ? error.message : '下载失败' })
    } finally {
      setBusy(false)
    }
  }
  return (
    <Button type="button" variant="outline" disabled={busy} onClick={() => void download()}>
      {busy ? <Loader2 className="animate-spin" /> : <Download />}
      {busy ? '正在下载…' : label}
    </Button>
  )
}

function CopyButton({ value, label, setNotice }: Props & { value: string; label: string }) {
  const [copied, setCopied] = useState(false)
  const timer = useRef<number>(undefined)
  useEffect(() => () => window.clearTimeout(timer.current), [])
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value)
      setCopied(true)
      setNotice({ kind: 'ok', text: label + ' 已复制到剪贴板' })
      window.clearTimeout(timer.current)
      timer.current = window.setTimeout(() => setCopied(false), 2000)
    } catch {
      setNotice({ kind: 'error', text: '复制失败，请手动选择文本复制' })
    }
  }
  return (
    <Button type="button" variant="outline" onClick={() => void copy()}>
      {copied ? <Check className="text-success" /> : <Copy />}
      复制{label}
    </Button>
  )
}

const tools = [
  'check_health',
  'list_models',
  'get_model',
  'generate_image',
  'generate_video',
  'get_task',
  'wait_for_task',
  'get_task_details',
  'list_tasks',
  'cancel_task',
  'retry_task',
]

export function DeveloperPanel({ setNotice }: Props) {
  const origin = window.location.origin
  const mcpUrl = origin + '/mcp'
  const mcpConfigJson = JSON.stringify(
    {
      mcpServers: {
        comfyui2api: {
          type: 'http',
          url: mcpUrl,
          headers: { Authorization: 'Bearer <YOUR_API_KEY>' },
        },
      },
    },
    null,
    2,
  )

  return (
    <div className="min-w-0 space-y-6">
      <header className="space-y-1.5">
        <h2 className="text-2xl font-semibold tracking-tight">开发者</h2>
        <p className="text-sm text-muted-foreground">查看 API 文档，连接 MCP 客户端或导出 Toonflow 适配器。</p>
      </header>
      <div className="divide-y rounded-xl border bg-card text-card-foreground">
        <section className="space-y-4 p-4 sm:p-6">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="min-w-0 space-y-1.5">
              <h3 className="font-semibold">API 文档</h3>
              <p className="break-all text-sm text-muted-foreground">
                服务地址 <code className="select-all">{origin}</code>
              </p>
            </div>
            <CopyButton label="服务地址" value={origin} setNotice={setNotice} />
          </div>
          <div className="flex flex-wrap gap-2">
            <Button asChild>
              <a href="/docs" target="_blank" rel="noreferrer">
                打开 Swagger UI
                <ExternalLink />
              </a>
            </Button>
            <Button variant="outline" asChild>
              <a href="/redoc" target="_blank" rel="noreferrer">
                查看 ReDoc
                <ExternalLink />
              </a>
            </Button>
            <DownloadButton path="/openapi.json" filename="openapi.json" label="下载 openapi.json" setNotice={setNotice} />
          </div>
        </section>
        {renderMcpInstructions(mcpUrl, setNotice, mcpConfigJson)}
        <section className="space-y-4 p-4 sm:p-6">
          <div className="space-y-1.5">
            <h3 className="font-semibold">Toonflow 适配器</h3>
            <p className="max-w-prose text-sm leading-relaxed text-muted-foreground">
              将 TypeScript 文件导入 Toonflow，选择 <code>mediaGateway</code> 并填写服务地址。网关启用身份验证时还需填写 Gateway Token。
            </p>
            <p className="text-sm text-muted-foreground">包含 4 个图片模型和 3 个 H3 视频配置，支持查询、取消任务和下载结果。</p>
          </div>
          <DownloadButton path="/admin/export/toonflow.ts" filename="mediaGateway.ts" label="导出 Toonflow TS" setNotice={setNotice} />
        </section>
      </div>
    </div>
  )
}

function renderMcpInstructions(mcpUrl: string, setNotice: (notice: Notice | null) => void, mcpConfigJson: string) {
  return (
    <section className="min-w-0 space-y-4 p-4 sm:p-6">
      <div className="space-y-1.5">
        <h3 className="font-semibold">MCP 服务</h3>
        <p className="text-sm leading-relaxed text-muted-foreground">
          将配置复制到客户端，把 <code className="break-all">&lt;YOUR_API_KEY&gt;</code> 替换为
          <a
            href="#security"
            className="rounded-sm font-medium text-foreground underline hover:no-underline focus-visible:ring-2 focus-visible:ring-ring"
          >
            安全设置
          </a>
          中的长期 API Key。
        </p>
      </div>
      <div className="grid min-w-0 gap-5 md:grid-cols-2">
        <div className="min-w-0 space-y-4">
          <dl className="space-y-3 text-sm">
            <div>
              <dt className="font-medium">Streamable HTTP</dt>
              <dd className="mt-1 select-all break-all font-mono text-xs leading-5 text-muted-foreground">{mcpUrl}</dd>
            </div>
            <div>
              <dt className="font-medium">旧版 HTTP + SSE</dt>
              <dd className="mt-1 select-all break-all font-mono text-xs leading-5 text-muted-foreground">{mcpUrl}/sse</dd>
            </div>
          </dl>
          <CopyButton label="/mcp 地址" value={mcpUrl} setNotice={setNotice} />
          <p className="text-xs leading-5 text-muted-foreground">
            也可使用 <code className="break-all">X-API-Key: &lt;API Key&gt;</code> 请求头。
          </p>
        </div>
        <div className="min-w-0 space-y-3">
          <pre className="select-all rounded-lg bg-muted/50 p-3 text-xs leading-relaxed whitespace-pre-wrap [overflow-wrap:anywhere]">
            <code>{mcpConfigJson}</code>
          </pre>
          <CopyButton label="MCP 配置 JSON" value={mcpConfigJson} setNotice={setNotice} />
        </div>
      </div>
      <details className="border-t pt-2 text-sm">
        <summary className="cursor-pointer rounded-sm py-2 font-medium focus-visible:ring-2 focus-visible:ring-ring">
          查看内置工具（{tools.length} 项）
        </summary>
        <p className="text-muted-foreground">支持同步等待、进度通知和生成结果的缩略图预览。</p>
        <ul className="mt-3 grid grid-cols-2 gap-2 font-mono text-xs sm:grid-cols-3 xl:grid-cols-4">
          {tools.map((tool) => (
            <li key={tool} className="break-all">
              {tool}
            </li>
          ))}
        </ul>
      </details>
    </section>
  )
}
