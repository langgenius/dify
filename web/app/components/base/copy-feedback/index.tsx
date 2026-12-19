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

function adaptRender(
  render: CopyFeedbackProps['render'],
  ariaLabel: string,
  icon: ReactElement,
): useRender.RenderProp<CopyFeedbackState> {
  if (render !== undefined && typeof render !== 'function') return render

  const renderFn = render ?? defaultRender
  const adapted: useRender.RenderProp<CopyFeedbackState> = (buttonProps, state) => {
    const {
      'aria-label': _ariaLabel,
      'aria-labelledby': _ariaLabelledBy,
      children: _children,
      ...rest
    } = buttonProps
    return renderFn({ ...rest, 'aria-label': ariaLabel, children: icon }, state)
  }

  // Preserve the caller's function name so Base UI's dev check still flags `render={Component}`.
  if (process.env.NODE_ENV !== 'production' && renderFn.name)
    Object.defineProperty(adapted, 'name', { value: renderFn.name })

  return adapted
}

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

  const button = useRender({
    defaultTagName: 'button',
    render: adaptRender(render, safeText, icon),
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
