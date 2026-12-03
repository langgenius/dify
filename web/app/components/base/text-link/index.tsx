'use client'

import { cn } from '@langgenius/dify-ui/cn'
import { mergeProps } from '@langgenius/dify-ui/merge-props'
import { useRender } from '@langgenius/dify-ui/use-render'
import { useTranslation } from 'react-i18next'

type TextLinkState = {
  external: boolean
}

export type TextLinkProps = useRender.ComponentProps<'a', TextLinkState>

function useLinkElement(
  linkClassName: string,
  { className, render, children, ...props }: TextLinkProps,
) {
  const { t } = useTranslation(['common'])
  const external = props.target === '_blank'

  return useRender({
    defaultTagName: 'a',
    render,
    state: { external },
    props: mergeProps<'a'>(
      {
        className: cn(
          'rounded-sm hover:underline focus-visible:ring-2 focus-visible:ring-state-accent-solid focus-visible:outline-hidden',
          linkClassName,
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

export function TextLink(props: TextLinkProps) {
  return useLinkElement('text-text-accent', props)
}

export function FieldHelpLink(props: TextLinkProps) {
  return useLinkElement('body-xs-regular text-text-accent-secondary', props)
}
