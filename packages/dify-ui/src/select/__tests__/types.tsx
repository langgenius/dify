import type {
  SelectActions,
  SelectChangeEventDetails,
  SelectChangeEventReason,
  SelectFilterProviderChangeEventDetails,
  SelectFilterProviderChangeEventReason,
  SelectHighlightEventDetails,
  SelectIconProps,
  SelectOpenChangeEventDetails,
  SelectProps,
} from '@langgenius/dify-ui/select'
import {
  Select,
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
  SelectTrigger,
  SelectValue,
  useSelectFilter,
} from '@langgenius/dify-ui/select'
import * as React from 'react'
import { expectTypeOf } from 'vite-plus/test'

type Region = 'us-east' | 'eu-west' | 'ap-southeast'

type ModelOption = {
  id: string
  label: string
  deprecated?: boolean
}

export function selectActionsTypeContract() {
  const actionsRef = React.createRef<SelectActions>()
  expectTypeOf(actionsRef.current).toEqualTypeOf<
    NonNullable<SelectProps<string>['actionsRef']>['current']
  >()
  return <Select actionsRef={actionsRef} />
}

export function selectSingleModeTypeContract(
  region: Region,
  nullableRegion: Region | null,
  regions: Region[],
  triggerRef: React.Ref<HTMLButtonElement>,
) {
  const inferred = (
    <Select
      defaultValue={region}
      onValueChange={(value, details) => {
        expectTypeOf(value).toEqualTypeOf<Region | null>()
        expectTypeOf(details).toEqualTypeOf<SelectChangeEventDetails>()
        expectTypeOf(details.reason).toEqualTypeOf<SelectChangeEventReason>()
      }}
    >
      <SelectLabel>Region</SelectLabel>
      <SelectTrigger ref={triggerRef} size="md">
        <SelectValue<Region>>
          {(selected) => {
            expectTypeOf(selected).toEqualTypeOf<Region | null>()
            return selected ?? 'Choose region'
          }}
        </SelectValue>
        <SelectIcon />
      </SelectTrigger>
      <SelectContent>
        <SelectItem<Region> value="us-east">
          <SelectItemText>US East</SelectItemText>
          <SelectItemIndicator />
        </SelectItem>
      </SelectContent>
    </Select>
  )

  const controlledSingle = (
    <Select<Region, false>
      multiple={false}
      value={nullableRegion}
      defaultValue="us-east"
      onValueChange={(value) => {
        expectTypeOf(value).toEqualTypeOf<Region | null>()
      }}
    >
      <SelectTrigger size="sm">
        <SelectValue<Region>
          className={(state) => {
            expectTypeOf(state.value).toEqualTypeOf<Region | null>()
            expectTypeOf(state.placeholder).toEqualTypeOf<boolean>()
            return state.placeholder ? 'opacity-50' : undefined
          }}
          style={(state) => {
            expectTypeOf(state.value).toEqualTypeOf<Region | null>()
            return { opacity: state.placeholder ? 0.5 : 1 }
          }}
          render={(props, state) => {
            expectTypeOf(state.value).toEqualTypeOf<Region | null>()
            return <span {...props} data-placeholder={state.placeholder} />
          }}
        />
        <SelectIcon
          className={(state) => {
            expectTypeOf(state.open).toEqualTypeOf<boolean>()
            return state.open ? 'rotate-180' : undefined
          }}
        >
          <span>v</span>
        </SelectIcon>
      </SelectTrigger>
      <SelectContent>
        <SelectItem<Region> value="eu-west">
          <SelectItemText>Europe West</SelectItemText>
        </SelectItem>
      </SelectContent>
    </Select>
  )

  const nonNullableCallback = (
    <Select<Region>
      defaultValue="us-east"
      // @ts-expect-error Single-select onValueChange must accept null when cleared.
      onValueChange={(_value: Region) => {}}
    />
  )

  // @ts-expect-error Single-select value cannot be an array.
  const arrayValueInSingle = <Select<Region> value={regions} />

  // @ts-expect-error Explicit single-select mode cannot accept an array defaultValue.
  const arrayDefaultInSingle = <Select<Region, false> multiple={false} defaultValue={regions} />

  // @ts-expect-error Value must belong to the Region union.
  const mismatchedSingleValue = <Select<Region> value="cn-north" />

  // @ts-expect-error Default value must belong to the Region union.
  const mismatchedSingleDefault = <Select<Region> defaultValue={42} />

  return {
    inferred,
    controlledSingle,
    nonNullableCallback,
    arrayValueInSingle,
    arrayDefaultInSingle,
    mismatchedSingleValue,
    mismatchedSingleDefault,
  }
}

