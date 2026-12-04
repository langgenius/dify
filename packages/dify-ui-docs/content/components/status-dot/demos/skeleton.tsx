import { StatusDot, StatusDotSkeleton } from '@langgenius/dify-ui/status-dot'

export function StatusDotSkeletonDemo() {
  return (
    <ul className="flex w-full max-w-72 flex-col gap-2">
      <li className="flex items-center justify-between gap-4">
        <span className="min-w-0 truncate system-sm-regular text-text-secondary">Web app</span>
        <span className="flex shrink-0 items-center gap-1.5 system-xs-medium text-text-secondary">
          <StatusDot status="success" />
          In service
        </span>
      </li>
      <li className="flex items-center justify-between gap-4">
        <span className="min-w-0 truncate system-sm-regular text-text-secondary">
          Backend service API
        </span>
        <span className="flex shrink-0 items-center gap-1.5 system-xs-medium text-text-tertiary">
          <StatusDotSkeleton className="animate-pulse motion-reduce:animate-none" />
          Checking
        </span>
      </li>
    </ul>
  )
}
