import type {
  NumberFieldChangeEventDetails,
  NumberFieldChangeEventReason,
  NumberFieldCommitEventDetails,
  NumberFieldCommitEventReason,
  NumberFieldDecrementProps,
  NumberFieldGroupProps,
  NumberFieldIncrementProps,
  NumberFieldInputProps,
  NumberFieldProps,
  NumberFieldSize,
  NumberFieldUnitProps,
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
  expectTypeOf<NumberFieldSize>().toEqualTypeOf<'medium' | 'large'>()
  expectTypeOf<NumberFieldGroupProps['size']>().toEqualTypeOf<NumberFieldSize | undefined>()
  expectTypeOf<NumberFieldInputProps['size']>().toEqualTypeOf<NumberFieldSize | undefined>()
  expectTypeOf<NumberFieldUnitProps['size']>().toEqualTypeOf<NumberFieldSize | undefined>()
  expectTypeOf<NumberFieldIncrementProps['size']>().toEqualTypeOf<NumberFieldSize | undefined>()
  expectTypeOf<NumberFieldDecrementProps['size']>().toEqualTypeOf<NumberFieldSize | undefined>()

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
      <NumberFieldGroup size="large">
        <NumberFieldInput size="large" />
        <NumberFieldUnit size="large">tokens</NumberFieldUnit>
        <NumberFieldControls>
          <NumberFieldIncrement size="large" />
          <NumberFieldDecrement size="large" />
        </NumberFieldControls>
      </NumberFieldGroup>
    </NumberField>
  )

  const explicitUndefinedAndForwarded = (
    <NumberField value={null}>
      <NumberFieldGroup size={undefined}>
        <NumberFieldInput size={optionalSize} />
        <NumberFieldUnit size={undefined}>%</NumberFieldUnit>
        <NumberFieldControls>
          <NumberFieldIncrement size={optionalSize} />
          <NumberFieldDecrement size={undefined} />
        </NumberFieldControls>
      </NumberFieldGroup>
    </NumberField>
  )

  // @ts-expect-error NumberFieldGroup size does not accept null.
  const nullGroupSize = <NumberFieldGroup size={null} />
  // @ts-expect-error NumberFieldInput size does not accept null.
  const nullInputSize = <NumberFieldInput size={null} />
  // @ts-expect-error NumberFieldUnit size does not accept null.
  const nullUnitSize = <NumberFieldUnit size={null} />
  // @ts-expect-error NumberFieldIncrement size does not accept null.
  const nullIncrementSize = <NumberFieldIncrement size={null} />
  // @ts-expect-error NumberFieldDecrement size does not accept null.
  const nullDecrementSize = <NumberFieldDecrement size={null} />

  const nonNullableChange = (
    // @ts-expect-error NumberField onValueChange emits number | null when cleared.
    <NumberField onValueChange={(value: number) => void value} />
  )
  // @ts-expect-error NumberField defaultValue must be numeric.
  const stringDefaultValue = <NumberField defaultValue="10" />
  // @ts-expect-error NumberField exposes onValueChange instead of native onChange.
  const nativeOnChange = <NumberField onChange={() => {}} />

  return {
    composition,
    explicitUndefinedAndForwarded,
    nullGroupSize,
    nullInputSize,
    nullUnitSize,
    nullIncrementSize,
    nullDecrementSize,
    nonNullableChange,
    stringDefaultValue,
    nativeOnChange,
  }
}
