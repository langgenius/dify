'use client'

import type { BaseUIComponentProps } from '@base-ui/react/internals/types'
import type { VariantProps } from 'class-variance-authority'
import { Select as BaseSelect } from '@base-ui/react/select'
import { cva } from 'class-variance-authority'
import * as React from 'react'
import { cn } from '../cn'
import { useFieldDisabled } from '../internal/field-disabled'
import { focusRingClassName, insetFocusRingClassName } from '../internal/focus'
import { formLabelClassName } from '../internal/form-control'
import {
  floatingGroupLabelClassName,
  floatingItemIndicatorClassName,
  floatingPopupAnimationClassName,
  floatingSeparatorClassName,
  positionerClassName,
} from '../internal/overlay'
import { resolveClassName } from '../internal/resolve-class-name'

type SelectActions = BaseSelect.Root.Actions
type SelectChangeEventReason = BaseSelect.Root.ChangeEventReason
type SelectChangeEventDetails = BaseSelect.Root.ChangeEventDetails
type SelectOpenChangeEventDetails = BaseSelect.Root.OpenChangeEventDetails

type SelectProps<Value, Multiple extends boolean | undefined = false> = BaseSelect.Root.Props<
  Value,
  Multiple
> &
  ([Multiple] extends [true] ? { multiple: true } : unknown)

const EMPTY_MULTIPLE_VALUE: readonly never[] = []

type SelectContextValue = {
  value: unknown
  multiple: boolean
  disabled: boolean
  readOnly: boolean
  isItemEqualToValue: (itemValue: unknown, value: unknown) => boolean
  clearValue: (nextValue: unknown, event: Event, trigger: Element | undefined) => boolean
  triggerRef: React.RefObject<HTMLButtonElement | null>
}

const SelectContext = React.createContext<SelectContextValue | null>(null)

function createSelectClearEventDetails(
  event: Event,
  trigger: Element | undefined,
): SelectChangeEventDetails {
  let canceled = false
  let propagationAllowed = false
  return {
    reason: 'none',
    event,
    trigger,
    cancel() {
      canceled = true
    },
    allowPropagation() {
      propagationAllowed = true
    },
    get isCanceled() {
      return canceled
    },
    get isPropagationAllowed() {
      return propagationAllowed
    },
  }
}

function isSelectValueCleared(
  currentValue: unknown,
  clearedValue: unknown,
  multiple: boolean,
  isItemEqualToValue: (itemValue: unknown, value: unknown) => boolean,
) {
  if (clearedValue !== undefined) {
    if (multiple && Array.isArray(currentValue) && Array.isArray(clearedValue)) {
      return (
        currentValue.length === clearedValue.length &&
        currentValue.every((item, index) => isItemEqualToValue(item, clearedValue[index]))
      )
    }
    if (currentValue == null || clearedValue == null) return currentValue === clearedValue
    return isItemEqualToValue(currentValue, clearedValue)
  }

  if (multiple) return !Array.isArray(currentValue) || currentValue.length === 0
  return currentValue == null || (typeof currentValue === 'string' && currentValue === '')
}

function assignRef<T>(ref: React.Ref<T> | undefined, value: T | null) {
  if (typeof ref === 'function') {
    ref(value)
    return
  }
  if (ref && typeof ref === 'object') {
    ref.current = value
  }
}

/**
 * Groups all parts of a single- or multiple-value select dropdown.
 * Doesn't render its own HTML element.
 *
 * Upstream: [Base UI Select](https://base-ui.com/react/components/select)
 */
