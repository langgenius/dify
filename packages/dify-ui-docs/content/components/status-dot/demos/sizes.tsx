import { StatusDot } from '@langgenius/dify-ui/status-dot'

export function StatusDotSizesDemo() {
  return (
    <div className="flex items-center gap-6">
      <span className="flex items-center gap-1 system-2xs-medium text-text-tertiary">
        <StatusDot status="normal" size="small" />
        Syncing
      </span>
      <span className="flex items-center gap-1.5 system-xs-medium text-text-tertiary">
        <StatusDot status="normal" size="medium" />
        Syncing
      </span>
    </div>
  )
}
