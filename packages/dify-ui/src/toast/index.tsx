'use client'

import type {
  ToastManager as BaseToastManager,
  ToastManagerAddOptions,
  ToastManagerUpdateOptions,
} from '@base-ui/react/toast'
import type * as React from 'react'
import type { ButtonProps } from '../button'
import type { TextDirection } from '../direction-provider'
import { Toast as BaseToast } from '@base-ui/react/toast'
import { Button } from '../button'
import { cn } from '../cn'
import { useDirection } from '../direction-provider'
import { iconButtonVariants } from '../icon-button'
import { focusRingClassName } from '../internal/focus'

type ToastData = Record<string, never>
// `loading` is reserved for `promise`, which resolves it into `success` or `error`.
type ToastType = 'success' | 'error' | 'warning' | 'info'

type ToastLabels = {
  /**
   * The accessible name of the notifications region.
   * @default 'Notifications'
   */
  notifications: string
  /**
   * The accessible name of the button that closes a toast.
   * @default 'Close notification'
   */
  close: string
}

const defaultLabels: ToastLabels = {
  notifications: 'Notifications',
  close: 'Close notification',
}

type ToastActionProps = React.ComponentProps<'button'> & Pick<ButtonProps, 'variant'>

type ToastAddOptions = Omit<
  ToastManagerAddOptions<ToastData>,
  'data' | 'positionerProps' | 'type'
> & {
  /**
   * Props for the action button, including its `variant`.
   */
  actionProps?: ToastActionProps
  /**
   * The tone of the toast, which sets its icon and color.
   */
  type?: ToastType
}

type ToastUpdateOptions = Omit<
  ToastManagerUpdateOptions<ToastData>,
  'data' | 'positionerProps' | 'type'
> & {
  /**
   * Props for the action button, including its `variant`.
   */
  actionProps?: ToastActionProps
  /**
   * The tone of the toast, which sets its icon and color.
   */
  type?: ToastType
}

// Every toast carries a tone: the callable form takes it as an option, the shortcuts fix it.
type TypedToastOptions = Omit<ToastAddOptions, 'title' | 'type'>
type ToastOptions = TypedToastOptions & {
  /**
   * The tone of the toast, which sets its icon and color.
   */
  type: ToastType
}

type ToastPromiseResultOption<Value> =
  | string
  | ToastUpdateOptions
  | ((value: Value) => string | ToastUpdateOptions)

type ToastPromiseOptions<Value> = {
  /**
   * The title or options of the toast shown while the promise is pending.
   * Pass an `id` to update an existing toast in place.
   */
  loading: string | Omit<ToastAddOptions, 'type'>
  /**
   * The toast shown when the promise resolves.
   * A function receives the resolved value.
   */
  success: ToastPromiseResultOption<Value>
  /**
   * The toast shown when the promise rejects.
   * A function receives the rejection reason.
   */
  error: ToastPromiseResultOption<unknown>
}

type ToasterSide = 'top' | 'bottom'

type ToasterProps = Pick<BaseToast.Provider.Props, 'timeout' | 'limit'> & {
  /**
   * The manager from `createToastManager()` that `createToast` adds toasts to.
   */
  toastManager: ToastManager
  /**
   * The vertical edge of the viewport where notifications anchor and stack.
   * @default 'top'
   */
  side?: ToasterSide
  /**
   * Accessible names for the notifications region and close button, usually translated strings.
   * Missing entries fall back to English.
   */
  labels?: Partial<ToastLabels>
}

type ToastDismiss = (toastId?: string) => void
type ToastCall = (title: React.ReactNode, options: ToastOptions) => string
type TypedToastCall = (title: React.ReactNode, options?: TypedToastOptions) => string

