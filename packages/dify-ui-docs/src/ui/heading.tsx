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
    <Tag id={id} tabIndex={-1} className={cn('relative outline-hidden', className)} {...props}>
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
          className="pointer-events-none absolute inset-e-full top-[0.5lh] me-2 i-ri-link hidden size-4 -translate-y-1/2 text-text-quaternary opacity-0 group-hover/anchor:opacity-100 group-focus-visible/anchor:opacity-100 sm:[@media(hover:hover)]:block"
        />
      </a>
    </Tag>
  )
}

export { HeadingAnchor }
