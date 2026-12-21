'use client'

import type { NonNullableVariantProps } from '../internal/variant-props'
import { Combobox as BaseCombobox } from '@base-ui/react/combobox'
import { cva } from 'class-variance-authority'
import * as React from 'react'
import { cn } from '../cn'
import { filterEmptyClassName } from '../internal/filter'
import { focusRingClassName, insetFocusRingClassName } from '../internal/focus'
import {
  formLabelClassName,
  textControlGroupClassName,
  textControlGroupInputClassName,
  textControlLineBySize,
  textControlRadiusBySize,
} from '../internal/form-control'
import {
  floatingGroupLabelClassName,
  floatingItemIndicatorClassName,
  floatingPopupAnimationClassName,
  floatingSeparatorClassName,
  positionerClassName,
} from '../internal/overlay'
import { resolveClassName } from '../internal/resolve-class-name'

type ComboboxActions = BaseCombobox.Root.Actions

type ComboboxProps<
  Value,
  Multiple extends boolean | undefined = false,
  Item = Value,
> = BaseCombobox.Root.Props<Value, Multiple, Item> &
  ([Multiple] extends [true] ? { multiple: true } : unknown)
type ComboboxChangeEventReason = BaseCombobox.Root.ChangeEventReason
type ComboboxChangeEventDetails = BaseCombobox.Root.ChangeEventDetails
type ComboboxOpenChangeEventDetails = BaseCombobox.Root.OpenChangeEventDetails
type ComboboxHighlightEventReason = BaseCombobox.Root.HighlightEventReason
type ComboboxHighlightEventDetails = BaseCombobox.Root.HighlightEventDetails

/**
 * Groups all parts of a filterable combobox for selecting one or multiple predefined options.
 * Doesn't render its own HTML element.
 *
 * Supports an input that opens the popup and an always-visible list via `inline`.
 *
 * Upstream: [Base UI Combobox](https://base-ui.com/react/components/combobox)
 */
function Combobox<Value, Multiple extends boolean | undefined = false, Item = Value>(
  props: ComboboxProps<Value, Multiple, Item>,
): React.JSX.Element {
  return <BaseCombobox.Root {...props} />
}

const createComboboxItems = BaseCombobox.createItems
const ComboboxRow = BaseCombobox.Row
const useComboboxFilter = BaseCombobox.useFilter
const useComboboxFilteredItems = BaseCombobox.useFilteredItems

type ComboboxSelectedValue<Value, Multiple extends boolean | undefined = false> =
  | (Multiple extends true ? readonly Value[] : Value)
  | null

type ComboboxValueProps<Value = unknown, Multiple extends boolean | undefined = false> = Omit<
  BaseCombobox.Value.Props,
  'children'
> & {
  /**
   * The content to show, or a function that formats the selected value.
   * In `multiple` mode the function receives the selected values as an array.
   */
  children?:
    | React.ReactNode
    | ((selectedValue: ComboboxSelectedValue<Value, Multiple>) => React.ReactNode)
}
function ComboboxValue<Value = unknown, Multiple extends boolean | undefined = false>(
  props: ComboboxValueProps<Value, Multiple>,
): React.JSX.Element
function ComboboxValue(props: BaseCombobox.Value.Props): React.JSX.Element {
  return <BaseCombobox.Value {...props} />
}

type ComboboxGroupProps<Item = unknown> = Omit<BaseCombobox.Group.Props, 'items'> & {
  /**
   * The items rendered within this group.
   * Child `ComboboxCollection` components use these items.
   */
  items?: readonly Item[]
}

function ComboboxGroup<Item = unknown>(props: ComboboxGroupProps<Item>) {
  return <BaseCombobox.Group {...props} />
}

type ComboboxCollectionProps<Item = unknown> = Omit<BaseCombobox.Collection.Props, 'children'> & {
  /**
   * Renders each item of the surrounding group or list.
   */
  children: (item: Item, index: number) => React.ReactNode
}

function ComboboxCollection<Item = unknown>(props: ComboboxCollectionProps<Item>) {
  return <BaseCombobox.Collection {...props} />
}

