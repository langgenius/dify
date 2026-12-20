'use client'

import type { BaseUIComponentProps } from '@base-ui/react/internals/types'
import type { InputGroupProps } from '../input-group'
import type { NonNullableVariantProps } from '../internal/variant-props'
import { Select as BaseSelect } from '@base-ui/react/select'
import { cva } from 'class-variance-authority'
import * as React from 'react'
import { cn } from '../cn'
import { InputGroup } from '../input-group'
import {
  filterClearClassName,
  filterEmptyClassName,
  filterInputGroupClassName,
  filterListClassName,
} from '../internal/filter'
import { focusRingClassName } from '../internal/focus'
import { formLabelClassName, textControlRadiusBySize } from '../internal/form-control'
import { inputGroupInputVariants, InputGroupSizeContext } from '../internal/input-group-input'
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
type SelectHighlightEventReason = BaseSelect.Root.HighlightEventReason
type SelectHighlightEventDetails = BaseSelect.Root.HighlightEventDetails

type SelectProps<Value, Multiple extends boolean | undefined = false> = BaseSelect.Root.Props<
  Value,
  Multiple
> &
  ([Multiple] extends [true] ? { multiple: true } : unknown)

/**
 * Groups all parts of a single- or multiple-value select dropdown. Wrap it in
 * `SelectFilterProvider` to filter the items from an input in the popup.
 * Doesn't render its own HTML element.
 *
 * Upstream: [Base UI Select](https://base-ui.com/react/components/select)
 */
function Select<Value, Multiple extends boolean | undefined = false>(
  props: SelectProps<Value, Multiple>,
): React.JSX.Element {
  return <BaseSelect.Root {...props} />
}

const SelectGroup = BaseSelect.Group

// A filterable select hosts its input in `SelectInputGroup` and its items in `SelectList`, so the
// list owns the `listbox` role and the scrolling while the popup becomes a dialog around them.
const SelectFilterProvider = BaseSelect.FilterProvider
/**
 * Matches text against a query according to the user's locale, for filtering select items yourself.
 */
const useSelectFilter = BaseSelect.useFilter
type SelectFilterProviderProps = BaseSelect.FilterProvider.Props
type SelectFilterProviderChangeEventReason = BaseSelect.FilterProvider.ChangeEventReason
type SelectFilterProviderChangeEventDetails = BaseSelect.FilterProvider.ChangeEventDetails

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
function SelectValue({ className, ...props }: BaseSelect.Value.Props): React.JSX.Element {
  return (
    <BaseSelect.Value
      className={(state) => cn('min-w-0 grow truncate', resolveClassName(className, state))}
      {...props}
    />
  )
}
type SelectGroupProps = BaseSelect.Group.Props

const selectTriggerVariants = cva(
  [
    'group/select-trigger flex w-full items-center justify-between border-0 bg-components-input-bg-normal text-start text-components-input-text-filled',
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
        sm: [textControlRadiusBySize.sm, 'h-6 gap-px py-1 ps-2 pe-1 system-xs-regular'],
        md: [textControlRadiusBySize.md, 'h-8 gap-0.5 py-2 ps-3 pe-2 system-sm-regular'],
        lg: [textControlRadiusBySize.lg, 'h-9 gap-0.5 py-2 ps-4 pe-3 system-md-regular'],
      },
    },
    defaultVariants: {
      size: 'md',
    },
  },
)

type SelectSize = NonNullable<NonNullableVariantProps<typeof selectTriggerVariants>['size']>
type SelectTriggerProps = BaseSelect.Trigger.Props & {
  /**
   * The height, padding, and type scale of the trigger.
   * @default 'md'
   */
  size?: SelectSize
}

function SelectTrigger({ className, size, ...props }: SelectTriggerProps) {
  return (
    <BaseSelect.Trigger
      className={(state) =>
        cn(selectTriggerVariants({ size, className: resolveClassName(className, state) }))
      }
      {...props}
    />
  )
}

type SelectIconProps = BaseSelect.Icon.Props

/**
 * An icon that indicates the trigger button opens a select popup.
 * Renders a `<span>` element with a default chevron-down glyph; pass `children` to replace it.
 */
