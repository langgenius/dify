import type {
  ToggleChangeEventDetails,
  ToggleChangeEventReason,
  ToggleProps,
} from '@langgenius/dify-ui/toggle'
import { Toggle } from '@langgenius/dify-ui/toggle'
import { expectTypeOf } from 'vite-plus/test'

type FormatAction = 'bold' | 'italic'

export function toggleGenericAndPressedTypeContract(
  format: FormatAction,
  pressed: boolean,
  onPressedChange: (nextPressed: boolean, details: ToggleChangeEventDetails) => void,
) {
  expectTypeOf<ToggleProps['value']>().toEqualTypeOf<string | undefined>()
  expectTypeOf<ToggleProps<FormatAction>['value']>().toEqualTypeOf<FormatAction | undefined>()

  const controlled = (
    <Toggle<FormatAction>
      value="bold"
      pressed={pressed}
      onPressedChange={(nextPressed, details) => {
        expectTypeOf(nextPressed).toEqualTypeOf<boolean>()
        expectTypeOf(details).toEqualTypeOf<ToggleChangeEventDetails>()
        expectTypeOf(details.reason).toEqualTypeOf<ToggleChangeEventReason>()
        expectTypeOf(details.reason).toEqualTypeOf<'none'>()
        expectTypeOf(details.event).toEqualTypeOf<Event>()
        details.cancel()
        details.allowPropagation()
        onPressedChange(nextPressed, details)
      }}
      className={(state) => {
        expectTypeOf(state.pressed).toEqualTypeOf<boolean>()
        expectTypeOf(state.disabled).toEqualTypeOf<boolean>()
        return state.pressed ? 'bg-state-accent-active' : undefined
      }}
      style={(state) => ({ opacity: state.disabled ? 0.5 : 1 })}
    />
  )

  const inferredValue = (
    <Toggle
      value={format}
      defaultPressed
      onPressedChange={(nextPressed) => {
        expectTypeOf(nextPressed).toEqualTypeOf<boolean>()
      }}
      render={(props, state) => (
        <button {...props} type="button" data-state-pressed={state.pressed} />
      )}
    />
  )

  const defaultStringValue = <Toggle value="pin" />

  return {
    controlled,
    inferredValue,
    defaultStringValue,
  }
}

export function toggleInvalidTypeContract() {
  // @ts-expect-error Toggle Value generic is constrained to string.
  type InvalidGeneric = ToggleProps<number>

  // @ts-expect-error Toggle<FormatAction> rejects string values outside FormatAction.
  const invalidUnionValue = <Toggle<FormatAction> value="underline" />

  // @ts-expect-error Toggle value cannot be a number.
  const numericValue = <Toggle value={123} />

  // @ts-expect-error Toggle pressed must be a boolean.
  const invalidPressed = <Toggle pressed="true" />

  // @ts-expect-error Toggle defaultPressed must be a boolean.
  const invalidDefaultPressed = <Toggle defaultPressed={1} />

  const invalidOnPressedChangeParam = (
    // @ts-expect-error onPressedChange receives a boolean pressed state, not string.
    <Toggle onPressedChange={(nextPressed: string) => void nextPressed} />
  )

  const invalidEventDetailsReason = (
    <Toggle
      // @ts-expect-error ToggleChangeEventDetails reason is 'none', not an arbitrary string literal.
      onPressedChange={(_pressed, details: { reason: 'click' }) => void details}
    />
  )

  return {
    invalidGeneric: null as InvalidGeneric | null,
    invalidUnionValue,
    numericValue,
    invalidPressed,
    invalidDefaultPressed,
    invalidOnPressedChangeParam,
    invalidEventDetailsReason,
  }
}
