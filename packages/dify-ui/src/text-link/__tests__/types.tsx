import type { TextLinkProps } from '@langgenius/dify-ui/text-link'
import { TextLink } from '@langgenius/dify-ui/text-link'
import { expectTypeOf } from 'vite-plus/test'

export function textLinkTypeContracts() {
  expectTypeOf<TextLinkProps['underline']>().toEqualTypeOf<'always' | 'hover' | undefined>()
  expectTypeOf<TextLinkProps['external']>().toEqualTypeOf<boolean | undefined>()
  expectTypeOf<TextLinkProps['newTabLabel']>().toEqualTypeOf<string | undefined>()

  const defaultLink = <TextLink href="/apps">Apps</TextLink>
  const hoverLink = (
    <TextLink href="/apps" underline="hover">
      Apps
    </TextLink>
  )
  const externalLink = (
    <TextLink href="https://docs.dify.ai" target="_blank" newTabLabel="(opens in new tab)">
      Docs
    </TextLink>
  )
  const sameTabExternal = (
    <TextLink href="https://docs.dify.ai" external>
      Docs
    </TextLink>
  )
  const composed = (
    <TextLink
      render={(props, state) => {
        expectTypeOf(state.external).toEqualTypeOf<boolean>()
        return <a {...props}>{props.children}</a>
      }}
    >
      Composed
    </TextLink>
  )

  // @ts-expect-error Only 'always' and 'hover' are valid underline modes.
  const invalidUnderline = <TextLink href="/apps" underline="none" />
  // @ts-expect-error NonNullableVariantProps strips null from variant props.
  const nullUnderline = <TextLink href="/apps" underline={null} />

  return {
    defaultLink,
    hoverLink,
    externalLink,
    sameTabExternal,
    composed,
    invalidUnderline,
    nullUnderline,
  }
}
