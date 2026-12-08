import type { BadgeTone } from '@langgenius/dify-ui/badge'
import { Badge } from '@langgenius/dify-ui/badge'

const tones: { tone: Exclude<BadgeTone, 'on-surface'>; label: string }[] = [
  { tone: 'neutral', label: 'Neutral' },
  { tone: 'accent', label: 'Accent' },
  { tone: 'success', label: 'Success' },
  { tone: 'warning', label: 'Warning' },
  { tone: 'destructive', label: 'Destructive' },
]

export function BadgeTonesDemo() {
  return (
    <div className="flex flex-wrap items-center gap-2">
      {tones.map(({ tone, label }) => (
        <Badge key={tone} tone={tone}>
          {label}
        </Badge>
      ))}
    </div>
  )
}