type ComboboxRowProps = BaseCombobox.Row.Props

// The popup is limited to the available height and lays its parts out in a column, so an input or status
// sharing it with the list leaves the list to shrink. The popup scrolls only when nothing can.
// Same layout as `AutocompletePopup`; keep the two local definitions aligned.
const comboboxPopupClassName = [
  'flex max-h-(--available-height) w-(--anchor-width) max-w-[min(28rem,var(--available-width))] flex-col overflow-x-hidden overflow-y-auto rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-lg outline-hidden',
]

// Same layout as `AutocompleteList`; keep the two local definitions aligned.
const comboboxListClassName = [
  'max-h-[min(20rem,var(--available-height))] overflow-y-auto overflow-x-hidden overscroll-contain p-1 outline-hidden scroll-py-1',
  'data-empty:max-h-none data-empty:p-0',
]

const comboboxItemClassName = [
  'grid min-h-8 select-none grid-cols-[1fr_auto] items-center gap-2 rounded-lg px-2 py-1.5 text-text-secondary outline-hidden',
  'hover:bg-state-base-hover-alt hover:text-text-primary',
  'data-highlighted:bg-state-base-hover data-highlighted:text-text-primary',
  'data-selected:text-text-primary',
  'data-disabled:cursor-not-allowed data-disabled:opacity-30 data-disabled:hover:bg-transparent data-disabled:hover:text-text-secondary',
]

type ComboboxTriggerProps = BaseCombobox.Trigger.Props

/**
 * Opens the combobox popup; carries only focus-ring styles so callers own its appearance directly
 * or via `render`. Render inside `ComboboxInputGroup`.
 * Renders a `<button>` element.
 */
function ComboboxTrigger({ className, ...props }: ComboboxTriggerProps) {
  return (
    <BaseCombobox.Trigger
      className={(state) =>
        cn('group/combobox-trigger', focusRingClassName, resolveClassName(className, state))
      }
      {...props}
    />
  )
}

// Same size scale as `AutocompleteInputGroup`; keep the two local definitions aligned.
// The group owns the horizontal padding and the gap, so an icon, the input, and the controls sit in
// it without margins of their own, like `MenuInputGroup`. The input keeps a narrow inset so
// its text lands where a standalone `Input` of the same size puts it.
const comboboxInputGroupVariants = cva(
  [
    textControlGroupClassName,
    'group/combobox items-center gap-0.5',
    // The popup marks itself with a data attribute because a `role="dialog"` ancestor could also be
    // a Dialog hosting a field anchor.
    'in-data-dify-combobox-popup:m-2 in-data-dify-combobox-popup:w-auto',
  ],
  {
    variants: {
      /**
       * The size of the input group and the input and controls inside it.
       * @default 'md'
       */
      size: {
        sm: [textControlRadiusBySize.sm, 'min-h-6 px-1'],
        md: [textControlRadiusBySize.md, 'min-h-8 px-2'],
        lg: [textControlRadiusBySize.lg, 'min-h-9 px-3'],
      },
    },
    defaultVariants: {
      size: 'md',
    },
  },
)

type ComboboxInputGroupSize = NonNullable<
  NonNullableVariantProps<typeof comboboxInputGroupVariants>['size']
>

const ComboboxInputGroupSizeContext = React.createContext<ComboboxInputGroupSize>('md')
const ComboboxInChipsContext = React.createContext(false)

type ComboboxInputGroupProps = BaseCombobox.InputGroup.Props &
  NonNullableVariantProps<typeof comboboxInputGroupVariants>

function ComboboxInputGroup({ className, size = 'md', ...props }: ComboboxInputGroupProps) {
  return (
    <ComboboxInputGroupSizeContext value={size}>
      <BaseCombobox.InputGroup
        className={(state) =>
          cn(comboboxInputGroupVariants({ size }), resolveClassName(className, state))
        }
        {...props}
      />
    </ComboboxInputGroupSizeContext>
  )
}

