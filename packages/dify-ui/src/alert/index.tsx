'use client'

import type * as React from 'react'
import type { IconButtonProps } from '../icon-button'
import { cn } from '../cn'
import { IconButton } from '../icon-button'
import { mergeProps } from '../merge-props'
import { useRender } from '../use-render'

type AlertProps = React.ComponentProps<'div'> & {
  /**
   * The tone of the message, which sets its icon, color, and default `role`.
   */
  type: 'info' | 'success' | 'warning' | 'error'
  /** Changes the padding and content spacing. @default 'sm' */
  size?: 'sm' | 'lg'
}
type AlertTitleProps = useRender.ComponentProps<'div'>
type AlertDescriptionProps = useRender.ComponentProps<'div'>
type AlertActionsProps = React.ComponentProps<'div'>
type AlertCloseProps = Omit<
  IconButtonProps,
  'children' | 'size' | 'variant' | 'tone' | 'aria-label' | 'aria-labelledby'
> & {
  /**
   * Names the close button for assistive technology.
   */
  'aria-label': string
}

/**
 * An in-page status message with a semantic icon and background halo.
 * Renders a `<div>` element.
 *
 * Sets `role="alert"` when `type="error"` and `role="status"` otherwise; pass `role` explicitly
 * when an error is already present on load.
 */
function Alert({ type, size = 'sm', className, children, role, ...props }: AlertProps) {
  return (
    <div
      role={role ?? (type === 'error' ? 'alert' : 'status')}
      data-type={type}
      data-size={size}
      className={cn(
        'group/alert relative flex items-start gap-0.5 overflow-hidden rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg-blur p-2 shadow-xs shadow-shadow-shadow-3 backdrop-blur-[5px] data-[size=lg]:gap-2 data-[size=lg]:p-3.5',
        className,
      )}
      {...props}
    >
      {/* Same type-to-halo and type-to-icon mapping as Toast; change both together. */}
      <div
        aria-hidden="true"
        className={cn(
          'absolute inset-[-0.5px] to-background-gradient-mask-transparent opacity-40',
          size === 'lg' ? 'bg-linear-100 rtl:bg-linear-260' : 'bg-linear-108 rtl:bg-linear-252',
          'group-data-[type=info]/alert:from-components-badge-status-light-normal-halo',
          'group-data-[type=success]/alert:from-components-badge-status-light-success-halo',
          'group-data-[type=warning]/alert:from-components-badge-status-light-warning-halo',
          'group-data-[type=error]/alert:from-components-badge-status-light-error-halo',
        )}
      />
      <div className="relative flex shrink-0 items-center justify-center p-1 group-data-[size=lg]/alert:p-0">
        <span
          aria-hidden="true"
          className={cn(
            'size-4',
            'group-data-[type=info]/alert:i-dify-ui-ri-information-2-fill group-data-[type=info]/alert:text-text-accent',
            'group-data-[type=success]/alert:i-dify-ui-ri-checkbox-circle-fill group-data-[type=success]/alert:text-text-success',
            'group-data-[type=warning]/alert:i-dify-ui-ri-alert-fill group-data-[type=warning]/alert:text-text-warning-secondary',
            'group-data-[type=error]/alert:i-dify-ui-ri-error-warning-fill group-data-[type=error]/alert:text-text-destructive',
          )}
        />
      </div>
      <div className="relative flex min-w-0 flex-1 flex-col gap-0.5 py-1 group-data-[size=lg]/alert:gap-1 group-data-[size=lg]/alert:py-0 has-data-dify-alert-close:pe-6.5">
        {children}
      </div>
    </div>
  )
}

/**
 * A short title that summarizes the alert.
 * Renders a `<div>` element.
 */
function AlertTitle({ className, render, ...props }: AlertTitleProps) {
  return useRender({
    defaultTagName: 'div',
    render,
    props: mergeProps<'div'>(
      {
        className: cn('system-xs-medium wrap-break-word text-text-primary', className),
      },
      props,
    ),
  })
}

/**
 * The supporting text of the alert.
 * Renders a `<div>` element.
 */
function AlertDescription({ className, render, ...props }: AlertDescriptionProps) {
  return useRender({
    defaultTagName: 'div',
    render,
    props: mergeProps<'div'>(
      {
        className: cn('system-xs-regular wrap-break-word text-text-secondary', className),
      },
      props,
    ),
  })
}

/**
 * A wrapping row of actions below the alert title and description.
 * Renders a `<div>` element.
 */
function AlertActions({ className, ...props }: AlertActionsProps) {
  return (
    <div
      className={cn(
        'flex flex-wrap items-start gap-1 pt-1 pb-0.5 group-data-[size=lg]/alert:pt-2 group-data-[size=lg]/alert:pb-0',
        className,
      )}
      {...props}
    />
  )
}

/**
 * A stateless close button for dismissing an alert; callers own visibility state.
 * Renders a `<button>` element.
 */
function AlertClose({ className, 'aria-label': ariaLabel, ...props }: AlertCloseProps) {
  return (
    <IconButton
      aria-label={ariaLabel}
      data-dify-alert-close=""
      size="md"
      className={cn('absolute inset-e-0 top-0', className)}
      {...props}
    >
      <span aria-hidden="true" className="i-dify-ui-ri-close-line size-4" />
    </IconButton>
  )
}

export { Alert, AlertActions, AlertClose, AlertDescription, AlertTitle }
export type {
  AlertActionsProps,
  AlertCloseProps,
  AlertDescriptionProps,
  AlertProps,
  AlertTitleProps,
}
