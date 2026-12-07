import { Badge } from '@langgenius/dify-ui/badge'

const sizes = [
  { size: 'xs', caption: 'xs · 16px', label: '12' },
  { size: 'sm', caption: 'sm · 18px', label: 'Beta' },
  { size: 'md', caption: 'md · 20px', label: 'Enterprise' },
] as const

export function BadgeSizesDemo() {
  return (
    <div className="flex flex-wrap items-end gap-6">
      {sizes.map((item) => (
        <div key={item.size} className="flex flex-col items-center gap-2">
          <Badge size={item.size}>{item.label}</Badge>
          <span className="system-xs-regular text-text-tertiary">{item.caption}</span>
        </div>
      ))}
    </div>
  )
}
