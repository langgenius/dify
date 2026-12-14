import { Badge } from '@langgenius/dify-ui/badge'
import { Button } from '@langgenius/dify-ui/button'

export function BadgeOnSurfaceDemo() {
  return (
    <div className="flex flex-wrap items-center gap-3">
      <Button variant="primary">
        Publish
        <Badge tone="on-surface" size="xs">
          12
        </Badge>
      </Button>
      <Button>
        Drafts
        <Badge size="xs">12</Badge>
      </Button>
    </div>
  )
}