function Select<Value, Multiple extends boolean | undefined = false>({
  value: valueProp,
  defaultValue,
  onValueChange,
  multiple,
  disabled = false,
  readOnly = false,
  isItemEqualToValue,
  children,
  ...props
}: SelectProps<Value, Multiple>): React.JSX.Element {
  const isMultiple = Boolean(multiple)
  const isControlled = valueProp !== undefined
  const [uncontrolledValue, setUncontrolledValue] = React.useState<unknown>(() => {
    if (defaultValue !== undefined) return defaultValue
    return isMultiple ? EMPTY_MULTIPLE_VALUE : null
  })
  const currentValue = isControlled ? valueProp : uncontrolledValue
  const triggerRef = React.useRef<HTMLButtonElement | null>(null)
  const onValueChangeRef = React.useRef(onValueChange)
  onValueChangeRef.current = onValueChange

  const compareItems = React.useCallback(
    (itemValue: unknown, selectedValue: unknown) =>
      isItemEqualToValue
        ? isItemEqualToValue(itemValue as Value, selectedValue as Value)
        : Object.is(itemValue, selectedValue),
    [isItemEqualToValue],
  )

  const handleValueChange = React.useCallback(
    (
      nextValue: Parameters<NonNullable<SelectProps<Value, Multiple>['onValueChange']>>[0],
      eventDetails: SelectChangeEventDetails,
    ) => {
      onValueChangeRef.current?.(nextValue, eventDetails)
      if (!eventDetails.isCanceled && !isControlled) setUncontrolledValue(nextValue)
    },
    [isControlled],
  )

  const clearValue = React.useCallback(
    (nextValue: unknown, event: Event, trigger: Element | undefined) => {
      const eventDetails = createSelectClearEventDetails(event, trigger)
      onValueChangeRef.current?.(
        nextValue as Parameters<NonNullable<SelectProps<Value, Multiple>['onValueChange']>>[0],
        eventDetails,
      )
      if (eventDetails.isCanceled) return false
      if (!isControlled) setUncontrolledValue(nextValue)
      return true
    },
    [isControlled],
  )

  const contextValue = React.useMemo<SelectContextValue>(
    () => ({
      value: currentValue,
      multiple: isMultiple,
      disabled,
      readOnly,
      isItemEqualToValue: compareItems,
      clearValue,
      triggerRef,
    }),
    [clearValue, compareItems, currentValue, disabled, isMultiple, readOnly],
  )

  const rootProps = {
    ...props,
    multiple,
    disabled,
    readOnly,
    isItemEqualToValue,
    value: currentValue as SelectProps<Value, Multiple>['value'],
    onValueChange: handleValueChange,
  } as SelectProps<Value, Multiple>

  return (
    <SelectContext.Provider value={contextValue}>
      <BaseSelect.Root {...rootProps}>{children}</BaseSelect.Root>
    </SelectContext.Provider>
  )
}

const SelectGroup = BaseSelect.Group

type SelectSelectedValue<Value, Multiple extends boolean | undefined = false> =
  | (Multiple extends true ? readonly Value[] : Value)
  | null
type SelectValueState<Value = unknown, Multiple extends boolean | undefined = false> = Omit<
  BaseSelect.Value.State,
  'value'
> & {
  value: SelectSelectedValue<Value, Multiple>
}
type SelectValueProps<Value = unknown, Multiple extends boolean | undefined = false> = Omit<
  BaseUIComponentProps<'span', SelectValueState<Value, Multiple>>,
  'children'
> &
  Pick<BaseSelect.Value.Props, 'placeholder'> & {
    /**
     * The content to show, or a function that formats the selected value.
     * In `multiple` mode the function receives the selected values as an array.
     */
    children?: React.ReactNode | ((value: SelectSelectedValue<Value, Multiple>) => React.ReactNode)
  }
function SelectValue<Value = unknown, Multiple extends boolean | undefined = false>(
  props: SelectValueProps<Value, Multiple>,
): React.JSX.Element
function SelectValue(props: BaseSelect.Value.Props): React.JSX.Element {
  return <BaseSelect.Value {...props} />
}
type SelectGroupProps = BaseSelect.Group.Props

const selectTriggerVariants = cva(
  [
    'group/select-trigger flex w-full items-center border-0 bg-components-input-bg-normal text-start text-components-input-text-filled',
    'hover:bg-state-base-hover-alt focus-visible:bg-state-base-hover-alt data-popup-open:bg-state-base-hover-alt',
    focusRingClassName,
    'data-invalid:not-data-disabled:bg-components-input-bg-destructive data-invalid:not-data-disabled:inset-ring-1 data-invalid:not-data-disabled:inset-ring-components-input-border-destructive',
    'data-placeholder:text-components-input-text-placeholder',
    'data-readonly:not-data-disabled:cursor-default data-readonly:not-data-disabled:not-data-invalid:bg-components-input-bg-normal data-readonly:not-data-disabled:not-data-invalid:hover:bg-components-input-bg-normal',
    'data-disabled:cursor-not-allowed data-disabled:bg-components-input-bg-disabled data-disabled:text-components-input-text-filled-disabled data-disabled:hover:bg-components-input-bg-disabled',
    'data-disabled:data-placeholder:text-components-input-text-disabled',
  ],
  {
    variants: {
      size: {
        // The text sits 4px further in than the icon: 8px around the control, 4px more for text.
        small:
          'h-6 gap-px rounded-md py-1 ps-2 pe-1 system-xs-regular group-has-data-dify-select-clear/select-trigger-group:pe-6',
        medium:
          'h-8 gap-0.5 rounded-lg py-2 ps-3 pe-2 system-sm-regular group-has-data-dify-select-clear/select-trigger-group:pe-7.5',
        large:
          'h-9 gap-0.5 rounded-[10px] py-2 ps-4 pe-3 system-md-regular group-has-data-dify-select-clear/select-trigger-group:pe-9',
      },
    },
    defaultVariants: {
      size: 'medium',
    },
  },
)

