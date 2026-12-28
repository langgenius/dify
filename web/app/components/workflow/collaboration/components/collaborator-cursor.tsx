import type { CSSProperties } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { PointerArrow } from '@/app/components/base/pointer-arrow'

type CollaboratorCursorProps = {
  name: string
  color: string
  className?: string
  style?: CSSProperties
}

/**
 * A remote collaborator's pointer and name tag. The caller positions it; the
 * pointer tip sits at the element's top-left corner.
 */
export function CollaboratorCursor({ name, color, className, style }: CollaboratorCursorProps) {
  return (
    <div dir="ltr" className={cn('pointer-events-none', className)} style={style}>
      <PointerArrow color={color} />
      <div
        className="absolute inset-s-[13.5px] top-[17.5px] max-w-30 truncate rounded-sm border-[0.5px] border-divider-regular px-1.25 py-0.75 system-2xs-medium text-white shadow-md backdrop-blur-[5px]"
        style={{ backgroundColor: color }}
      >
        <span dir="auto">{name}</span>
      </div>
    </div>
  )
}
