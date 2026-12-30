import { cn } from '@/lib/utils'

// Original workflow-node silhouette; not the Comfy/ComfyUI trademark or a traced derivative.
export function AppMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 36 36" role="img" aria-label="ComfyUI2API 节点图标" className={cn('size-9 shrink-0', className)} fill="none">
      <rect width="36" height="36" rx="10" className="fill-primary" />
      <path d="M13 12h5a5 5 0 0 1 5 5v7M13 24h10" className="stroke-primary-foreground" strokeWidth="2.5" strokeLinecap="round" />
      <rect x="8" y="8" width="9" height="8" rx="2.3" className="fill-primary-foreground" />
      <rect x="8" y="21" width="7" height="7" rx="2" className="fill-primary-foreground" />
      <rect x="20" y="20" width="8" height="8" rx="2.3" className="fill-primary-foreground" />
    </svg>
  )
}
