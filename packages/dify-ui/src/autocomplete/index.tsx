'use client'

import type { NonNullableVariantProps } from '../internal/variant-props'
import { Autocomplete as BaseAutocomplete } from '@base-ui/react/autocomplete'
import { cva } from 'class-variance-authority'
import * as React from 'react'
import { cn } from '../cn'
import { insetFocusRingClassName } from '../internal/focus'
import { textControlGroupClassName } from '../internal/form-control'
import {
  floatingGroupLabelClassName,
  floatingItemIndicatorClassName,
  floatingPopupAnimationClassName,
  floatingSeparatorClassName,
  positionerClassName,
} from '../internal/overlay'
import { resolveClassName } from '../internal/resolve-class-name'

type AutocompleteActions = BaseAutocomplete.Root.Actions

type AutocompleteProps<ItemValue> = BaseAutocomplete.Root.Props<ItemValue>
type AutocompleteChangeEventReason = BaseAutocomplete.Root.ChangeEventReason
type AutocompleteChangeEventDetails = BaseAutocomplete.Root.ChangeEventDetails
type AutocompleteOpenChangeEventDetails = BaseAutocomplete.Root.OpenChangeEventDetails
type AutocompleteHighlightEventReason = BaseAutocomplete.Root.HighlightEventReason
type AutocompleteHighlightEventDetails = BaseAutocomplete.Root.HighlightEventDetails
type AutocompleteGroupedProps<Items extends readonly { items: readonly unknown[] }[]> = Omit<
  AutocompleteProps<Items[number]['items'][number]>,
  'items'
> & {
  /**
   * Groups of items to display in the list, each with its own `items` array.
   */
  items: Items
}
type AutocompleteFlatProps<ItemValue> = Omit<AutocompleteProps<ItemValue>, 'items'> & {
  /**
   * The items to display in the list.
   */
  items?: readonly ItemValue[]
}

/**
 * Groups all parts of an autocomplete for free-form text inputs with suggestions.
 * Doesn't render its own HTML element.
 *
 * Upstream: [Base UI Autocomplete](https://base-ui.com/react/components/autocomplete)
 */
function Autocomplete<Items extends readonly { items: readonly unknown[] }[]>(
  props: AutocompleteGroupedProps<Items>,
): React.JSX.Element
function Autocomplete<ItemValue>(props: AutocompleteFlatProps<ItemValue>): React.JSX.Element
function Autocomplete(props: AutocompleteProps<unknown>): React.JSX.Element {
  return <BaseAutocomplete.Root {...props} />
}

const AutocompleteValue = BaseAutocomplete.Value
const AutocompleteRow = BaseAutocomplete.Row
/**
 * Matches items against a query using `Intl.Collator` for robust string matching.
 */
const useAutocompleteFilter = BaseAutocomplete.useFilter
/**
 * Returns the internally filtered items.
 * Treat the result as read-only: it is internal state and may be a shared frozen array.
 */
const useAutocompleteFilteredItems: <Value>() => readonly Value[] =
  BaseAutocomplete.useFilteredItems

type AutocompleteValueProps = BaseAutocomplete.Value.Props
type AutocompleteRowProps = BaseAutocomplete.Row.Props

type AutocompleteGroupProps<Value = unknown> = Omit<BaseAutocomplete.Group.Props, 'items'> & {
  /**
   * The items rendered within this group.
   * Child `AutocompleteCollection` components use these items.
   */
  items?: readonly Value[]
}

function AutocompleteGroup<Value = unknown>(props: AutocompleteGroupProps<Value>) {
  return <BaseAutocomplete.Group {...props} />
}

type AutocompleteCollectionProps<Value = unknown> = Omit<
  BaseAutocomplete.Collection.Props,
  'children'
> & {
  /**
   * Renders each item of the surrounding group or list.
   */
  children: (item: Value, index: number) => React.ReactNode
}

function AutocompleteCollection<Value = unknown>(props: AutocompleteCollectionProps<Value>) {
  return <BaseAutocomplete.Collection {...props} />
}

// The popup is limited to the available height and lays its parts out in a column, so a status or input
// sharing it with the list leaves the list to shrink. The popup scrolls only when nothing can.
// Same layout as `ComboboxPopup`; keep the two local definitions aligned.
const autocompletePopupClassName = [
  'flex max-h-(--available-height) w-(--anchor-width) max-w-[min(28rem,var(--available-width))] flex-col overflow-x-hidden overflow-y-auto rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-lg outline-hidden',
]

// Same layout as `ComboboxList`; keep the two local definitions aligned.
const autocompleteListClassName = [
  'max-h-[min(20rem,var(--available-height))] overflow-y-auto overflow-x-hidden overscroll-contain p-1 outline-hidden scroll-py-1',
  'data-empty:max-h-none data-empty:p-0',
]

