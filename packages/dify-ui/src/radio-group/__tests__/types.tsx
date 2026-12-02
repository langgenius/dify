import type {
  RadioGroupChangeEventDetails,
  RadioGroupChangeEventReason,
  RadioGroupProps,
  RadioItemProps,
  RadioProps,
} from '@langgenius/dify-ui/radio-group'
import {
  Radio,
  RadioControl,
  RadioGroup,
  RadioItem,
  RadioSkeleton,
} from '@langgenius/dify-ui/radio-group'
import { expectTypeOf } from 'vite-plus/test'

type PromptMode = 'default' | 'custom'
type RetryCount = 1 | 3 | 5
type StorageTarget = {
  id: string
  region: string
}

export function radioGroupUnionAndPrimitiveTypeContract(
  mode: PromptMode,
  streaming: boolean,
  retries: RetryCount,
  target: StorageTarget,
) {
  expectTypeOf<NonNullable<RadioGroupProps['value']>>().toEqualTypeOf<string>()
  expectTypeOf<RadioProps<PromptMode>['value']>().toEqualTypeOf<PromptMode>()
  expectTypeOf<RadioItemProps<RetryCount>['value']>().toEqualTypeOf<RetryCount>()

  const inferredControlled = (
    <RadioGroup
      value={mode}
      onValueChange={(next, details) => {
        expectTypeOf(next).toEqualTypeOf<PromptMode>()
        expectTypeOf(details).toEqualTypeOf<RadioGroupChangeEventDetails>()
        expectTypeOf(details.reason).toEqualTypeOf<RadioGroupChangeEventReason>()
        expectTypeOf(details.reason).toEqualTypeOf<'none'>()
        details.cancel()
      }}
      className={(state) => (state.readOnly ? 'opacity-80' : undefined)}
    >
      <Radio<PromptMode>
        value="default"
        className={(state) => {
          expectTypeOf(state.checked).toEqualTypeOf<boolean>()
          return state.checked ? 'ring-1' : undefined
        }}
      />
      <RadioItem<PromptMode>
        value="custom"
        className={(state) => {
          expectTypeOf(state.checked).toEqualTypeOf<boolean>()
          return state.checked ? 'bg-state-base-hover' : undefined
        }}
      >
        <RadioControl />
        Custom prompt
      </RadioItem>
      <RadioSkeleton />
    </RadioGroup>
  )

  const inferredUncontrolled = (
    <RadioGroup
      defaultValue={mode}
      onValueChange={(next) => {
        expectTypeOf(next).toEqualTypeOf<PromptMode>()
      }}
    >
      <Radio<PromptMode> value="default" />
      <Radio<PromptMode> value="custom" />
    </RadioGroup>
  )

  const booleanGroup = (
    <RadioGroup<boolean>
      value={streaming}
      onValueChange={(next) => {
        expectTypeOf(next).toEqualTypeOf<boolean>()
      }}
    >
      <Radio<boolean> value />
      <RadioItem<boolean> value={false}>
        <RadioControl />
        Disabled
      </RadioItem>
    </RadioGroup>
  )

  const numericLiteralGroup = (
    <RadioGroup
      defaultValue={retries}
      onValueChange={(next) => {
        expectTypeOf(next).toEqualTypeOf<RetryCount>()
      }}
    >
      <Radio<RetryCount> value={1} />
      <RadioItem<RetryCount> value={5}>
        <RadioControl />5 retries
      </RadioItem>
    </RadioGroup>
  )

  const objectGroup = (
    <RadioGroup<StorageTarget>
      value={target}
      onValueChange={(next) => {
        expectTypeOf(next).toEqualTypeOf<StorageTarget>()
      }}
    >
      <RadioItem<StorageTarget> value={target}>
        <RadioControl />
        {target.region}
      </RadioItem>
    </RadioGroup>
  )

  return {
    inferredControlled,
    inferredUncontrolled,
    booleanGroup,
    numericLiteralGroup,
    objectGroup,
  }
}

export function radioGroupInvalidTypeContract(mode: PromptMode) {
  // @ts-expect-error Group value must satisfy PromptMode.
  const invalidGroupValue = <RadioGroup<PromptMode> value="preset" />

  // @ts-expect-error Group defaultValue must satisfy PromptMode.
  const invalidGroupDefaultValue = <RadioGroup<PromptMode> defaultValue={123} />

  // @ts-expect-error Boolean RadioGroup cannot accept a string value.
  const invalidBooleanGroupValue = <RadioGroup<boolean> value="true" />

  // @ts-expect-error Numeric literal RadioGroup rejects numbers outside the union.
  const invalidNumericGroupValue = <RadioGroup<RetryCount> value={2} />

  const narrowedCallbackParam = (
    <RadioGroup<PromptMode>
      value={mode}
      // @ts-expect-error Callback parameter cannot narrow PromptMode to a single member.
      onValueChange={(next: 'default') => void next}
    />
  )

  const mismatchedCallbackParam = (
    <RadioGroup<boolean>
      value
      // @ts-expect-error Boolean RadioGroup callback cannot expect string values.
      onValueChange={(next: string) => void next}
    />
  )

  const mismatchedEventDetails = (
    <RadioGroup<PromptMode>
      value={mode}
      // @ts-expect-error Event details reason is 'none', not an arbitrary string literal.
      onValueChange={(_next, details: { reason: 'click' }) => void details}
    />
  )

  // @ts-expect-error Radio<PromptMode> rejects values outside PromptMode.
  const invalidRadioValue = <Radio<PromptMode> value="preset" />

  // @ts-expect-error RadioItem<PromptMode> rejects values outside PromptMode.
  const invalidRadioItemValue = <RadioItem<PromptMode> value="preset" />

  // @ts-expect-error Boolean Radio rejects string values.
  const invalidBooleanRadio = <Radio<boolean> value="true" />

  // @ts-expect-error Numeric RadioItem rejects numbers outside RetryCount.
  const invalidNumericRadioItem = <RadioItem<RetryCount> value={2} />

  // @ts-expect-error Radio requires a value prop.
  const missingRadioValue = <Radio<PromptMode> />

  // @ts-expect-error RadioItem requires a value prop.
  const missingRadioItemValue = <RadioItem<PromptMode> />

  // @ts-expect-error Radio renders only the dot and omits children.
  const radioWithChildren = <Radio value="default">Default</Radio>

  // @ts-expect-error RadioControl owns the indicator dot and omits children.
  const controlWithChildren = <RadioControl>dot</RadioControl>

  // @ts-expect-error RadioControl fixes keepMounted internally and omits the prop.
  const controlWithKeepMounted = <RadioControl keepMounted />

  return {
    invalidGroupValue,
    invalidGroupDefaultValue,
    invalidBooleanGroupValue,
    invalidNumericGroupValue,
    narrowedCallbackParam,
    mismatchedCallbackParam,
    mismatchedEventDetails,
    invalidRadioValue,
    invalidRadioItemValue,
    invalidBooleanRadio,
    invalidNumericRadioItem,
    missingRadioValue,
    missingRadioItemValue,
    radioWithChildren,
    controlWithChildren,
    controlWithKeepMounted,
  }
}