function SelectIcon({ className, children, ...props }: SelectIconProps) {
  return (
    <BaseSelect.Icon
      data-dify-select-icon=""
      className={(state) =>
        cn(
          'flex shrink-0 items-center text-text-quaternary forced-colors:text-[ButtonText] forced-colors:forced-color-adjust-none group-data-disabled/select-trigger:forced-colors:text-[GrayText]',
          'group-[:hover:not([data-disabled],[data-readonly])]/select-trigger:text-text-secondary data-popup-open:text-text-secondary',
          resolveClassName(className, state),
        )
      }
      {...props}
    >
      {children ?? <span className="i-dify-ui-ri-arrow-down-s-line size-4" aria-hidden="true" />}
    </BaseSelect.Icon>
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

// The popup is a column limited to the available height, so a `SelectList` inside shrinks and
// scrolls while a filter input above it stays put.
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

// Without a remaining item it drops its padding, so an empty state above it leaves no gap.
function SelectList({ className, ...props }: SelectListProps) {
  return (
    <BaseSelect.List
      className={(state) =>
        cn(
          'max-h-80 scroll-py-1 overflow-auto p-1 outline-hidden not-has-[[role=option]]:p-0',
          filterListClassName,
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
 * A filterable select composes `SelectPortal`, `SelectPositioner` and `SelectPopup` instead, so
 * its input and empty state sit outside the list.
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

type SelectInputGroupProps = Omit<InputGroupProps, 'size'>

// A dify-ui composition over `InputGroup` with the select's input and clear parts; it carries no
// Base UI state attributes. The popup has no padding of its own and the list's padding sits below
// it, so it keeps a gap only above.
/**
 * Wraps `SelectInput` and `SelectClear` on an `InputGroup` surface for filterable selects inside
 * `SelectFilterProvider`.
 * Renders a `<div>` element.
 */
function SelectInputGroup({ className, ...props }: SelectInputGroupProps) {
  return <InputGroup className={cn(filterInputGroupClassName, 'mx-1 mt-1', className)} {...props} />
}

type SelectInputProps = BaseSelect.Input.Props

// The group's padding and icon surround the input, so it keeps only a narrow inset.
function SelectInput({ className, ...props }: SelectInputProps) {
  const size = React.use(InputGroupSizeContext)
  return (
    <BaseSelect.Input
      className={(state) =>
        cn(inputGroupInputVariants({ size }), resolveClassName(className, state))
      }
      {...props}
    />
  )
}

type SelectClearProps = BaseSelect.Clear.Props

function SelectClear({ className, children, ...props }: SelectClearProps) {
  return (
    <BaseSelect.Clear
      className={(state) => cn(filterClearClassName, resolveClassName(className, state))}
      {...props}
    >
      {children ?? <span className="i-dify-ui-ri-close-line size-4" aria-hidden="true" />}
    </BaseSelect.Clear>
  )
}

type SelectEmptyProps = BaseSelect.Empty.Props

function SelectEmpty({ className, ...props }: SelectEmptyProps) {
  return (
    <BaseSelect.Empty
      className={(state) => cn(filterEmptyClassName, resolveClassName(className, state))}
      {...props}
    />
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
      <span className="i-dify-ui-ri-check-line size-4" aria-hidden />
    </BaseSelect.ItemIndicator>
  )
}

export {
  Select,
  SelectClear,
  SelectContent,
  SelectEmpty,
  SelectFilterProvider,
  SelectGroup,
  SelectGroupLabel,
  SelectIcon,
  SelectInput,
  SelectInputGroup,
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
  SelectValue,
  useSelectFilter,
}

export type {
  SelectActions,
  SelectChangeEventDetails,
  SelectChangeEventReason,
  SelectClearProps,
  SelectContentProps,
  SelectEmptyProps,
  SelectFilterProviderChangeEventDetails,
  SelectFilterProviderChangeEventReason,
  SelectFilterProviderProps,
  SelectGroupLabelProps,
  SelectGroupProps,
  SelectHighlightEventDetails,
  SelectHighlightEventReason,
  SelectIconProps,
  SelectInputGroupProps,
  SelectInputProps,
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
  SelectTriggerProps,
  SelectValueProps,
}
