import type { StatusDotStatus } from '@langgenius/dify-ui/status-dot'
import { StatusDot } from '@langgenius/dify-ui/status-dot'

const nodes: { name: string; status: StatusDotStatus; label: string }[] = [
  { name: 'Knowledge retrieval', status: 'success', label: 'Succeeded' },
  { name: 'HTTP request', status: 'warning', label: 'Retried twice' },
  { name: 'Code', status: 'error', label: 'Failed' },
  { name: 'LLM', status: 'normal', label: 'Running' },
  { name: 'Template', status: 'disabled', label: 'Skipped' },
]

export function StatusDotStatusesDemo() {
  return (
    <ul className="flex w-full max-w-72 flex-col gap-2">
      {nodes.map((node) => (
        <li key={node.name} className="flex items-center justify-between gap-4">
          <span className="min-w-0 truncate system-sm-regular text-text-secondary">
            {node.name}
          </span>
          <span className="flex shrink-0 items-center gap-1.5 system-xs-medium text-text-tertiary">
            <StatusDot status={node.status} />
            {node.label}
          </span>
        </li>
      ))}
    </ul>
  )
}
