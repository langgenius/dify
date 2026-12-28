import { Badge } from '@langgenius/dify-ui/badge'

export function BadgeHeroDemo() {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Badge>Beta</Badge>
      <Badge tone="accent">New</Badge>
      <Badge tone="warning">Deprecated</Badge>
    </div>
  )
}