// Same as `autocompleteInputVariants`; keep the two local definitions aligned.
const comboboxInputVariants = cva(
  [textControlGroupInputClassName, 'px-1 disabled:placeholder:text-components-input-text-disabled'],
  {
    variants: {
      // Vertical padding fills the group's min height exactly, so the group never grows past it.
      size: {
        sm: textControlLineBySize.sm,
        md: textControlLineBySize.md,
        lg: textControlLineBySize.lg,
      } satisfies Record<ComboboxInputGroupSize, string>,
    },
    defaultVariants: {
      size: 'md',
    },
  },
)

type ComboboxInputProps = Omit<BaseCombobox.Input.Props, 'size'>

function ComboboxInput({ className, autoComplete = 'off', ...props }: ComboboxInputProps) {
  const size = React.use(ComboboxInputGroupSizeContext)
  const inChips = React.use(ComboboxInChipsContext)
  return (
    <BaseCombobox.Input
      autoComplete={autoComplete}
      className={(state) =>
        cn(
          comboboxInputVariants({ size }),
          inChips && 'h-6 min-w-12 py-0 group-not-data-placeholder/combobox:placeholder:opacity-0',
          resolveClassName(className, state),
        )
      }
      {...props}
    />
  )
}

// Same as `autocompleteControlVariants`; keep the two local definitions aligned.
const comboboxControlVariants = cva(
  [
    'flex shrink-0 touch-manipulation items-center justify-center rounded-md text-text-tertiary',
    'hover:bg-state-base-hover hover:text-text-secondary focus-visible:bg-state-base-hover focus-visible:text-text-secondary',
    insetFocusRingClassName,
    'disabled:cursor-not-allowed disabled:hover:bg-transparent disabled:hover:text-text-tertiary disabled:focus-visible:bg-transparent',
    'group-data-disabled/combobox:cursor-not-allowed group-data-disabled/combobox:hover:bg-transparent group-data-disabled/combobox:focus-visible:bg-transparent',
    'data-readonly:not-data-disabled:cursor-default data-readonly:not-data-disabled:hover:bg-transparent data-readonly:not-data-disabled:hover:text-text-tertiary',
  ],
  {
    variants: {
      size: {
        sm: 'size-5',
        md: 'size-5',
        lg: 'size-6',
      } satisfies Record<ComboboxInputGroupSize, string>,
    },
    defaultVariants: {
      size: 'md',
    },
  },
)

type ComboboxClearProps = BaseCombobox.Clear.Props

function ComboboxClear({ className, children, ...props }: ComboboxClearProps) {
  const size = React.use(ComboboxInputGroupSizeContext)
  return (
    <BaseCombobox.Clear
      aria-label={props['aria-label'] ?? (props['aria-labelledby'] ? undefined : 'Clear combobox')}
      className={(state) =>
        cn(
          comboboxControlVariants({ size }),
          'group-data-readonly/combobox:hidden data-ending-style:opacity-0 data-starting-style:opacity-0',
          resolveClassName(className, state),
        )
      }
      {...props}
    >
      {children ?? <span className="i-dify-ui-ri-close-line size-4" aria-hidden="true" />}
    </BaseCombobox.Clear>
  )
}

type ComboboxInputTriggerProps = BaseCombobox.Trigger.Props

function ComboboxInputTrigger({ className, children, ...props }: ComboboxInputTriggerProps) {
  const size = React.use(ComboboxInputGroupSizeContext)
  return (
    <BaseCombobox.Trigger
      aria-label={
        props['aria-label'] ?? (props['aria-labelledby'] ? undefined : 'Open combobox options')
      }
      className={(state) =>
        cn(comboboxControlVariants({ size }), resolveClassName(className, state))
      }
      {...props}
    >
      {children ?? <span className="i-dify-ui-ri-arrow-down-s-line size-4" aria-hidden="true" />}
    </BaseCombobox.Trigger>
  )
}

type ComboboxIconProps = BaseCombobox.Icon.Props

/**
 * An icon that indicates the trigger button opens a combobox popup.
 * Renders a `<span>` element with a default chevron-down glyph; pass `children` to replace it.
 */
