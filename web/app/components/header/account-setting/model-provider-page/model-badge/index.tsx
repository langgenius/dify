import type { ReactNode } from 'react'
import { Badge } from '@langgenius/dify-ui/badge'

type ModelBadgeProps = {
  className?: string
  children?: ReactNode
}
const ModelBadge = ({ className, children }: ModelBadgeProps) => {
  return <Badge className={className}>{children}</Badge>
}

export default ModelBadge
