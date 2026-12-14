'use client'

import { cn } from '@langgenius/dify-ui/cn'
import { mergeProps } from '@langgenius/dify-ui/merge-props'
import { useRender } from '@langgenius/dify-ui/use-render'
import { useTranslation } from 'react-i18next'

type TextLinkState = {
  external: boolean
}

export type TextLinkProps = useRender.ComponentProps<'a', TextLinkState>

export function TextLink({ className, render, children, ...props }: TextLinkProps) {
  const { t } = useTranslation(['common'])
  const external = props.target === '_blank'

  return useRender({
    defaultTagName: 'a',
    render,
    state: { external },
    props: mergeProps<'a'>(
      {
        className: cn(
          'rounded-sm text-text-accent hover:underline focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
          className,
        ),
        rel: external ? 'noopener noreferrer' : undefined,
        children: external ? (
          <>
            {children}
            <span aria-hidden className="shrink-0 whitespace-nowrap">
              {'⁠'}
              <span className="ms-[0.2em] i-ri-arrow-right-up-line inline-block size-[0.9em] align-[-0.1em] rtl:-scale-x-100" />
            </span>
            <span className="sr-only">{` ${t(($) => $['operation.opensInNewTab'], { ns: 'common' })}`}</span>
          </>
        ) : (
          children
        ),
      },
      props,
    ),
  })
}
