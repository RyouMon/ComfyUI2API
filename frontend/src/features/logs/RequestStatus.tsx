import { stateLabel } from '@/lib/api'
import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils'

export function RequestStatus({ status }: { status: string }) {
  return (
    <Badge
      variant={status === 'failed' ? 'destructive' : 'secondary'}
      className={cn(status === 'completed' && 'border-success-border bg-success-surface text-success')}
    >
      {stateLabel(status)}
    </Badge>
  )
}
