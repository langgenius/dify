import type {
  CheckboxGroupChangeEventDetails,
  CheckboxGroupChangeEventReason,
  CheckboxGroupProps,
} from '@langgenius/dify-ui/checkbox-group'
import type * as React from 'react'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { CheckboxGroup } from '@langgenius/dify-ui/checkbox-group'
import { expectTypeOf } from 'vite-plus/test'

export function checkboxGroupTypeContracts(divRef: React.Ref<HTMLDivElement>) {
  expectTypeOf<CheckboxGroupChangeEventReason>().toEqualTypeOf<'none'>()
  expectTypeOf<CheckboxGroupProps['value']>().toEqualTypeOf<string[] | undefined>()
  expectTypeOf<CheckboxGroupProps['defaultValue']>().toEqualTypeOf<string[] | undefined>()
  expectTypeOf<CheckboxGroupProps['allValues']>().toEqualTypeOf<string[] | undefined>()
  expectTypeOf<NonNullable<CheckboxGroupProps['onValueChange']>>().toEqualTypeOf<
    (value: string[], eventDetails: CheckboxGroupChangeEventDetails) => void
  >()

  const controlled = (
    <CheckboxGroup
      ref={divRef}
      value={['read']}
      allValues={['read', 'write']}
      aria-label="Permissions"
      onValueChange={(value, details) => {
        expectTypeOf(value).toEqualTypeOf<string[]>()
        expectTypeOf(details).toEqualTypeOf<CheckboxGroupChangeEventDetails>()
        expectTypeOf(details.reason).toEqualTypeOf<CheckboxGroupChangeEventReason>()
        expectTypeOf(details.event).toEqualTypeOf<Event>()
        details.cancel()
        details.allowPropagation()
      }}
      className={(state) => {
        expectTypeOf(state.disabled).toEqualTypeOf<boolean>()
        return state.disabled ? 'opacity-50' : undefined
      }}
      style={(state) => ({ opacity: state.disabled ? 0.5 : 1 })}
    >
      <Checkbox parent aria-label="All permissions" />
      <Checkbox value="read" aria-label="Read" />
      <Checkbox value="write" aria-label="Write" />
    </CheckboxGroup>
  )

  const uncontrolled = (
    <CheckboxGroup defaultValue={['search']} disabled={false} aria-label="Features">
      <Checkbox value="search" aria-label="Search" />
    </CheckboxGroup>
  )

  // @ts-expect-error CheckboxGroup value must be a string array, not a single string.
  const stringValue = <CheckboxGroup value="read" />

  // @ts-expect-error CheckboxGroup value only accepts string arrays.
  const numberArrayValue = <CheckboxGroup value={[1, 2]} />

  // @ts-expect-error CheckboxGroup value does not accept null.
  const nullValue = <CheckboxGroup value={null} />

  // @ts-expect-error CheckboxGroup defaultValue only accepts string arrays.
  const numberArrayDefaultValue = <CheckboxGroup defaultValue={[1]} />

  // @ts-expect-error CheckboxGroup allValues only accepts string arrays.
  const numberArrayAllValues = <CheckboxGroup allValues={[1, 2]} />

  // @ts-expect-error CheckboxGroup allValues must be a string array.
  const stringAllValues = <CheckboxGroup allValues="read" />

  const invalidCallbackArray = (
    // @ts-expect-error onValueChange receives string[], not number[].
    <CheckboxGroup onValueChange={(value: number[]) => value} />
  )

  const invalidCallbackString = (
    // @ts-expect-error onValueChange receives string[], not a single string.
    <CheckboxGroup onValueChange={(value: string) => value} />
  )

  return {
    controlled,
    invalidCallbackArray,
    invalidCallbackString,
    nullValue,
    numberArrayAllValues,
    numberArrayDefaultValue,
    numberArrayValue,
    stringAllValues,
    stringValue,
    uncontrolled,
  }
}
