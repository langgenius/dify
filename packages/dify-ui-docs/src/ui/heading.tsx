import type * as React from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { focusRingClassName } from './focus'

type HeadingLevel = 'h2' | 'h3' | 'h4'

type HeadingAnchorProps = React.ComponentProps<'h2'> & {
  as: HeadingLevel
}

function HeadingAnchor({ as: Tag, id, children, ...props }: HeadingAnchorProps) {
  if (!id) return <Tag {...props}>{children}</Tag>
  return (
    <Tag id={id} {...props}>
      <a href={`#${id}`} className={cn('group/anchor rounded-xs text-inherit', focusRingClassName)}>
        {children}
        <span
          aria-hidden="true"
          className="ms-2 text-text-quaternary opacity-0 group-hover/anchor:opacity-100 group-focus-visible/anchor:opacity-100"
        >
          #
        </span>
      </a>
    </Tag>
  )
}

export { HeadingAnchor }
