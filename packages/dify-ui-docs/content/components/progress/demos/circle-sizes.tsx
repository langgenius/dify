import { ProgressCircle } from '@langgenius/dify-ui/progress'

const sizes = [
  { size: 'small', pixels: '12px' },
  { size: 'medium', pixels: '16px' },
  { size: 'large', pixels: '20px' },
] as const

export function ProgressCircleSizesDemo() {
  return (
    <div className="flex flex-wrap items-end gap-8">
      {sizes.map(({ size, pixels }) => (
        <div key={size} className="flex flex-col items-center gap-2">
          <ProgressCircle value={65} size={size} aria-label={`Indexing progress (${size})`} />
          <span className="system-xs-regular text-text-tertiary tabular-nums">
            {size} · {pixels}
          </span>
        </div>
      ))}
    </div>
  )
}
