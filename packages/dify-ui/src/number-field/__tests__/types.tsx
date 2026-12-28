import type {
  NumberFieldChangeEventDetails,
  NumberFieldChangeEventReason,
  NumberFieldCommitEventDetails,
  NumberFieldCommitEventReason,
  NumberFieldGroupProps,
  NumberFieldProps,
  NumberFieldSize,
} from '@langgenius/dify-ui/number-field'
import {
  NumberField,
  NumberFieldControls,
  NumberFieldDecrement,
  NumberFieldGroup,
  NumberFieldIncrement,
  NumberFieldInput,
  NumberFieldUnit,
} from '@langgenius/dify-ui/number-field'
import { expectTypeOf } from 'vite-plus/test'

export function numberFieldTypeContracts(optionalSize?: NumberFieldSize) {
  expectTypeOf<NumberFieldSize>().toEqualTypeOf<'sm' | 'md' | 'lg'>()
  expectTypeOf<NumberFieldGroupProps['size']>().toEqualTypeOf<NumberFieldSize | undefined>()

  expectTypeOf<NonNullable<NumberFieldProps['onValueChange']>>().toEqualTypeOf<
    (value: number | null, eventDetails: NumberFieldChangeEventDetails) => void
  >()
  expectTypeOf<NonNullable<NumberFieldProps['onValueCommitted']>>().toEqualTypeOf<
    (value: number | null, eventDetails: NumberFieldCommitEventDetails) => void
  >()

  const composition = (
    <NumberField
      defaultValue={10}
      onValueChange={(value, details) => {
        expectTypeOf(value).toEqualTypeOf<number | null>()
        expectTypeOf(details).toEqualTypeOf<NumberFieldChangeEventDetails>()
        expectTypeOf(details.reason).toEqualTypeOf<NumberFieldChangeEventReason>()
        details.cancel()
      }}
      onValueCommitted={(value, details) => {
        expectTypeOf(value).toEqualTypeOf<number | null>()
        expectTypeOf(details).toEqualTypeOf<NumberFieldCommitEventDetails>()
        expectTypeOf(details.reason).toEqualTypeOf<NumberFieldCommitEventReason>()
      }}
    >
      <NumberFieldGroup size="lg">
        <NumberFieldInput />
        <NumberFieldUnit>tokens</NumberFieldUnit>
        <NumberFieldControls>
          <NumberFieldIncrement />
          <NumberFieldDecrement />
        </NumberFieldControls>
      </NumberFieldGroup>
    </NumberField>
  )

  const explicitUndefinedSize = (
    <NumberField value={null}>
      <NumberFieldGroup size={undefined}>
        <NumberFieldInput />
        <NumberFieldUnit>%</NumberFieldUnit>
        <NumberFieldControls>
          <NumberFieldIncrement />
          <NumberFieldDecrement />
        </NumberFieldControls>
      </NumberFieldGroup>
    </NumberField>
  )
  const forwardedSize = (
    <NumberField value={null}>
      <NumberFieldGroup size={optionalSize}>
        <NumberFieldInput />
      </NumberFieldGroup>
    </NumberField>
  )

  // @ts-expect-error NumberFieldGroup size does not accept null.
  const nullGroupSize = <NumberFieldGroup size={null} />
  // @ts-expect-error NumberFieldInput inherits size from NumberFieldGroup.
  const stringInputSize = <NumberFieldInput size="lg" />

  const nonNullableChange = (
    // @ts-expect-error NumberField onValueChange emits number | null when cleared.
    <NumberField onValueChange={(_value: number) => {}} />
  )
  // @ts-expect-error NumberField defaultValue must be numeric.
  const stringDefaultValue = <NumberField defaultValue="10" />
  // @ts-expect-error NumberField exposes onValueChange instead of native onChange.
  const nativeOnChange = <NumberField onChange={() => {}} />

  return {
    composition,
    explicitUndefinedSize,
    forwardedSize,
    nullGroupSize,
    stringInputSize,
    nonNullableChange,
    stringDefaultValue,
    nativeOnChange,
  }
}
