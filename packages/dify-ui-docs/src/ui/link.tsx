import type * as React from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { Link } from '@tanstack/react-router'
import { isExternalHref, resolveDocHref } from '../site/links'
import { focusRingClassName } from './focus'

const textLinkClassName = cn(
  'rounded-xs wrap-break-word text-text-accent underline decoration-text-accent/70 decoration-1 underline-offset-[0.2em] hover:decoration-current hover:decoration-2 focus-visible:decoration-current active:opacity-80',
  focusRingClassName,
)

function mergeRel(rel: string | undefined, required: string[]) {
  const tokens = new Set((rel ?? '').split(/\s+/).filter(Boolean))
  for (const token of required) tokens.add(token)
  return Array.from(tokens).join(' ')
}

type TextLinkProps = React.ComponentProps<'a'>

function TextLink({ href = '', className, children, target, rel, ...props }: TextLinkProps) {
  const opensNewTab = target === '_blank'
  const resolvedRel = opensNewTab ? mergeRel(rel, ['noopener', 'noreferrer']) : rel
  const location = resolveDocHref(href)
  if (location) {
    return (
      <Link
        to={location.to}
        params={location.params}
        hash={location.hash}
        target={target}
        rel={resolvedRel}
        className={cn(textLinkClassName, className)}
        {...props}
      >
        {children}
        {opensNewTab && <span className="sr-only"> (opens in a new tab)</span>}
      </Link>
    )
  }
  const external = isExternalHref(href)
  return (
    <a
      href={href}
      target={target}
      rel={resolvedRel}
      className={cn(textLinkClassName, className)}
      {...props}
    >
      {children}
      {external && (
        <span aria-hidden="true" className="whitespace-nowrap">
          {'\u2060'}
          <span className="ms-0.5 i-ri-arrow-right-up-line inline-block size-3.5 align-[-0.125em] rtl:-scale-x-100" />
        </span>
      )}
      {opensNewTab && <span className="sr-only"> (opens in a new tab)</span>}
    </a>
  )
}

export { TextLink, textLinkClassName }