const autocompleteItemClassName = [
  'flex min-h-8 select-none items-center gap-2 rounded-lg px-2 py-1.5 text-text-secondary outline-hidden',
  'data-highlighted:bg-state-base-hover data-highlighted:text-text-primary',
  'data-disabled:cursor-not-allowed data-disabled:opacity-30',
]

// Same layout and size scale as `ComboboxInputGroup`; keep the two local definitions aligned. The
// group owns the horizontal padding and the gap, the input keeps a narrow inset, and the controls
// have no margins of their own.
const autocompleteInputGroupVariants = cva(
  [textControlGroupClassName, 'group/autocomplete items-center gap-0.5'],
  {
    variants: {
      /**
       * The size of the input group and the input and controls inside it.
       * @default 'md'
       */
      size: {
        sm: 'min-h-6 rounded-md px-1',
        md: 'min-h-8 rounded-lg px-2',
        lg: 'min-h-9 rounded-[10px] px-3',
      },
    },
    defaultVariants: {
      size: 'md',
    },
  },
)

type AutocompleteInputGroupSize = NonNullable<
  NonNullableVariantProps<typeof autocompleteInputGroupVariants>['size']
>

const AutocompleteInputGroupSizeContext = React.createContext<AutocompleteInputGroupSize>('md')

type AutocompleteInputGroupProps = BaseAutocomplete.InputGroup.Props &
  NonNullableVariantProps<typeof autocompleteInputGroupVariants>

function AutocompleteInputGroup({ className, size = 'md', ...props }: AutocompleteInputGroupProps) {
  return (
    <AutocompleteInputGroupSizeContext value={size}>
      <BaseAutocomplete.InputGroup
        className={(state) =>
          cn(autocompleteInputGroupVariants({ size }), resolveClassName(className, state))
        }
        {...props}
      />
    </AutocompleteInputGroupSizeContext>
  )
}

// Same as `comboboxInputVariants`; keep the two local definitions aligned.
const autocompleteInputVariants = cva(
  [
    'w-0 min-w-0 flex-1 appearance-none border-0 bg-transparent px-1 text-components-input-text-filled caret-primary-600 outline-hidden',
    'placeholder:text-components-input-text-placeholder',
    'disabled:cursor-not-allowed disabled:text-components-input-text-filled-disabled disabled:placeholder:text-components-input-text-disabled',
    'enabled:data-readonly:cursor-default',
  ],
  {
    variants: {
      // Vertical padding fills the group's min height exactly, so the group never grows past it.
      size: {
        sm: 'py-0.75 system-xs-regular',
        md: 'py-1.75 system-sm-regular',
        lg: 'py-1.75 system-md-regular',
      } satisfies Record<AutocompleteInputGroupSize, string>,
    },
    defaultVariants: {
      size: 'md',
    },
  },
)

type AutocompleteInputProps = Omit<BaseAutocomplete.Input.Props, 'size'>

function AutocompleteInput({ className, autoComplete = 'off', ...props }: AutocompleteInputProps) {
  const size = React.use(AutocompleteInputGroupSizeContext)
  return (
    <BaseAutocomplete.Input
      autoComplete={autoComplete}
      className={(state) =>
        cn(autocompleteInputVariants({ size }), resolveClassName(className, state))
      }
      {...props}
    />
  )
}

// Same as `comboboxControlVariants`; keep the two local definitions aligned.
const autocompleteControlVariants = cva(
  [
    'flex shrink-0 touch-manipulation items-center justify-center rounded-md text-text-tertiary',
    'hover:bg-components-input-bg-hover hover:text-text-secondary focus-visible:bg-components-input-bg-hover focus-visible:text-text-secondary',
    insetFocusRingClassName,
    'disabled:cursor-not-allowed disabled:hover:bg-transparent disabled:hover:text-text-tertiary disabled:focus-visible:bg-transparent',
    'group-data-disabled/autocomplete:cursor-not-allowed group-data-disabled/autocomplete:hover:bg-transparent group-data-disabled/autocomplete:focus-visible:bg-transparent',
    'data-readonly:not-data-disabled:cursor-default data-readonly:not-data-disabled:hover:bg-transparent data-readonly:not-data-disabled:hover:text-text-tertiary',
  ],
  {
    variants: {
      size: {
        sm: 'size-4',
        md: 'size-5',
        lg: 'size-5',
      } satisfies Record<AutocompleteInputGroupSize, string>,
    },
    defaultVariants: {
      size: 'md',
    },
  },
)

