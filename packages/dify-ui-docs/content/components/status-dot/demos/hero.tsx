import { StatusDot } from '@langgenius/dify-ui/status-dot'

export function StatusDotHeroDemo() {
  return (
    <span className="inline-flex items-center gap-1.5 system-sm-medium text-text-secondary">
      <StatusDot status="success" />
      Published
    </span>
  )
}
