import { StatusDot } from '@langgenius/dify-ui/status-dot'

const sizes = [
  { size: 'small', pixels: '6px', textClassName: 'gap-1 system-2xs-medium' },
  { size: 'medium', pixels: '8px', textClassName: 'gap-1.5 system-xs-medium' },
] as const

export function StatusDotSizesDemo() {
  return (
    <div className="flex flex-wrap items-end gap-8">
      {sizes.map(({ size, pixels, textClassName }) => (
        <div key={size} className="flex flex-col items-center gap-2">
          <span className={`flex items-center text-text-secondary ${textClassName}`}>
            <StatusDot status="normal" size={size} />
            Syncing
          </span>
          <span className="system-xs-regular text-text-tertiary tabular-nums">
            {size} · {pixels}
          </span>
        </div>
      ))}
    </div>
  )
}