function ComboboxIcon({ className, children, ...props }: ComboboxIconProps) {
  return (
    <BaseCombobox.Icon
      data-dify-combobox-icon=""
      className={(state) =>
        cn(
          'flex shrink-0 items-center text-text-quaternary forced-colors:text-[ButtonText] forced-colors:forced-color-adjust-none group-data-disabled/combobox-trigger:forced-colors:text-[GrayText]',
          'group-data-popup-open/combobox-trigger:text-text-secondary group-[:hover:not([data-disabled],[data-readonly])]/combobox-trigger:text-text-secondary',
          resolveClassName(className, state),
        )
      }
      {...props}
    >
      {children ?? <span className="i-dify-ui-ri-arrow-down-s-line size-4" aria-hidden="true" />}
    </BaseCombobox.Icon>
  )
}

const ComboboxPortal = BaseCombobox.Portal
type ComboboxPortalProps = BaseCombobox.Portal.Props

type ComboboxPositionerProps = Omit<BaseCombobox.Positioner.Props, 'align' | 'sideOffset'> & {
  /**
   * How to align the popup relative to the specified side.
   * @default 'start'
   */
  align?: BaseCombobox.Positioner.Props['align']
  /**
   * Distance between the anchor and the popup in pixels.
   * Also accepts a function that returns the distance.
   * @default 4
   */
  sideOffset?: BaseCombobox.Positioner.Props['sideOffset']
}

function ComboboxPositioner({
  className,
  align = 'start',
  sideOffset = 4,
  ...props
}: ComboboxPositionerProps) {
  return (
    <BaseCombobox.Positioner
      align={align}
      sideOffset={sideOffset}
      className={(state) => cn(positionerClassName, resolveClassName(className, state))}
      {...props}
    />
  )
}

type ComboboxPopupProps = BaseCombobox.Popup.Props

function ComboboxPopup({ className, ...props }: ComboboxPopupProps) {
  return (
    <BaseCombobox.Popup
      data-dify-combobox-popup=""
      className={(state) =>
        cn(
          comboboxPopupClassName,
          floatingPopupAnimationClassName,
          resolveClassName(className, state),
        )
      }
      {...props}
    />
  )
}

type ComboboxListProps<Item = unknown> = Omit<BaseCombobox.List.Props, 'children'> & {
  /**
   * The list content, or a function that renders each item.
   */
  children?: React.ReactNode | ((item: Item, index: number) => React.ReactNode)
}

function ComboboxList<Item = unknown>({ className, ...props }: ComboboxListProps<Item>) {
  return (
    <BaseCombobox.List
      className={(state) => cn(comboboxListClassName, resolveClassName(className, state))}
      {...props}
    />
  )
}

type ComboboxItemProps<Value = unknown> = Omit<BaseCombobox.Item.Props, 'value'> & {
  /**
   * A unique value that identifies this item.
   */
  value?: Value
}

function ComboboxItem<Value = unknown>({ className, ...props }: ComboboxItemProps<Value>) {
  return (
    <BaseCombobox.Item
      className={(state) => cn(comboboxItemClassName, resolveClassName(className, state))}
      {...props}
    />
  )
}

type ComboboxItemTextProps = React.ComponentProps<'span'>

/**
 * The text label of an item, truncated to fit.
 * Renders a `<span>` element.
 */
function ComboboxItemText({ className, ...props }: ComboboxItemTextProps) {
  return <span className={cn('min-w-0 grow truncate system-sm-medium', className)} {...props} />
}

function ComboboxItemIndicator({ className, children, ...props }: ComboboxItemIndicatorProps) {
  return (
    <BaseCombobox.ItemIndicator
      className={(state) => cn(floatingItemIndicatorClassName, resolveClassName(className, state))}
      {...props}
    >
      {children ?? <span className="i-dify-ui-ri-check-line h-4 w-4" aria-hidden="true" />}
    </BaseCombobox.ItemIndicator>
  )
}

type ComboboxItemIndicatorProps = Omit<BaseCombobox.ItemIndicator.Props, 'children'> & {
  /**
   * The indicator content. Renders a check icon when omitted.
   */
  children?: React.ReactNode
}

