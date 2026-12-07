import { Badge } from '@langgenius/dify-ui/badge'
import { Button } from '@langgenius/dify-ui/button'

export function BadgeOnSurfaceDemo() {
  return (
    <div className="flex flex-wrap items-center gap-3">
      <Button variant="primary">
        Publish changes
        <Badge tone="on-surface" size="xs" className="tabular-nums">
          21
        </Badge>
      </Button>
      <Button>
        Review drafts
        <Badge size="xs" className="tabular-nums">
          21
        </Badge>
      </Button>
    </div>
  )
}
