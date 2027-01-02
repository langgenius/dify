'use client'

import type { NonNullableVariantProps } from '../internal/variant-props'
import { cva } from 'class-variance-authority'
import * as React from 'react'
import { cn } from '../cn'
import { checkedControlFocusClassName, focusRingClassName } from '../internal/focus'
import { mergeProps } from '../merge-props'
import { useRender } from '../use-render'

const textLinkVariants = cva(
  'rounded-xs text-text-accent decoration-1 underline-offset-[0.2em] active:opacity-80',
  {
    variants: {
      /**
       * When the underline is shown.
       * Use `'always'` inside prose and `'hover'` for standalone UI links.
       * @default 'always'
       */
      underline: {
        always: [
          checkedControlFocusClassName,
          'underline decoration-text-accent/70 hover:decoration-current hover:decoration-2 focus-visible:decoration-current data-popup-open:decoration-current data-popup-open:decoration-2',
        ],
        hover: [focusRingClassName, 'no-underline hover:underline data-popup-open:underline'],
      },
    },
    defaultVariants: {
      underline: 'always',
    },
  },
)

type TextLinkState = {
  external: boolean
}

type TextLinkVariantProps = NonNullableVariantProps<typeof textLinkVariants>

type TextLinkProps = useRender.ComponentProps<'a', TextLinkState> &
  TextLinkVariantProps & {
    /**
     * Whether to show the external arrow and mark the link with `data-external`.
     * Defaults to `true` when `target="_blank"`.
     */
    external?: boolean
    /**
     * Text announced to assistive technology when `target="_blank"`.
     * Pass an empty string to omit it.
     * @default '(opens in a new tab)'
     */
    newTabLabel?: string
  }

function mergeRel(rel: string | undefined, required: readonly string[]) {
  const tokens = (rel ?? '').split(/\s+/u).filter(Boolean)
  const seen = new Set(tokens.map((token) => token.toLowerCase()))

  for (const token of required) {
    if (!seen.has(token)) {
      tokens.push(token)
      seen.add(token)
    }
  }

  return tokens.join(' ')
}

/**
 * A navigation link for prose and standalone UI surfaces.
 * Renders an `<a>` element.
 */
function TextLink({
  className,
  render,
  children,
  underline,
  external,
  newTabLabel = '(opens in a new tab)',
  target,
  rel,
  ...props
}: TextLinkProps) {
  const opensNewTab = target === '_blank'
  const isExternal = external ?? opensNewTab
  const resolvedRel = opensNewTab ? mergeRel(rel, ['noopener', 'noreferrer']) : rel
  const showNewTabLabel = opensNewTab && newTabLabel.length > 0

  const content =
    isExternal || showNewTabLabel ? (
      <React.Fragment>
        {children}
        {isExternal && (
          <span aria-hidden="true" className="shrink-0 whitespace-nowrap">
            {'\u2060'}
            <span className="ms-[0.2em] i-dify-ui-ri-arrow-right-up-line inline-block size-[0.9em] align-[-0.1em] rtl:-scale-x-100 forced-colors:text-[LinkText] forced-colors:forced-color-adjust-none" />
          </span>
        )}
        {showNewTabLabel && <span className="sr-only">{` ${newTabLabel}`}</span>}
      </React.Fragment>
    ) : (
      children
    )

  return useRender({
    defaultTagName: 'a',
    render,
    state: { external: isExternal },
    props: mergeProps<'a'>(
      {
        className: cn(textLinkVariants({ underline }), className),
        target,
        rel: resolvedRel,
        children: content,
      },
      props,
    ),
  })
}

export { TextLink }

export type { TextLinkProps }