type SelectSize = NonNullable<VariantProps<typeof selectTriggerVariants>['size']>

const SelectTriggerGroupSizeContext = React.createContext<SelectSize | undefined>(undefined)

type SelectTriggerGroupProps = React.ComponentProps<'div'> & {
  /**
   * Default size shared by the `SelectTrigger` and `SelectClear` inside the group.
   * @default 'medium'
   */
  size?: SelectSize
}

/**
 * Wraps `SelectTrigger` and `SelectClear` on a shared relative layout container so the clear
 * action aligns with the trigger across sizes and replaces the trailing dropdown icon while shown.
 * Renders a `<div>` element.
 */
function SelectTriggerGroup({ className, size, children, ...props }: SelectTriggerGroupProps) {
  return (
    <SelectTriggerGroupSizeContext.Provider value={size}>
      <div
        className={cn(
          'group/select-trigger-group relative flex w-full min-w-0 items-center',
          className,
        )}
        {...props}
      >
        {children}
      </div>
    </SelectTriggerGroupSizeContext.Provider>
  )
}

type SelectTriggerProps = BaseSelect.Trigger.Props & {
  /**
   * The height, padding, and type scale of the trigger.
   * Inherits from an enclosing `SelectTriggerGroup` when omitted.
   * @default 'medium'
   */
  size?: SelectSize
}

function SelectTrigger({ className, children, size, ref, ...props }: SelectTriggerProps) {
  const selectContext = React.useContext(SelectContext)
  const groupSize = React.useContext(SelectTriggerGroupSizeContext)
  const resolvedSize = size ?? groupSize ?? 'medium'

  const mergedRef = React.useCallback(
    (node: HTMLButtonElement | null) => {
      if (selectContext) selectContext.triggerRef.current = node
      assignRef(ref, node)
    },
    [ref, selectContext],
  )

  return (
    <BaseSelect.Trigger
      ref={mergedRef}
      className={(state) =>
        cn(
          selectTriggerVariants({
            size: resolvedSize,
            className: resolveClassName(className, state),
          }),
        )
      }
      {...props}
    >
      <span className="min-w-0 grow truncate">{children}</span>
      <BaseSelect.Icon className="shrink-0 text-text-quaternary group-has-data-dify-select-clear/select-trigger-group:hidden group-[:hover:not([data-disabled],[data-readonly])]/select-trigger:text-text-secondary data-popup-open:text-text-secondary">
        <span className="i-dify-ui-ri-arrow-down-s-line h-4 w-4" aria-hidden="true" />
      </BaseSelect.Icon>
    </BaseSelect.Trigger>
  )
}

const selectClearVariants = cva(
  [
    'absolute top-1/2 flex shrink-0 -translate-y-1/2 touch-manipulation items-center justify-center rounded-md text-text-tertiary',
    'hover:bg-components-input-bg-hover hover:text-text-secondary focus-visible:bg-components-input-bg-hover focus-visible:text-text-secondary',
    insetFocusRingClassName,
    'disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:bg-transparent disabled:hover:text-text-tertiary disabled:focus-visible:bg-transparent',
  ],
  {
    variants: {
      size: {
        small: 'inset-e-1 size-4',
        medium: 'inset-e-1.5 size-5',
        large: 'inset-e-2 size-5',
      },
    },
    defaultVariants: {
      size: 'medium',
    },
  },
)

type SelectClearProps<Value = unknown> = Omit<React.ComponentProps<'button'>, 'value'> & {
  /**
   * The size of the clear button, matching the surrounding `SelectTrigger` or `SelectTriggerGroup`.
   * @default 'medium'
   */
  size?: SelectSize
  /**
   * The value written when cleared and treated as the already-cleared baseline.
   * Defaults to `null` in single mode and an empty array in multiple mode.
   */
  clearedValue?: Value | null
}

