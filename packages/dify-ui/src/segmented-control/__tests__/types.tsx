import type {
  SegmentedControlItemProps,
  SegmentedControlProps,
} from '@langgenius/dify-ui/segmented-control'
import {
  SegmentedControl,
  SegmentedControlDivider,
  SegmentedControlItem,
} from '@langgenius/dify-ui/segmented-control'
import { expectTypeOf } from 'vite-plus/test'

type ViewMode = 'list' | 'grid'
type PageSize = 10 | 20 | 50

export function segmentedControlGenericAndUnionTypeContract(
  viewMode: ViewMode,
  pageSize: PageSize,
) {
  expectTypeOf<SegmentedControlItemProps<ViewMode>['value']>().toEqualTypeOf<ViewMode>()

  const controlled = (
    <SegmentedControl
      aria-label="View mode"
      value={viewMode}
      onValueChange={(next, details) => {
        expectTypeOf(next).toEqualTypeOf<ViewMode>()
        expectTypeOf(details.reason).toEqualTypeOf<'none'>()
        details.cancel()
      }}
      className={(state) => (state.disabled ? 'opacity-50' : undefined)}
    >
      <SegmentedControlItem<ViewMode>
        value="list"
        className={(state) => {
          expectTypeOf(state.checked).toEqualTypeOf<boolean>()
          return state.checked ? 'font-medium' : undefined
        }}
      >
        List
      </SegmentedControlItem>
      <SegmentedControlDivider />
      <SegmentedControlItem<ViewMode> value="grid">Grid</SegmentedControlItem>
    </SegmentedControl>
  )

  const uncontrolled = (
    <SegmentedControl
      aria-label="Page size"
      defaultValue={pageSize}
      onValueChange={(next) => {
        expectTypeOf(next).toEqualTypeOf<PageSize>()
      }}
    >
      <SegmentedControlItem<PageSize> value={10}>10</SegmentedControlItem>
      <SegmentedControlItem<PageSize> value={20}>20</SegmentedControlItem>
      <SegmentedControlItem<PageSize> value={50}>50</SegmentedControlItem>
    </SegmentedControl>
  )

  const propsTypeCheck: SegmentedControlProps<ViewMode> = {
    value: 'list',
    onValueChange: (next) => {
      expectTypeOf(next).toEqualTypeOf<ViewMode>()
    },
  }

  return {
    controlled,
    uncontrolled,
    propsTypeCheck,
  }
}

export function segmentedControlDiscriminatedAndInvalidTypeContract(viewMode: ViewMode) {
  const missingSelection = (
    // @ts-expect-error SegmentedControl requires either value or defaultValue.
    <SegmentedControl aria-label="Missing value">
      <SegmentedControlItem value="list">List</SegmentedControlItem>
    </SegmentedControl>
  )

  const conflictingControlledAndUncontrolled = (
    // @ts-expect-error SegmentedControl forbids passing both value and defaultValue.
    <SegmentedControl<ViewMode>
      aria-label="Conflicting selection"
      value={viewMode}
      defaultValue={'grid' as ViewMode}
      onValueChange={() => {}}
    >
      <SegmentedControlItem<ViewMode> value="list">List</SegmentedControlItem>
    </SegmentedControl>
  )

  const defaultStringValue: string = 'grid'
  const conflictingStringProps = (
    // @ts-expect-error Controlled and uncontrolled props are mutually exclusive even without explicit generics.
    <SegmentedControl
      aria-label="Conflicting string"
      value="list"
      defaultValue={defaultStringValue}
    />
  )

  const invalidValueType = (
    // @ts-expect-error Controlled value must match ViewMode.
    <SegmentedControl<ViewMode> aria-label="Invalid value" value="table" onValueChange={() => {}} />
  )

  const invalidDefaultValueType = (
    // @ts-expect-error Uncontrolled defaultValue must match PageSize.
    <SegmentedControl<PageSize> aria-label="Invalid default" defaultValue={25} />
  )

  const narrowedCallbackParam = (
    <SegmentedControl<ViewMode>
      aria-label="Narrowed callback"
      value={viewMode}
      // @ts-expect-error Callback parameter cannot narrow ViewMode to a single member.
      onValueChange={(next: 'list') => void next}
    />
  )

  const invalidItemValue = (
    // @ts-expect-error SegmentedControlItem<ViewMode> rejects values outside ViewMode.
    <SegmentedControlItem<ViewMode> value="table">Table</SegmentedControlItem>
  )

  const invalidNumericItemValue = (
    // @ts-expect-error SegmentedControlItem<PageSize> rejects numbers outside PageSize.
    <SegmentedControlItem<PageSize> value={25}>25</SegmentedControlItem>
  )

  // @ts-expect-error SegmentedControlItem requires a value prop.
  const missingItemValue = <SegmentedControlItem>Missing</SegmentedControlItem>

  return {
    missingSelection,
    conflictingControlledAndUncontrolled,
    conflictingStringProps,
    invalidValueType,
    invalidDefaultValueType,
    narrowedCallbackParam,
    invalidItemValue,
    invalidNumericItemValue,
    missingItemValue,
  }
}