type ToastApi = {
  (title: React.ReactNode, options: ToastOptions): string
  /**
   * Shows a success toast and returns its ID.
   */
  success: TypedToastCall
  /**
   * Shows an error toast and returns its ID.
   */
  error: TypedToastCall
  /**
   * Shows a warning toast and returns its ID.
   */
  warning: TypedToastCall
  /**
   * Shows an info toast and returns its ID.
   */
  info: TypedToastCall
  /**
   * Closes the toast with the given ID, or every toast when no ID is passed.
   */
  dismiss: ToastDismiss
  /**
   * Updates the toast with the given ID.
   */
  update: (toastId: string, options: ToastUpdateOptions) => void
  /**
   * Shows a loading toast that becomes a success or error toast when the promise settles.
   * Returns a promise that settles with the same result.
   */
  promise: <Value>(
    promiseValue: Promise<Value>,
    options: ToastPromiseOptions<Value>,
  ) => Promise<Value>
}

type ToastManager = BaseToastManager<ToastData>

// Base UI reads a bare string as the description; this API reads it as the title.
function toTitleOptions<Options extends object>(
  option: string | Options,
): Options | { title: string } {
  return typeof option === 'string' ? { title: option } : option
}

function toTitleResultOption<Value>(option: ToastPromiseResultOption<Value>) {
  return typeof option === 'function'
    ? (value: Value) => toTitleOptions(option(value))
    : toTitleOptions(option)
}

/**
 * Creates the toast API for a manager.
 * Call it with a title and a `type`, or use a shortcut such as `toast.success(title)`.
 */
function createToast(manager: ToastManager): ToastApi {
  const addToast = (options: ToastAddOptions) => manager.add(options)
  const showToast: ToastCall = (title, options) =>
    addToast({
      ...options,
      title,
    })

  const dismissToast: ToastDismiss = (toastId) => {
    manager.close(toastId)
  }

  const createTypedToast = (type: ToastType): TypedToastCall => {
    return (title, options) =>
      addToast({
        ...options,
        title,
        type,
      })
  }

  const updateToast = (toastId: string, options: ToastUpdateOptions) => {
    manager.update(toastId, options)
  }

  const promiseToast = <Value,>(
    promiseValue: Promise<Value>,
    options: ToastPromiseOptions<Value>,
  ) =>
    manager.promise(promiseValue, {
      loading: toTitleOptions(options.loading),
      success: toTitleResultOption(options.success),
      error: toTitleResultOption(options.error),
    })

  return Object.assign(showToast, {
    success: createTypedToast('success'),
    error: createTypedToast('error'),
    warning: createTypedToast('warning'),
    info: createTypedToast('info'),
    dismiss: dismissToast,
    update: updateToast,
    promise: promiseToast,
  })
}

/**
 * Creates a toast manager to pass to both `Toaster` and `createToast`.
 */
function createToastManager(): ToastManager {
  return BaseToast.createToastManager<ToastData>()
}