/**
 * Clears the current `Select` value when composed beside `SelectTrigger` inside
 * `SelectTriggerGroup`. Hidden while read-only or already at the cleared baseline, and returns
 * focus to `SelectTrigger` after clearing.
 * Renders a `<button>` element.
 */
function SelectClear<Value = unknown>({
  className,
  children,
  size,
  clearedValue,
  type = 'button',
  disabled: disabledProp = false,
  onClick,
  'aria-label': ariaLabel,
  'aria-labelledby': ariaLabelledBy,
  ...props
}: SelectClearProps<Value>) {
  const selectContext = React.useContext(SelectContext)
  const groupSize = React.useContext(SelectTriggerGroupSizeContext)
  const fieldDisabled = useFieldDisabled()
  const resolvedSize = size ?? groupSize ?? 'medium'

  const isReadOnly = Boolean(selectContext?.readOnly)
  const isCleared = selectContext
    ? isSelectValueCleared(
        selectContext.value,
        clearedValue,
        selectContext.multiple,
        selectContext.isItemEqualToValue,
      )
    : false

  if (isReadOnly || isCleared) return null

  const isDisabled = fieldDisabled || Boolean(selectContext?.disabled) || disabledProp

  return (
    <button
      type={type}
      data-dify-select-clear=""
      disabled={isDisabled}
      aria-label={ariaLabel ?? (ariaLabelledBy ? undefined : 'Clear selection')}
      aria-labelledby={ariaLabelledBy}
      className={cn(selectClearVariants({ size: resolvedSize }), className)}
      onClick={(event) => {
        onClick?.(event)
        if (event.defaultPrevented || isDisabled || isReadOnly) return
        const nextValue =
          clearedValue !== undefined ? clearedValue : selectContext?.multiple ? [] : null
        const didClear = selectContext?.clearValue(
          nextValue,
          event.nativeEvent,
          event.currentTarget,
        )
        if (didClear) selectContext?.triggerRef.current?.focus()
      }}
      {...props}
    >
      {children ?? (
        <span
          className={cn(
            'i-dify-ui-ri-close-line',
            resolvedSize === 'small' ? 'size-3.5' : 'size-4',
          )}
          aria-hidden="true"
        />
      )}
    </button>
  )
}

type SelectLabelProps = BaseSelect.Label.Props

function SelectLabel({ className, ...props }: SelectLabelProps) {
  return (
    <BaseSelect.Label
      className={(state) => cn(formLabelClassName, resolveClassName(className, state))}
      {...props}
    />
  )
}

type SelectGroupLabelProps = BaseSelect.GroupLabel.Props

// The list's own padding supplies the rest of the inset, so the label text lines up with the
// item text.
function SelectGroupLabel({ className, ...props }: SelectGroupLabelProps) {
  return (
    <BaseSelect.GroupLabel
      className={(state) =>
        cn(floatingGroupLabelClassName, 'px-2', resolveClassName(className, state))
      }
      {...props}
    />
  )
}

type SelectSeparatorProps = BaseSelect.Separator.Props

function SelectSeparator({ className, ...props }: SelectSeparatorProps) {
  return (
    <BaseSelect.Separator
      className={(state) => cn(floatingSeparatorClassName, resolveClassName(className, state))}
      {...props}
    />
  )
}

const SelectPortal = BaseSelect.Portal
type SelectPortalProps = BaseSelect.Portal.Props

type SelectPositionerProps = Omit<
  BaseSelect.Positioner.Props,
  'align' | 'sideOffset' | 'alignItemWithTrigger'
> & {
  /**
   * How to align the popup relative to the specified side.
   * @default 'start'
   */
  align?: BaseSelect.Positioner.Props['align']
  /**
   * Distance between the anchor and the popup in pixels.
   * Also accepts a function that returns the distance.
   * @default 4
   */
  sideOffset?: BaseSelect.Positioner.Props['sideOffset']
  /**
   * Whether the positioner overlaps the trigger so the selected item's text is aligned with the
   * trigger's value text.
   * @default false
   */
  alignItemWithTrigger?: BaseSelect.Positioner.Props['alignItemWithTrigger']
}

function SelectPositioner({
  align = 'start',
  sideOffset = 4,
  alignItemWithTrigger = false,
  className,
  ...props
}: SelectPositionerProps) {
  return (
    <BaseSelect.Positioner
      align={align}
      sideOffset={sideOffset}
      alignItemWithTrigger={alignItemWithTrigger}
      className={(state) => cn(positionerClassName, resolveClassName(className, state))}
      {...props}
    />
  )
}

