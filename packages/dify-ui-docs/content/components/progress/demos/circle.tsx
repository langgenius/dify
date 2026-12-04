import type { ProgressCircleProps } from '@langgenius/dify-ui/progress'
import { ProgressCircle } from '@langgenius/dify-ui/progress'

const files: {
  name: string
  value: number | null
  color: NonNullable<ProgressCircleProps['color']>
  status: string
}[] = [
  { name: 'pricing-faq.md', value: 35, color: 'blue', status: 'Embedding' },
  { name: 'release-notes.pdf', value: null, color: 'gray', status: 'Queued' },
  { name: 'contracts-2025.zip', value: 50, color: 'warning', status: 'Retrying' },
  { name: 'scan-0042.png', value: 60, color: 'error', status: 'Failed' },
]

export function ProgressCircleDemo() {
  return (
    <ul className="flex w-full max-w-80 flex-col gap-2">
      {files.map((file) => (
        <li key={file.name} className="flex items-center gap-2">
          <ProgressCircle
            value={file.value}
            color={file.color}
            size="medium"
            aria-label={`${file.status} ${file.name}`}
          />
          <span className="min-w-0 flex-1 truncate system-sm-regular text-text-secondary">
            {file.name}
          </span>
          <span className="shrink-0 system-xs-regular text-text-tertiary">{file.status}</span>
        </li>
      ))}
    </ul>
  )
}