function ToastCard({
  toast: toastItem,
  direction,
  side,
  closeLabel,
}: {
  toast: BaseToast.Root.ToastObject<ToastData>
  direction: TextDirection
  side: ToasterSide
  closeLabel: string
}) {
  const inlineSwipeDirection = direction === 'rtl' ? 'left' : 'right'
  const verticalSwipeDirection = side === 'bottom' ? 'down' : 'up'

  return (
    <BaseToast.Root
      toast={toastItem}
      data-side={side}
      swipeDirection={[verticalSwipeDirection, inlineSwipeDirection]}
      className={cn(
        focusRingClassName,
        'group/toast pointer-events-auto absolute inset-s-0 w-full cursor-default rounded-xl select-none',
        'data-[side=top]:top-0 data-[side=top]:origin-top data-[side=top]:[--toast-direction:1] data-[side=top]:after:bottom-full',
        'data-[side=bottom]:bottom-0 data-[side=bottom]:origin-bottom data-[side=bottom]:[--toast-direction:-1] data-[side=bottom]:after:top-full',
        '[--toast-current-height:var(--toast-frontmost-height,var(--toast-height))] [--toast-expanded-offset-y:calc(var(--toast-swipe-movement-y)+(var(--toast-direction)*(var(--toast-offset-y)+(var(--toast-index)*var(--toast-gap)))))] [--toast-gap:8px] [--toast-peek:5px] [--toast-scale:calc(1-(var(--toast-index)*0.0225))] [--toast-shrink:calc(1-var(--toast-scale))]',
        'z-[calc(100-var(--toast-index))] h-(--toast-current-height)',
        '[transition:transform_500ms_cubic-bezier(0.22,1,0.36,1),opacity_500ms,height_150ms] motion-reduce:transition-none',
        'transform-[translateX(var(--toast-swipe-movement-x))_translateY(calc(var(--toast-swipe-movement-y)+(var(--toast-direction)*((var(--toast-index)*var(--toast-peek))+(var(--toast-shrink)*var(--toast-current-height))))))_scale(var(--toast-scale))]',
        'data-expanded:h-(--toast-height) data-expanded:transform-[translateX(var(--toast-swipe-movement-x))_translateY(var(--toast-expanded-offset-y))_scale(1)]',
        'data-ending-style:pointer-events-none data-ending-style:opacity-0 data-ending-style:after:pointer-events-none',
        'data-ending-style:not-data-limited:not-data-[swipe-direction]:transform-[translateY(calc(var(--toast-direction)*-150%))]',
        'data-ending-style:data-[swipe-direction=up]:transform-[translateY(calc(var(--toast-swipe-movement-y)-150%))]',
        'data-ending-style:data-[swipe-direction=down]:transform-[translateY(calc(var(--toast-swipe-movement-y)+150%))]',
        'data-ending-style:data-[swipe-direction=right]:transform-[translateX(calc(var(--toast-swipe-movement-x)+150%))_translateY(var(--toast-expanded-offset-y))]',
        'data-ending-style:data-[swipe-direction=left]:transform-[translateX(calc(var(--toast-swipe-movement-x)-150%))_translateY(var(--toast-expanded-offset-y))]',
        'data-limited:opacity-0 data-starting-style:transform-[translateY(calc(var(--toast-direction)*-150%))] data-starting-style:opacity-0',
        "after:pointer-events-auto after:absolute after:inset-s-0 after:h-[calc(var(--toast-gap)+1px)] after:w-full after:content-['']",
      )}
    >
      <div className="relative h-full overflow-hidden rounded-xl border border-components-panel-border bg-components-panel-bg-blur shadow-lg shadow-shadow-shadow-5 backdrop-blur-[5px]">
        {/* Same type-to-halo and type-to-icon mapping as Alert; change both together. */}
        <div
          aria-hidden="true"
          className={cn(
            'absolute -inset-px bg-linear-to-r to-background-gradient-mask-transparent opacity-40 rtl:bg-linear-to-l',
            'group-data-[type=loading]/toast:from-components-badge-status-light-normal-halo',
            'group-data-[type=info]/toast:from-components-badge-status-light-normal-halo',
            'group-data-[type=success]/toast:from-components-badge-status-light-success-halo',
            'group-data-[type=warning]/toast:from-components-badge-status-light-warning-halo',
            'group-data-[type=error]/toast:from-components-badge-status-light-error-halo',
          )}
        />
        <BaseToast.Content className="relative flex items-start gap-1 overflow-hidden p-3 transition-opacity duration-200 data-behind:opacity-0 data-expanded:opacity-100 motion-reduce:transition-none">
          <div className="flex shrink-0 items-center justify-center p-0.5">
            <span
              aria-hidden="true"
              className={cn(
                // Each tone sets its own size: the icon utility carries a 1rem size that only a
                // utility under the same variant overrides.
                'group-data-[type=loading]/toast:i-dify-ui-ri-loader-2-line group-data-[type=loading]/toast:size-5 group-data-[type=loading]/toast:animate-spin group-data-[type=loading]/toast:text-text-accent motion-reduce:animate-none',
                'group-data-[type=info]/toast:i-dify-ui-ri-information-2-fill group-data-[type=info]/toast:size-5 group-data-[type=info]/toast:text-text-accent',
                'group-data-[type=success]/toast:i-dify-ui-ri-checkbox-circle-fill group-data-[type=success]/toast:size-5 group-data-[type=success]/toast:text-text-success',
                'group-data-[type=warning]/toast:i-dify-ui-ri-alert-fill group-data-[type=warning]/toast:size-5 group-data-[type=warning]/toast:text-text-warning-secondary',
                'group-data-[type=error]/toast:i-dify-ui-ri-error-warning-fill group-data-[type=error]/toast:size-5 group-data-[type=error]/toast:text-text-destructive',
              )}
            />
          </div>
          <div className="min-w-0 flex-1 p-1">
            <BaseToast.Title className="min-w-0 system-sm-semibold wrap-break-word text-text-primary" />
            <BaseToast.Description className="mt-1 min-w-0 system-xs-regular wrap-break-word text-text-secondary" />
            <BaseToast.Action render={<Button />} className="mt-2" />
          </div>
          <div className="flex shrink-0 items-center justify-center rounded-md p-0.5">
            <BaseToast.Close
              aria-label={closeLabel}
              className={cn(
                iconButtonVariants({ size: 'sm' }),
                'focus-visible:bg-state-base-hover',
              )}
            >
              <span
                aria-hidden="true"
                className="i-dify-ui-ri-close-line size-4 text-text-tertiary"
              />
            </BaseToast.Close>
          </div>
        </BaseToast.Content>
      </div>
    </BaseToast.Root>
  )
}