type ComboboxLabelProps = BaseCombobox.Label.Props

function ComboboxLabel({ className, ...props }: ComboboxLabelProps) {
  return (
    <BaseCombobox.Label
      className={(state) => cn(formLabelClassName, resolveClassName(className, state))}
      {...props}
    />
  )
}

type ComboboxGroupLabelProps = BaseCombobox.GroupLabel.Props

// The list's own padding supplies the rest of the inset, so the label text lines up with the
// item text.
function ComboboxGroupLabel({ className, ...props }: ComboboxGroupLabelProps) {
  return (
    <BaseCombobox.GroupLabel
      className={(state) =>
        cn(floatingGroupLabelClassName, 'px-2', resolveClassName(className, state))
      }
      {...props}
    />
  )
}

type ComboboxSeparatorProps = BaseCombobox.Separator.Props

function ComboboxSeparator({ className, ...props }: ComboboxSeparatorProps) {
  return (
    <BaseCombobox.Separator
      className={(state) => cn(floatingSeparatorClassName, resolveClassName(className, state))}
      {...props}
    />
  )
}

type ComboboxEmptyProps = BaseCombobox.Empty.Props

function ComboboxEmpty({ className, ...props }: ComboboxEmptyProps) {
  return (
    <BaseCombobox.Empty
      className={(state) =>
        cn(
          filterEmptyClassName,
          'pt-2 empty:h-0 empty:p-0 in-[[data-dify-combobox-popup]:has(input)]:pt-0',
          resolveClassName(className, state),
        )
      }
      {...props}
    />
  )
}

type ComboboxStatusProps = BaseCombobox.Status.Props

function ComboboxStatus({ className, ...props }: ComboboxStatusProps) {
  return (
    <BaseCombobox.Status
      className={(state) =>
        cn(
          'px-3 py-2 system-sm-regular text-text-tertiary empty:p-0',
          resolveClassName(className, state),
        )
      }
      {...props}
    />
  )
}

const comboboxChipsVariants = cva(
  'flex w-full min-w-0 cursor-text flex-wrap items-center gap-1 py-0.75 group-data-disabled/combobox:cursor-not-allowed group-data-readonly/combobox:cursor-default',
  {
    variants: {
      size: {
        sm: '',
        md: 'group-not-data-placeholder/combobox:-ms-1 group-not-data-placeholder/combobox:w-[calc(100%+--spacing(1))] group-not-data-placeholder/combobox:last:-me-1 group-not-data-placeholder/combobox:last:w-[calc(100%+--spacing(2))]',
        lg: 'group-not-data-placeholder/combobox:-ms-2 group-not-data-placeholder/combobox:w-[calc(100%+--spacing(2))] group-not-data-placeholder/combobox:last:-me-2 group-not-data-placeholder/combobox:last:w-[calc(100%+--spacing(4))]',
      } satisfies Record<ComboboxInputGroupSize, string>,
    },
    defaultVariants: {
      size: 'md',
    },
  },
)

type ComboboxChipsProps = BaseCombobox.Chips.Props

/**
 * Wraps the selected chips and the input of a multiple combobox inside `ComboboxInputGroup`.
 * The input's placeholder is hidden while anything is selected.
 * Renders a `<div>` element.
 */
function ComboboxChips({ className, ...props }: ComboboxChipsProps) {
  const size = React.use(ComboboxInputGroupSizeContext)
  return (
    <ComboboxInChipsContext value={true}>
      <BaseCombobox.Chips
        className={(state) =>
          cn(comboboxChipsVariants({ size }), resolveClassName(className, state))
        }
        {...props}
      />
    </ComboboxInChipsContext>
  )
}

type ComboboxChipProps = BaseCombobox.Chip.Props

/**
 * One selected value. Set `aria-invalid` to mark a value that needs attention.
 * Renders a `<div>` element.
 */