type AutocompleteTriggerProps = BaseAutocomplete.Trigger.Props

function AutocompleteTrigger({ className, children, ...props }: AutocompleteTriggerProps) {
  const size = React.use(AutocompleteInputGroupSizeContext)
  return (
    <BaseAutocomplete.Trigger
      aria-label={
        props['aria-label'] ??
        (props['aria-labelledby'] ? undefined : 'Open autocomplete suggestions')
      }
      className={(state) =>
        cn(
          'group/autocomplete-trigger',
          autocompleteControlVariants({ size }),
          resolveClassName(className, state),
        )
      }
      {...props}
    >
      {children ?? <span className="i-dify-ui-ri-arrow-down-s-line size-4" aria-hidden="true" />}
    </BaseAutocomplete.Trigger>
  )
}

type AutocompleteClearProps = BaseAutocomplete.Clear.Props

function AutocompleteClear({ className, children, ...props }: AutocompleteClearProps) {
  const size = React.use(AutocompleteInputGroupSizeContext)
  return (
    <BaseAutocomplete.Clear
      aria-label={
        props['aria-label'] ?? (props['aria-labelledby'] ? undefined : 'Clear autocomplete')
      }
      className={(state) =>
        cn(
          autocompleteControlVariants({ size }),
          'group-data-readonly/autocomplete:hidden data-ending-style:opacity-0 data-starting-style:opacity-0',
          resolveClassName(className, state),
        )
      }
      {...props}
    >
      {children ?? <span className="i-dify-ui-ri-close-line size-4" aria-hidden="true" />}
    </BaseAutocomplete.Clear>
  )
}

type AutocompleteIconProps = BaseAutocomplete.Icon.Props

/**
 * An icon that indicates the trigger button opens an autocomplete popup.
 * Renders a `<span>` element with a default chevron-down glyph; pass `children` to replace it.
 */
function AutocompleteIcon({ className, children, ...props }: AutocompleteIconProps) {
  return (
    <BaseAutocomplete.Icon
      data-dify-autocomplete-icon=""
      className={(state) =>
        cn(
          'flex shrink-0 items-center text-text-quaternary forced-colors:text-[ButtonText] forced-colors:forced-color-adjust-none group-data-disabled/autocomplete-trigger:forced-colors:text-[GrayText]',
          'group-data-popup-open/autocomplete-trigger:text-text-secondary group-[:hover:not([data-disabled],[data-readonly])]/autocomplete-trigger:text-text-secondary',
          resolveClassName(className, state),
        )
      }
      {...props}
    >
      {children ?? <span className="i-dify-ui-ri-arrow-down-s-line size-4" aria-hidden="true" />}
    </BaseAutocomplete.Icon>
  )
}

const AutocompletePortal = BaseAutocomplete.Portal
type AutocompletePortalProps = BaseAutocomplete.Portal.Props

type AutocompletePositionerProps = Omit<
  BaseAutocomplete.Positioner.Props,
  'align' | 'sideOffset'
> & {
  /**
   * How to align the popup relative to the specified side.
   * @default 'start'
   */
  align?: BaseAutocomplete.Positioner.Props['align']
  /**
   * Distance between the anchor and the popup in pixels.
   * Also accepts a function that returns the distance.
   * @default 4
   */
  sideOffset?: BaseAutocomplete.Positioner.Props['sideOffset']
}

function AutocompletePositioner({
  className,
  align = 'start',
  sideOffset = 4,
  ...props
}: AutocompletePositionerProps) {
  return (
    <BaseAutocomplete.Positioner
      align={align}
      sideOffset={sideOffset}
      className={(state) => cn(positionerClassName, resolveClassName(className, state))}
      {...props}
    />
  )
}

type AutocompletePopupProps = BaseAutocomplete.Popup.Props

function AutocompletePopup({ className, ...props }: AutocompletePopupProps) {
  return (
    <BaseAutocomplete.Popup
      className={(state) =>
        cn(
          autocompletePopupClassName,
          floatingPopupAnimationClassName,
          resolveClassName(className, state),
        )
      }
      {...props}
    />
  )
}

type AutocompleteListProps<Value = unknown> = Omit<BaseAutocomplete.List.Props, 'children'> & {
  /**
   * The list content, or a function that renders each item.
   */
  children?: React.ReactNode | ((item: Value, index: number) => React.ReactNode)
}

function AutocompleteList<Value = unknown>({ className, ...props }: AutocompleteListProps<Value>) {
  return (
    <BaseAutocomplete.List
      className={(state) => cn(autocompleteListClassName, resolveClassName(className, state))}
      {...props}
    />
  )
}

