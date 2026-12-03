import type * as React from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { Link } from '@tanstack/react-router'
import { isExternalHref, resolveDocHref } from '../site/links'
import { focusRingClassName } from './focus'

const textLinkClassName = cn(
  'rounded-xs text-text-accent underline-offset-2 hover:underline',
  focusRingClassName,
)

type TextLinkProps = React.ComponentProps<'a'>

function TextLink({ href = '', className, children, ...props }: TextLinkProps) {
  const location = resolveDocHref(href)
  if (location?.to === '/$section/$slug') {
    return (
      <Link
        to={location.to}
        params={location.params}
        hash={location.hash}
        className={cn(textLinkClassName, className)}
        {...props}
      >
        {children}
      </Link>
    )
  }
  if (location?.to === '/') {
    return (
      <Link
        to={location.to}
        hash={location.hash}
        className={cn(textLinkClassName, className)}
        {...props}
      >
        {children}
      </Link>
    )
  }
  const external = isExternalHref(href)
  return (
    <a href={href} className={cn(textLinkClassName, className)} {...props}>
      {children}
      {external && (
        <span
          aria-hidden="true"
          className="ms-0.5 i-ri-arrow-right-up-line inline-block size-3.5 align-[-0.125em]"
        />
      )}
    </a>
  )
}

export { TextLink, textLinkClassName }