export function selectMultipleModeTypeContract(
  region: Region,
  regions: Region[],
  readonlyRegions: readonly Region[],
) {
  const inferredMultiple = (
    <Select
      multiple
      value={readonlyRegions}
      onValueChange={(value, details) => {
        expectTypeOf(value).toEqualTypeOf<Region[]>()
        expectTypeOf(details).toEqualTypeOf<SelectChangeEventDetails>()
      }}
    >
      <SelectTrigger size="lg">
        <SelectValue<Region, true>>
          {(selected) => {
            expectTypeOf(selected).toEqualTypeOf<readonly Region[] | null>()
            // @ts-expect-error Multiple-selection display values are read-only arrays.
            if (selected) selected[0] = 'us-east'
            return selected?.join(', ') ?? 'None'
          }}
        </SelectValue>
        <SelectIcon />
      </SelectTrigger>
    </Select>
  )

  const inferredUncontrolledMultiple = (
    <Select
      multiple
      defaultValue={readonlyRegions}
      onValueChange={(value) => {
        expectTypeOf(value).toEqualTypeOf<Region[]>()
      }}
    />
  )

  const explicitMultiple = (
    <Select<Region, true>
      multiple
      value={null}
      defaultValue={regions}
      onValueChange={(value) => {
        expectTypeOf(value).toEqualTypeOf<Region[]>()
      }}
    />
  )

  const missingMultipleProp = (
    // @ts-expect-error Literal multiple=true generic requires the multiple prop at runtime.
    <Select<Region, true> value={regions} />
  )

  const scalarValueInMultiple = (
    // @ts-expect-error Multiple-select value must be an array or null, not a scalar.
    <Select<Region, true> multiple value={region} />
  )

  const inferredScalarValueInMultiple = (
    // @ts-expect-error Passing multiple infers array selection and rejects a scalar value.
    <Select multiple value={region} />
  )

  const scalarDefaultInMultiple = (
    // @ts-expect-error Multiple-select defaultValue must be an array or null, not a scalar.
    <Select<Region, true> multiple defaultValue={region} />
  )

  const nullableCallbackInMultiple = (
    <Select<Region, true>
      multiple
      value={regions}
      // @ts-expect-error Multiple-select onValueChange receives Region[], never null or scalar.
      onValueChange={(_value: Region | null) => {}}
    />
  )

  const narrowedArrayCallbackInMultiple = (
    <Select<Region, true>
      multiple
      value={regions}
      // @ts-expect-error Multiple-select onValueChange cannot narrow Region[] to a single literal array.
      onValueChange={(_value: 'us-east'[]) => {}}
    />
  )

  const mismatchedArrayItem = (
    // @ts-expect-error Multiple-select array elements must satisfy Region.
    <Select<Region, true> multiple value={['cn-north']} />
  )

  return {
    inferredMultiple,
    inferredUncontrolledMultiple,
    explicitMultiple,
    missingMultipleProp,
    scalarValueInMultiple,
    inferredScalarValueInMultiple,
    scalarDefaultInMultiple,
    nullableCallbackInMultiple,
    narrowedArrayCallbackInMultiple,
    mismatchedArrayItem,
  }
}