function ToastList({
  direction,
  side,
  closeLabel,
}: {
  direction: TextDirection
  side: ToasterSide
  closeLabel: string
}) {
  const { toasts } = BaseToast.useToastManager<ToastData>()
  return toasts.map((item) => (
    <ToastCard
      key={item.id}
      toast={item}
      direction={direction}
      side={side}
      closeLabel={closeLabel}
    />
  ))
}

/**
 * Provides the toast context, portaled viewport, and stacked notification cards.
 * Renders a portaled `<div>` viewport.
 *
 * Pass a manager from `createToastManager()` and trigger notifications via `createToast(manager)`.
 * Users can move focus to the notifications with F6.
 *
 * Upstream: [Base UI Toast](https://base-ui.com/react/components/toast)
 */
function Toaster({ toastManager, timeout, limit, side = 'top', labels }: ToasterProps) {
  const direction = useDirection()
  const resolvedLabels: ToastLabels = {
    notifications: labels?.notifications ?? defaultLabels.notifications,
    close: labels?.close ?? defaultLabels.close,
  }

  return (
    <BaseToast.Provider toastManager={toastManager} timeout={timeout} limit={limit}>
      <BaseToast.Portal>
        <BaseToast.Viewport
          aria-label={resolvedLabels.notifications}
          dir={direction === 'rtl' ? 'rtl' : undefined}
          data-side={side}
          className="pointer-events-none fixed inset-e-4 z-50 w-90 max-w-[calc(100vw-2rem)] overflow-visible data-[side=bottom]:bottom-[max(1rem,env(safe-area-inset-bottom))] data-[side=top]:top-4 sm:inset-e-8"
        >
          <ToastList direction={direction} side={side} closeLabel={resolvedLabels.close} />
        </BaseToast.Viewport>
      </BaseToast.Portal>
    </BaseToast.Provider>
  )
}

export { createToast, createToastManager, Toaster }

export type {
  ToastActionProps,
  ToastApi,
  ToasterProps,
  ToastLabels,
  ToastManager,
  ToastOptions,
  ToastPromiseOptions,
  ToastType,
  ToastUpdateOptions,
  TypedToastOptions,
}
