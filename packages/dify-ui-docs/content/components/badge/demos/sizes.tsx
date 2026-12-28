import { Badge } from '@langgenius/dify-ui/badge'

const sizes = [
  { size: 'xs', caption: 'xs · 16px' },
  { size: 'sm', caption: 'sm · 18px' },
  { size: 'md', caption: 'md · 20px' },
] as const

export function BadgeSizesDemo() {
  return (
    <div className="flex flex-wrap items-end gap-6">
      {sizes.map(({ size, caption }) => (
        <div key={size} className="flex flex-col items-center gap-2">
          <Badge size={size}>Beta</Badge>
          <span className="system-xs-regular text-text-tertiary tabular-nums">{caption}</span>
        </div>
      ))}
    </div>
  )
}
