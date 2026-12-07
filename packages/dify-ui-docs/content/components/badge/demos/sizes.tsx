import { Badge } from '@langgenius/dify-ui/badge'

export function BadgeSizesDemo() {
  return (
    <div className="flex flex-wrap items-center gap-3">
      <Badge size="xs" className="tabular-nums">
        12
      </Badge>
      <Badge size="sm">Beta</Badge>
      <Badge size="md">Enterprise</Badge>
    </div>
  )
}
