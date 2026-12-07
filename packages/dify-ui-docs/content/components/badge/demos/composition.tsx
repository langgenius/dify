import { Badge } from '@langgenius/dify-ui/badge'
import { StatusDot } from '@langgenius/dify-ui/status-dot'

export function BadgeCompositionDemo() {
  return (
    <div className="flex flex-wrap items-center gap-3">
      <Badge tone="accent">
        <span aria-hidden="true" className="i-ri-sparkling-line size-3" />
        AI summary
      </Badge>
      <span className="relative inline-flex">
        <Badge>0.4.2</Badge>
        <StatusDot status="error" size="small" className="absolute -inset-e-0.5 -top-0.5" />
      </span>
    </div>
  )
}
