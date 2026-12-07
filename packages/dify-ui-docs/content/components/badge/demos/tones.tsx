import type { BadgeTone } from '@langgenius/dify-ui/badge'
import { Badge } from '@langgenius/dify-ui/badge'

const items: { name: string; tone: Exclude<BadgeTone, 'on-surface'>; label: string }[] = [
  { name: 'Knowledge retrieval', tone: 'neutral', label: 'v1.4.0' },
  { name: 'Hybrid search', tone: 'accent', label: 'Recommended' },
  { name: 'OAuth connection', tone: 'success', label: 'Verified' },
  { name: 'Legacy agent', tone: 'warning', label: 'Deprecated' },
  { name: 'Custom metric', tone: 'destructive', label: 'Invalid' },
]

export function BadgeTonesDemo() {
  return (
    <ul className="flex w-full max-w-72 flex-col gap-2">
      {items.map((item) => (
        <li key={item.name} className="flex items-center justify-between gap-4">
          <span className="min-w-0 truncate system-sm-regular text-text-secondary">
            {item.name}
          </span>
          <Badge tone={item.tone}>{item.label}</Badge>
        </li>
      ))}
    </ul>
  )
}