function ComboboxChip({ className, ...props }: ComboboxChipProps) {
  return (
    <BaseCombobox.Chip
      className={(state) =>
        cn(
          'inline-flex h-6 max-w-full min-w-0 cursor-default items-center gap-0.5 rounded-md border border-divider-deep bg-components-badge-white-to-dark ps-1.5 pe-1 system-xs-regular text-text-secondary data-readonly:pe-1.5',
          'not-data-disabled:aria-invalid:border-state-destructive-hover-alt not-data-disabled:aria-invalid:bg-state-destructive-hover not-data-disabled:aria-invalid:text-text-destructive',
          'data-disabled:cursor-not-allowed data-disabled:text-components-input-text-filled-disabled',
          insetFocusRingClassName,
          resolveClassName(className, state),
        )
      }
      {...props}
    />
  )
}

type ComboboxChipTextProps = React.ComponentProps<'span'>

/**
 * The text of a chip, truncated when the chip fills the row.
 * Renders a `<span>` element.
 */
function ComboboxChipText({ className, ...props }: ComboboxChipTextProps) {
  return <span className={cn('min-w-0 truncate', className)} {...props} />
}

function ComboboxChipRemove({ className, children, ...props }: ComboboxChipRemoveProps) {
  return (
    <BaseCombobox.ChipRemove
      aria-label={
        props['aria-label'] ?? (props['aria-labelledby'] ? undefined : 'Remove selected item')
      }
      className={(state) =>
        cn(
          'flex size-4 shrink-0 items-center justify-center rounded-sm text-text-tertiary group-data-readonly/combobox:hidden',
          'hover:bg-state-base-hover-alt hover:text-text-secondary',
          'data-disabled:cursor-not-allowed data-disabled:text-components-input-text-filled-disabled data-disabled:hover:bg-transparent data-disabled:hover:text-components-input-text-filled-disabled',
          focusRingClassName,
          resolveClassName(className, state),
        )
      }
      {...props}
    >
      {children ?? <span className="i-dify-ui-ri-close-line size-3.5" aria-hidden="true" />}
    </BaseCombobox.ChipRemove>
  )
}

type ComboboxChipRemoveProps = BaseCombobox.ChipRemove.Props

export {
  Combobox,
  ComboboxChip,
  ComboboxChipRemove,
  ComboboxChips,
  ComboboxChipText,
  ComboboxClear,
  ComboboxCollection,
  ComboboxEmpty,
  ComboboxGroup,
  ComboboxGroupLabel,
  ComboboxIcon,
  ComboboxInput,
  ComboboxInputGroup,
  ComboboxInputTrigger,
  ComboboxItem,
  ComboboxItemIndicator,
  ComboboxItemText,
  ComboboxLabel,
  ComboboxList,
  ComboboxPopup,
  ComboboxPortal,
  ComboboxPositioner,
  ComboboxRow,
  ComboboxSeparator,
  ComboboxStatus,
  ComboboxTrigger,
  ComboboxValue,
  createComboboxItems,
  useComboboxFilter,
  useComboboxFilteredItems,
}

export type {
  ComboboxActions,
  ComboboxChangeEventDetails,
  ComboboxChangeEventReason,
  ComboboxChipProps,
  ComboboxChipRemoveProps,
  ComboboxChipsProps,
  ComboboxChipTextProps,
  ComboboxClearProps,
  ComboboxCollectionProps,
  ComboboxEmptyProps,
  ComboboxGroupLabelProps,
  ComboboxGroupProps,
  ComboboxHighlightEventDetails,
  ComboboxHighlightEventReason,
  ComboboxIconProps,
  ComboboxInputGroupProps,
  ComboboxInputProps,
  ComboboxInputTriggerProps,
  ComboboxItemIndicatorProps,
  ComboboxItemProps,
  ComboboxItemTextProps,
  ComboboxLabelProps,
  ComboboxListProps,
  ComboboxOpenChangeEventDetails,
  ComboboxPopupProps,
  ComboboxPortalProps,
  ComboboxPositionerProps,
  ComboboxProps,
  ComboboxRowProps,
  ComboboxSeparatorProps,
  ComboboxStatusProps,
  ComboboxTriggerProps,
  ComboboxValueProps,
}
