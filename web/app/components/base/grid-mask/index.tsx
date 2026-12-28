import { cn } from '@langgenius/dify-ui/cn'
import gridBgUrl from './Grid.svg'

type GridMaskProps = {
  children: React.ReactNode
  wrapperClassName?: string
  canvasClassName?: string
  gradientClassName?: string
}
const GridMask = ({
  children,
  wrapperClassName,
  canvasClassName,
  gradientClassName,
}: GridMaskProps) => {
  return (
    <div className={cn('relative bg-saas-background', wrapperClassName)}>
      <div
        className={cn(
          'absolute inset-0 z-0 size-full bg-position-[0_0] bg-repeat opacity-70',
          canvasClassName,
        )}
        style={{ backgroundImage: `url(${gridBgUrl})` }}
      />
      <div
        className={cn(
          'absolute z-1 size-full rounded-lg bg-grid-mask-background',
          gradientClassName,
        )}
      />
      <div className="relative z-2">{children}</div>
    </div>
  )
}

export default GridMask
