import type { ComponentProps } from 'react'
import { cn } from '@langgenius/dify-ui/cn'

type SkeletonProps = ComponentProps<'div'>

export const SkeletonContainer = (props: SkeletonProps) => {
  const { className, children, ...rest } = props
  return (
    <div className={cn('flex flex-col gap-1', className)} {...rest}>
      {children}
    </div>
  )
}

export const SkeletonRow = (props: SkeletonProps) => {
  const { className, children, ...rest } = props
  return (
    <div className={cn('flex items-center gap-2', className)} {...rest}>
      {children}
    </div>
  )
}

export const SkeletonRectangle = (props: SkeletonProps) => {
  const { className, children, ...rest } = props
  return (
    <div className={cn('my-1 h-2 rounded-xs bg-text-quaternary opacity-20', className)} {...rest}>
      {children}
    </div>
  )
}

export const SkeletonPoint = (props: SkeletonProps) => {
  const { className, ...rest } = props
  return (
    <div className={cn('text-xs font-medium text-text-quaternary', className)} {...rest}>
      ·
    </div>
  )
}
/**
 * Usage
 * <SkeletonContainer>
 *  <SkeletonRow>
 *    <SkeletonRectangle className="w-96" />
 *    <SkeletonPoint />
 *    <SkeletonRectangle className="w-96" />
 *  </SkeletonRow>
 *  <SkeletonRow>
 *    <SkeletonRectangle className="w-96" />
 *  </SkeletonRow>
 * <SkeletonRow>
 */
