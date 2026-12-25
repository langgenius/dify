import type { DialogActions, DialogProps, DialogTriggerProps } from '@langgenius/dify-ui/dialog'
import type { ReactNode } from 'react'
import type { LightboxContextValue, LightboxItem, LightboxValueChangeHandler } from './context'
import { Dialog, DialogBackdrop, DialogPortal, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { useMemo, useRef, useState } from 'react'
import { LightboxContext, useLightboxContext } from './context'
import { LightboxViewer } from './viewer'

type LightboxProps = Pick<
  DialogProps,
  'open' | 'defaultOpen' | 'onOpenChange' | 'onOpenChangeComplete'
> & {
  items: LightboxItem[]
  /** The image on show. Use it with `onValueChange` when another owner must observe it. */
  value?: LightboxItem['value']
  /**
   * The image selected before a trigger or navigation changes it.
   * Without one, and when no item matches, the first item is shown.
   */
  defaultValue?: LightboxItem['value']
  onValueChange?: LightboxValueChangeHandler
  children: ReactNode
}

/**
 * Shows images over the whole window, one at a time.
 * Doesn't render its own HTML element.
 *
 * It knows only images: its copy comes from `lightbox.*` and `operation.*` in the `common`
 * namespace, and callers pass everything about their own files through `items`.
 */
function Lightbox({
  items,
  value: valueProp,
  defaultValue,
  onValueChange,
  children,
  ...props
}: LightboxProps) {
  const actionsRef = useRef<DialogActions | null>(null)
  const [uncontrolledValue, setUncontrolledValue] = useState(defaultValue)
  const value = valueProp ?? uncontrolledValue
  const index = Math.max(
    0,
    items.findIndex((item) => item.value === value),
  )

  const context = useMemo<LightboxContextValue>(
    () => ({
      items,
      index,
      setValue: (nextValue, eventDetails) => {
        if (nextValue === value) return
        setUncontrolledValue(nextValue)
        onValueChange?.(nextValue, eventDetails)
      },
      close: () => actionsRef.current?.close(),
    }),
    [items, index, value, onValueChange],
  )

  return (
    <LightboxContext value={context}>
      <Dialog actionsRef={actionsRef} {...props}>
        {children}
      </Dialog>
    </LightboxContext>
  )
}

type LightboxTriggerProps = Omit<DialogTriggerProps, 'handle' | 'payload' | 'value'> & {
  /** The `value` of the item to open. */
  value: LightboxItem['value']
}

/**
 * Opens the lightbox at one of its items.
 * Renders a `<button>` element.
 */
function LightboxTrigger({ value, onClick, ...props }: LightboxTriggerProps) {
  const { setValue } = useLightboxContext()

  return (
    <DialogTrigger
      onClick={(event) => {
        onClick?.(event)
        if (event.baseUIHandlerPrevented) return
        setValue(value, { reason: 'trigger-press', event: event.nativeEvent })
      }}
      {...props}
    />
  )
}

/** The fullscreen surface: backdrop, image, navigation and image actions. */
function LightboxContent() {
  return (
    <DialogPortal>
      <DialogBackdrop forceRender className="bg-black/80" />
      <LightboxViewer />
    </DialogPortal>
  )
}

export { Lightbox, LightboxContent, LightboxTrigger }
export type { LightboxTriggerProps }
