'use client'
import { CheckboxSkeleton } from '@langgenius/dify-ui/checkbox'
import { memo } from 'react'
import Placeholder from '../../card/base/placeholder'

const Loading = () => {
  return (
    <div className="flex items-center space-x-2">
      <CheckboxSkeleton className="shrink-0" />
      <Placeholder className="grow" />
    </div>
  )
}

export default memo(Loading)
