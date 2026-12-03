import { StatusDot } from '@langgenius/dify-ui/status-dot'

export function StatusDotHeroDemo() {
  return (
    <div className="flex w-full max-w-80 items-center justify-between gap-4 rounded-xl border border-divider-subtle bg-components-panel-bg p-4">
      <div className="flex min-w-0 flex-col gap-0.5">
        <span className="truncate system-sm-semibold text-text-primary">Customer support bot</span>
        <span className="truncate system-xs-regular text-text-tertiary">Edited 2 hours ago</span>
      </div>
      <span className="flex shrink-0 items-center gap-1.5 system-xs-medium text-text-secondary">
        <StatusDot status="success" />
        Published
      </span>
    </div>
  )
}
