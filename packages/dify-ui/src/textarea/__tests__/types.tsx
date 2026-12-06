import type { TextareaProps } from '@langgenius/dify-ui/textarea'
import { Textarea } from '@langgenius/dify-ui/textarea'
import { expectTypeOf } from 'vite-plus/test'

export function textareaTypeContracts(optionalSize?: TextareaProps['size']) {
  expectTypeOf<TextareaProps['size']>().toEqualTypeOf<'small' | 'medium' | 'large' | undefined>()
  expectTypeOf<NonNullable<TextareaProps['onValueChange']>>().toEqualTypeOf<
    (
      value: string,
      eventDetails: Parameters<NonNullable<TextareaProps['onValueChange']>>[1],
    ) => void
  >()

  const controlled = (
    <Textarea
      value="Draft prompt"
      onValueChange={(value, details) => {
        expectTypeOf(value).toEqualTypeOf<string>()
        expectTypeOf(details.reason).toEqualTypeOf<'none'>()
        details.cancel()
      }}
    />
  )
  const controlledNumber = <Textarea value={42} onValueChange={() => {}} />

  const uncontrolled = [
    <Textarea key="plain" />,
    <Textarea key="default" defaultValue="Initial text" />,
    <Textarea
      key="callback"
      defaultValue={100}
      onValueChange={(value) => {
        expectTypeOf(value).toEqualTypeOf<string>()
      }}
    />,
  ]

  const sizingAndCallbacks = [
    <Textarea key="sm" size="small" />,
    <Textarea key="md" size="medium" />,
    <Textarea key="lg" size="large" />,
    <Textarea key="undef" size={undefined} />,
    <Textarea key="opt" size={optionalSize} />,
    <Textarea
      key="cb"
      className={(state) => (state.valid === false ? 'border-destructive' : '')}
      style={(state) => ({ opacity: state.disabled ? 0.5 : 1 })}
    />,
  ]

  // @ts-expect-error Controlled Textarea requires onValueChange.
  const missingOnValueChange = <Textarea value="Draft" />
  const mixedControlledAndDefault = (
    // @ts-expect-error Textarea cannot mix controlled value with uncontrolled defaultValue.
    <Textarea value="Draft" defaultValue="Initial" onValueChange={() => {}} />
  )
  // @ts-expect-error Textarea size does not accept null.
  const nullSize = <Textarea size={null} />
  // @ts-expect-error Textarea is a leaf control and rejects children.
  const withChildren = <Textarea>Draft</Textarea>
  // @ts-expect-error Textarea exposes onValueChange instead of native onChange.
  const withNativeOnChange = <Textarea onChange={() => {}} />
  const invalidOnValueChange = (
    // @ts-expect-error onValueChange always emits a string value.
    <Textarea defaultValue="Initial" onValueChange={(value: number) => void value} />
  )

  return {
    controlled,
    controlledNumber,
    uncontrolled,
    sizingAndCallbacks,
    missingOnValueChange,
    mixedControlledAndDefault,
    nullSize,
    withChildren,
    withNativeOnChange,
    invalidOnValueChange,
  }
}