type AutocompleteItemProps<Value = unknown> = Omit<BaseAutocomplete.Item.Props, 'value'> & {
  /**
   * A unique value that identifies this item.
   */
  value?: Value
}

function AutocompleteItem<Value = unknown>({ className, ...props }: AutocompleteItemProps<Value>) {
  return (
    <BaseAutocomplete.Item
      className={(state) => cn(autocompleteItemClassName, resolveClassName(className, state))}
      {...props}
    />
  )
}

type AutocompleteItemTextProps = React.ComponentProps<'span'>

/**
 * The text label of an item, truncated to fit.
 * Renders a `<span>` element.
 */
function AutocompleteItemText({ className, ...props }: AutocompleteItemTextProps) {
  return <span className={cn('min-w-0 grow truncate system-sm-medium', className)} {...props} />
}

type AutocompleteGroupLabelProps = BaseAutocomplete.GroupLabel.Props

// The list's own padding supplies the rest of the inset, so the label text lines up with the
// item text.
function AutocompleteGroupLabel({ className, ...props }: AutocompleteGroupLabelProps) {
  return (
    <BaseAutocomplete.GroupLabel
      className={(state) =>
        cn(floatingGroupLabelClassName, 'px-2', resolveClassName(className, state))
      }
      {...props}
    />
  )
}

type AutocompleteSeparatorProps = BaseAutocomplete.Separator.Props

function AutocompleteSeparator({ className, ...props }: AutocompleteSeparatorProps) {
  return (
    <BaseAutocomplete.Separator
      className={(state) => cn(floatingSeparatorClassName, resolveClassName(className, state))}
      {...props}
    />
  )
}

type AutocompleteEmptyProps = BaseAutocomplete.Empty.Props

function AutocompleteEmpty({ className, ...props }: AutocompleteEmptyProps) {
  return (
    <BaseAutocomplete.Empty
      className={(state) =>
        cn(
          'px-3 py-2 system-sm-regular text-text-tertiary empty:h-0 empty:p-0',
          resolveClassName(className, state),
        )
      }
      {...props}
    />
  )
}

type AutocompleteStatusProps = BaseAutocomplete.Status.Props

function AutocompleteStatus({ className, ...props }: AutocompleteStatusProps) {
  return (
    <BaseAutocomplete.Status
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

/**
 * A trailing icon at the end of an item, an arrow by default.
 * Renders a `<span>` element.
 */
function AutocompleteItemIndicator({
  className,
  children,
  ...props
}: AutocompleteItemIndicatorProps) {
  return (
    <span className={cn(floatingItemIndicatorClassName, className)} {...props}>
      {children ?? (
        <span
          className="i-dify-ui-ri-arrow-right-line size-4 [&:dir(rtl)]:-scale-x-100"
          aria-hidden="true"
        />
      )}
    </span>
  )
}

type AutocompleteItemIndicatorProps = React.ComponentProps<'span'>

export {
  Autocomplete,
  AutocompleteClear,
  AutocompleteCollection,
  AutocompleteEmpty,
  AutocompleteGroup,
  AutocompleteGroupLabel,
  AutocompleteIcon,
  AutocompleteInput,
  AutocompleteInputGroup,
  AutocompleteItem,
  AutocompleteItemIndicator,
  AutocompleteItemText,
  AutocompleteList,
  AutocompletePopup,
  AutocompletePortal,
  AutocompletePositioner,
  AutocompleteRow,
  AutocompleteSeparator,
  AutocompleteStatus,
  AutocompleteTrigger,
  AutocompleteValue,
  useAutocompleteFilter,
  useAutocompleteFilteredItems,
}

export type {
  AutocompleteActions,
  AutocompleteChangeEventDetails,
  AutocompleteChangeEventReason,
  AutocompleteClearProps,
  AutocompleteCollectionProps,
  AutocompleteEmptyProps,
  AutocompleteFlatProps,
  AutocompleteGroupedProps,
  AutocompleteGroupLabelProps,
  AutocompleteGroupProps,
  AutocompleteHighlightEventDetails,
  AutocompleteHighlightEventReason,
  AutocompleteIconProps,
  AutocompleteInputGroupProps,
  AutocompleteInputProps,
  AutocompleteItemIndicatorProps,
  AutocompleteItemProps,
  AutocompleteItemTextProps,
  AutocompleteListProps,
  AutocompleteOpenChangeEventDetails,
  AutocompletePopupProps,
  AutocompletePortalProps,
  AutocompletePositionerProps,
  AutocompleteProps,
  AutocompleteRowProps,
  AutocompleteSeparatorProps,
  AutocompleteStatusProps,
  AutocompleteTriggerProps,
  AutocompleteValueProps,
}