type SelectPopupProps = BaseSelect.Popup.Props

function SelectPopup({ className, ...props }: SelectPopupProps) {
  return (
    <BaseSelect.Popup
      className={(state) =>
        cn(
          'flex max-h-(--available-height) max-w-(--available-width) min-w-[min(var(--anchor-width),var(--available-width))] flex-col overflow-x-hidden overflow-y-auto rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-lg outline-hidden',
          floatingPopupAnimationClassName,
          resolveClassName(className, state),
        )
      }
      {...props}
    />
  )
}

type SelectListProps = BaseSelect.List.Props

function SelectList({ className, ...props }: SelectListProps) {
  return (
    <BaseSelect.List
      className={(state) =>
        cn(
          'max-h-80 scroll-py-1 overflow-auto p-1 outline-hidden',
          resolveClassName(className, state),
        )
      }
      {...props}
    />
  )
}

type SelectContentProps = Omit<SelectPopupProps, 'children'> &
  Pick<SelectPositionerProps, 'alignOffset' | 'side' | 'align' | 'sideOffset'> & {
    /**
     * The items and groups, rendered inside a scrollable list.
     */
    children: React.ReactNode
  }

/**
 * A styled select popup bundled with a portal, positioner, and scrollable list.
 * Renders a `<div>` element.
 */
function SelectContent({
  children,
  side,
  align,
  sideOffset,
  alignOffset,
  className,
  ...props
}: SelectContentProps) {
  return (
    <SelectPortal>
      <SelectPositioner side={side} align={align} sideOffset={sideOffset} alignOffset={alignOffset}>
        <SelectPopup className={className} {...props}>
          <SelectList>{children}</SelectList>
        </SelectPopup>
      </SelectPositioner>
    </SelectPortal>
  )
}

type SelectItemProps<Value = unknown> = Omit<BaseSelect.Item.Props, 'value'> & {
  /**
   * A unique value that identifies this item.
   */
  value?: Value
}

function SelectItem<Value = unknown>({ className, ...props }: SelectItemProps<Value>) {
  return (
    <BaseSelect.Item
      className={(state) =>
        cn(
          'flex h-8 items-center rounded-lg px-2 system-sm-medium text-text-secondary outline-hidden select-none',
          'data-disabled:cursor-not-allowed data-disabled:opacity-50 data-highlighted:bg-state-base-hover',
          resolveClassName(className, state),
        )
      }
      {...props}
    />
  )
}

type SelectItemTextProps = BaseSelect.ItemText.Props

function SelectItemText({ className, ...props }: SelectItemTextProps) {
  return (
    <BaseSelect.ItemText
      className={(state) => cn('me-1 min-w-0 grow truncate', resolveClassName(className, state))}
      {...props}
    />
  )
}

type SelectItemIndicatorProps = Omit<BaseSelect.ItemIndicator.Props, 'children'>

function SelectItemIndicator({ className, ...props }: SelectItemIndicatorProps) {
  return (
    <BaseSelect.ItemIndicator
      className={(state) => cn(floatingItemIndicatorClassName, resolveClassName(className, state))}
      {...props}
    >
      <span className="i-dify-ui-ri-check-line h-4 w-4" aria-hidden />
    </BaseSelect.ItemIndicator>
  )
}

export {
  Select,
  SelectClear,
  SelectContent,
  SelectGroup,
  SelectGroupLabel,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectLabel,
  SelectList,
  SelectPopup,
  SelectPortal,
  SelectPositioner,
  SelectSeparator,
  SelectTrigger,
  SelectTriggerGroup,
  SelectValue,
}

export type {
  SelectActions,
  SelectChangeEventDetails,
  SelectChangeEventReason,
  SelectClearProps,
  SelectContentProps,
  SelectGroupLabelProps,
  SelectGroupProps,
  SelectItemIndicatorProps,
  SelectItemProps,
  SelectItemTextProps,
  SelectLabelProps,
  SelectListProps,
  SelectOpenChangeEventDetails,
  SelectPopupProps,
  SelectPortalProps,
  SelectPositionerProps,
  SelectProps,
  SelectSeparatorProps,
  SelectTriggerGroupProps,
  SelectTriggerProps,
  SelectValueProps,
}
