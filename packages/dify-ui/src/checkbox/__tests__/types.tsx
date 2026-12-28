import type {
  CheckboxChangeEventDetails,
  CheckboxChangeEventReason,
  CheckboxProps,
  CheckboxSkeletonProps,
} from '@langgenius/dify-ui/checkbox'
import type { SkeletonProps } from '@langgenius/dify-ui/skeleton'
import type * as React from 'react'
import { Checkbox, CheckboxSkeleton } from '@langgenius/dify-ui/checkbox'
import { expectTypeOf } from 'vite-plus/test'

export function checkboxTypeContracts(
  rootRef: React.Ref<HTMLElement>,
  inputRef: React.Ref<HTMLInputElement>,
  skeletonRef: React.Ref<HTMLSpanElement>,
) {
  expectTypeOf<CheckboxChangeEventReason>().toEqualTypeOf<'none'>()
  expectTypeOf<NonNullable<CheckboxProps['onCheckedChange']>>().toEqualTypeOf<
    (checked: boolean, eventDetails: CheckboxChangeEventDetails) => void
  >()
  expectTypeOf<CheckboxSkeletonProps>().toEqualTypeOf<SkeletonProps>()

  const controlled = (
    <Checkbox
      ref={rootRef}
      inputRef={inputRef}
      checked
      indeterminate={false}
      readOnly={false}
      required
      name="terms"
      value="accepted"
      uncheckedValue="declined"
      aria-label="Accept terms"
      onCheckedChange={(checked, details) => {
        expectTypeOf(checked).toEqualTypeOf<boolean>()
        expectTypeOf(details).toEqualTypeOf<CheckboxChangeEventDetails>()
        expectTypeOf(details.reason).toEqualTypeOf<CheckboxChangeEventReason>()
        expectTypeOf(details.event).toEqualTypeOf<Event>()
        details.cancel()
        details.allowPropagation()
      }}
      className={(state) => {
        expectTypeOf(state.checked).toEqualTypeOf<boolean>()
        expectTypeOf(state.indeterminate).toEqualTypeOf<boolean>()
        expectTypeOf(state.disabled).toEqualTypeOf<boolean>()
        expectTypeOf(state.readOnly).toEqualTypeOf<boolean>()
        expectTypeOf(state.required).toEqualTypeOf<boolean>()
        return state.checked ? 'border-transparent' : undefined
      }}
      style={(state) => ({ opacity: state.disabled ? 0.5 : 1 })}
    />
  )

  const uncontrolledAndParent = [
    <Checkbox key="default" defaultChecked aria-label="Default checked" />,
    <Checkbox key="parent" parent aria-label="Select all" />,
    <CheckboxSkeleton key="skeleton" ref={skeletonRef} className="size-4" />,
  ]

  // @ts-expect-error Checkbox owns its indicator glyph and forbids children.
  const withChildren = <Checkbox aria-label="Accept">Custom indicator</Checkbox>

  // @ts-expect-error checked must be a boolean.
  const invalidChecked = <Checkbox checked="true" aria-label="Accept" />

  // @ts-expect-error Checkbox value identifies the option in a group or form and must be a string.
  const invalidValue = <Checkbox value={123} aria-label="Accept" />

  const invalidCallback = (
    // @ts-expect-error onCheckedChange receives a boolean checked state.
    <Checkbox aria-label="Accept" onCheckedChange={(checked: string) => checked} />
  )

  // @ts-expect-error CheckboxSkeleton is a decorative placeholder without checkbox state props.
  const skeletonWithChecked = <CheckboxSkeleton checked />

  return {
    controlled,
    invalidCallback,
    invalidChecked,
    invalidValue,
    skeletonWithChecked,
    uncontrolledAndParent,
    withChildren,
  }
}
