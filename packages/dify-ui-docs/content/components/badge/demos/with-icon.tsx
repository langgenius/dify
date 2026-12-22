import { Badge } from '@langgenius/dify-ui/badge'

export function BadgeWithIconDemo() {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Badge tone="success">
        <span aria-hidden="true" className="i-ri-checkbox-circle-fill size-3 shrink-0" />
        Verified
      </Badge>
      <Badge>
        <span aria-hidden="true" className="i-ri-external-link-line size-3 shrink-0" />
        External
      </Badge>
    </div>
  )
}