export function selectItemsAndPartsTypeContract(selectedModel: ModelOption) {
  const objectValues = (
    <Select<ModelOption>
      value={selectedModel}
      itemToStringLabel={(item) => {
        expectTypeOf(item).toEqualTypeOf<ModelOption>()
        return item.label
      }}
      itemToStringValue={(item) => {
        expectTypeOf(item).toEqualTypeOf<ModelOption>()
        return item.id
      }}
      isItemEqualToValue={(itemValue, value) => {
        expectTypeOf(itemValue).toEqualTypeOf<ModelOption>()
        expectTypeOf(value).toEqualTypeOf<ModelOption>()
        return itemValue.id === value.id
      }}
      onValueChange={(value) => {
        expectTypeOf(value).toEqualTypeOf<ModelOption | null>()
      }}
      onOpenChange={(open, details) => {
        expectTypeOf(open).toEqualTypeOf<boolean>()
        expectTypeOf(details).toEqualTypeOf<SelectOpenChangeEventDetails>()
        details.preventUnmountOnClose()
      }}
    >
      <SelectTrigger size="md" className={(state) => (state.open ? 'text-text-accent' : undefined)}>
        <SelectValue<ModelOption> />
        <SelectIcon />
      </SelectTrigger>
      <SelectContent side="bottom" align="start" sideOffset={4}>
        <SelectGroup>
          <SelectGroupLabel>Models</SelectGroupLabel>
          <SelectItem<ModelOption> value={selectedModel}>
            <SelectItemText>{selectedModel.label}</SelectItemText>
            <SelectItemIndicator />
          </SelectItem>
        </SelectGroup>
      </SelectContent>
    </Select>
  )

  const recordItems = (
    <Select<Region>
      items={{
        'us-east': 'US East',
        'eu-west': 'Europe West',
        'ap-southeast': 'Asia Pacific',
      }}
      defaultValue="us-east"
    />
  )

  const labeledItems = (
    <Select<Region>
      items={[
        { label: 'US East', value: 'us-east' },
        { label: 'Europe West', value: 'eu-west' },
      ]}
      defaultValue="us-east"
    />
  )

  const groupedItems = (
    <Select<Region>
      items={[
        {
          value: 'Americas',
          items: [{ label: 'US East', value: 'us-east' }],
        },
      ]}
      defaultValue="us-east"
    />
  )

  // @ts-expect-error items expects a label map, labeled item array, or group array, not bare strings.
  const invalidItems = <Select<Region> items={['us-east', 'eu-west']} />

  const mismatchedLabelFormatterParam = (
    // @ts-expect-error itemToStringLabel receives the object Value type, not string.
    <Select<ModelOption> itemToStringLabel={(item: string) => item} />
  )

  const invalidLabelFormatterReturn = (
    // @ts-expect-error itemToStringLabel must return a string.
    <Select<ModelOption> itemToStringLabel={(item) => item.deprecated} />
  )

  // @ts-expect-error SelectItem<Region> rejects values outside Region.
  const invalidItemValue = <SelectItem<Region> value="cn-north" />

  // @ts-expect-error SelectItem<ModelOption> rejects incompatible object shapes.
  const invalidObjectItemValue = <SelectItem<ModelOption> value={{ id: 'gpt-5', label: 123 }} />

  // @ts-expect-error SelectTrigger size does not accept null.
  const nullTriggerSize = <SelectTrigger size={null} />

  // @ts-expect-error SelectTrigger size only accepts sm, md, or lg.
  const invalidTriggerSize = <SelectTrigger size="xl" />

  // @ts-expect-error SelectItemIndicator owns its check icon and rejects children.
  const indicatorWithChildren = <SelectItemIndicator>*</SelectItemIndicator>

  const iconProps: SelectIconProps = {
    className: (state) => (state.open ? 'rotate-180' : undefined),
    children: <span>v</span>,
  }

  // @ts-expect-error SelectContent requires children.
  const emptyContent = <SelectContent />

  return {
    objectValues,
    recordItems,
    labeledItems,
    groupedItems,
    invalidItems,
    mismatchedLabelFormatterParam,
    invalidLabelFormatterReturn,
    invalidItemValue,
    invalidObjectItemValue,
    nullTriggerSize,
    invalidTriggerSize,
    indicatorWithChildren,
    iconProps,
    emptyContent,
  }
}

export function SelectFilterTypeContract({ regions }: { regions: Region[] }) {
  const { contains } = useSelectFilter()
  return (
    <SelectFilterProvider
      filter={(text, query) => contains(text, query)}
      onValueChange={(query, details) => {
        expectTypeOf(query).toEqualTypeOf<string>()
        expectTypeOf(details).toEqualTypeOf<SelectFilterProviderChangeEventDetails>()
        expectTypeOf(details.reason).toEqualTypeOf<SelectFilterProviderChangeEventReason>()
        expectTypeOf(details.isItemPress).toEqualTypeOf<boolean | undefined>()
      }}
    >
      <Select<Region, true>
        multiple
        onItemHighlighted={(value, details) => {
          expectTypeOf(value).toEqualTypeOf<Region | undefined>()
          expectTypeOf(details).toEqualTypeOf<SelectHighlightEventDetails>()
        }}
      >
        <SelectTrigger>
          <SelectValue placeholder="Choose regions" />
        </SelectTrigger>
        <SelectPortal>
          <SelectPositioner>
            <SelectPopup>
              <SelectInputGroup>
                <SelectInput aria-label="Filter regions" />
              </SelectInputGroup>
              <SelectEmpty>No regions match</SelectEmpty>
              <SelectList>
                {regions.map((region) => (
                  <SelectItem<Region> key={region} value={region}>
                    <SelectItemText>{region}</SelectItemText>
                  </SelectItem>
                ))}
              </SelectList>
            </SelectPopup>
          </SelectPositioner>
        </SelectPortal>
      </Select>
    </SelectFilterProvider>
  )
}
