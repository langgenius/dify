'use client'
import type { ReactElement } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { mergeProps } from '@langgenius/dify-ui/merge-props'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useRender } from '@langgenius/dify-ui/use-render'
import { useClipboard } from 'foxact/use-clipboard'
import { useTranslation } from 'react-i18next'

type CopyFeedbackState = {
  copied: boolean
}

type CopyFeedbackRenderProps = Omit<
  useRender.ElementProps<'button'>,
  'aria-label' | 'aria-labelledby' | 'children'
> & {
  'aria-label': string
  'aria-labelledby'?: never
  children: ReactElement
}

type CopyFeedbackProps = Omit<
  useRender.ComponentProps<'button', CopyFeedbackState, CopyFeedbackRenderProps>,
  'aria-label' | 'aria-labelledby' | 'children'
> & {
  content: string
  copiedLabel?: string
  copyLabel?: string
  onCopyError?: () => void
}

const defaultRender = (props: CopyFeedbackRenderProps) => <IconButton {...props} />

export function CopyFeedback({
  ref,
  render,
  content,
  copiedLabel,
  copyLabel,
  onCopyError,
  ...otherProps
}: CopyFeedbackProps) {
  const { t } = useTranslation(['common'])
  // Rely on useClipboard's own timer to flip `copied` back to false so the
  // "Copied" tooltip stays visible long enough to be read, matching the
  // KeyValueItem pattern. Do NOT reset on mouse leave.
  const { copied, copy } = useClipboard({ timeout: 2000, onCopyError })

  const tooltipText = copied
    ? (copiedLabel ?? t(($) => $['operation.copied'], { ns: 'common' }))
    : (copyLabel ?? t(($) => $['operation.copy'], { ns: 'common' }))
  /* v8 ignore next -- i18n test mock always returns a non-empty string; runtime fallback is defensive. -- @preserve */
  const safeText = tooltipText || ''

  const icon = (
    <span
      aria-hidden="true"
      className={cn('size-4', copied ? 'i-ri-clipboard-fill' : 'i-ri-clipboard-line')}
    />
  )

  const resolvedRender: useRender.RenderProp<CopyFeedbackState> =
    render === undefined || typeof render === 'function'
      ? (buttonProps, state) => {
          const {
            'aria-label': ariaLabel,
            'aria-labelledby': _ariaLabelledBy,
            children: _children,
            ...rest
          } = buttonProps
          const renderFn = render ?? defaultRender
          return renderFn(
            {
              ...rest,
              'aria-label': ariaLabel ?? safeText,
              children: icon,
            },
            state,
          )
        }
      : render

  const button = useRender({
    defaultTagName: 'button',
    render: resolvedRender,
    ref,
    state: { copied },
    props: mergeProps<'button'>(
      {
        'aria-label': safeText,
        onClick: () => {
          void copy(content)
        },
        children: icon,
      },
      otherProps,
    ),
  })

  return (
    <Tooltip>
      <TooltipTrigger closeOnClick={false} render={button} />
      <TooltipContent>{safeText}</TooltipContent>
    </Tooltip>
  )
}
