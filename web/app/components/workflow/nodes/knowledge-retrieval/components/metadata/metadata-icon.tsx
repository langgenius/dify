import { cn } from '@langgenius/dify-ui/cn'
import { memo } from 'react'
import { MetadataFilteringVariableType } from '@/app/components/workflow/nodes/knowledge-retrieval/types'

type MetadataIconProps = {
  type?: MetadataFilteringVariableType
  className?: string
}
const MetadataIcon = ({ type, className }: MetadataIconProps) => {
  return (
    <>
      {(type === MetadataFilteringVariableType.string ||
        type === MetadataFilteringVariableType.select) && (
        <span aria-hidden="true" className={cn('i-ri-text-snippet size-3.5', className)} />
      )}
      {type === MetadataFilteringVariableType.number && (
        <span aria-hidden="true" className={cn('i-ri-hashtag size-3.5', className)} />
      )}
      {type === MetadataFilteringVariableType.time && (
        <span aria-hidden="true" className={cn('i-ri-time-line size-3.5', className)} />
      )}
    </>
  )
}

export default memo(MetadataIcon)
