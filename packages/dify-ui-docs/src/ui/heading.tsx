import type * as React from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { focusRingClassName } from './focus'

type HeadingLevel = 'h2' | 'h3' | 'h4'

type HeadingAnchorProps = React.ComponentProps<'h2'> & {
  as: HeadingLevel
}

function HeadingAnchor({ as: Tag, id, className, children, ...props }: HeadingAnchorProps) {
  if (!id) {
    return (
      <Tag className={className} {...props}>
        {children}
      </Tag>
    )
  }
  return (
    <Tag id={id} tabIndex={-1} className={cn('outline-hidden', className)} {...props}>
      <a
        href={`#${id}`}
        className={cn(
          'group/anchor rounded-xs text-inherit underline-offset-[0.2em] hover:underline hover:decoration-divider-deep',
          focusRingClassName,
        )}
      >
        {children}
        <span
          aria-hidden="true"
          className="ms-2 text-text-tertiary opacity-0 group-hover/anchor:text-text-accent group-hover/anchor:opacity-100 group-focus-visible/anchor:text-text-accent group-focus-visible/anchor:opacity-100 [@media(hover:none)]:opacity-100"
        >
          #
        </span>
      </a>
    </Tag>
  )
}

export { HeadingAnchor }
