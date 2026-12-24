import type { KbdColor, KbdGroupProps, KbdProps } from '@langgenius/dify-ui/kbd'
import { Kbd, KbdGroup } from '@langgenius/dify-ui/kbd'
import { expectTypeOf } from 'vite-plus/test'

export function kbdTypeContracts(
  optionalColor?: KbdColor,
  optionalDisabled?: KbdProps['disabled'],
  groupProps?: KbdGroupProps,
) {
  expectTypeOf<KbdColor>().toEqualTypeOf<'gray' | 'white'>()
  expectTypeOf<KbdProps['color']>().toEqualTypeOf<KbdColor | undefined>()
  expectTypeOf<KbdProps['disabled']>().toEqualTypeOf<boolean | undefined>()

  const valid = (
    <KbdGroup {...groupProps}>
      <Kbd color="gray">⌘</Kbd>
      <Kbd color="white" disabled>
        K
      </Kbd>
      <Kbd color={undefined} disabled={undefined}>
        S
      </Kbd>
      <Kbd color={optionalColor} disabled={optionalDisabled}>
        P
      </Kbd>
    </KbdGroup>
  )

  // @ts-expect-error Kbd color does not accept null.
  const nullColor = <Kbd color={null}>K</Kbd>
  // @ts-expect-error Kbd disabled does not accept null.
  const nullDisabled = <Kbd disabled={null}>K</Kbd>
  // @ts-expect-error Kbd color only accepts gray or white.
  const unsupportedColor = <Kbd color="blue">K</Kbd>

  return {
    valid,
    nullColor,
    nullDisabled,
    unsupportedColor,
  }
}
