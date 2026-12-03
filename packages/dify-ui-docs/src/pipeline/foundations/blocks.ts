import type { JsonValue } from '../estree'
import type { GeneratedBlock } from '../generated-block'
import { z } from 'zod'
import { defineGeneratedBlock } from '../generated-block'
import {
  colorGroupIds,
  colorGroupMarkdown,
  paletteMarkdown,
  readColorGroup,
  readPalette,
} from './colors'
import { readShadowGroup, shadowGroupIds, shadowsMarkdown } from './shadows'
import { readFoundationSources } from './sources'
import {
  readExtraThemeKeys,
  readTypeGroup,
  themeKeysMarkdown,
  typeGroupIds,
  typeScaleMarkdown,
} from './typography'

type BlockAttributes = z.ZodType<Record<string, string>>

function foundationBlock<Schema extends BlockAttributes, Props extends Record<string, JsonValue>>(
  attributes: Schema,
  expand: (attributes: z.infer<Schema>) => { props: Props; markdown: string },
): GeneratedBlock<BlockAttributes, Props> {
  return defineGeneratedBlock<BlockAttributes, Props>({
    attributes,
    expand: (raw) => expand(attributes.parse(raw)),
  })
}

const foundationBlocks = {
  ColorTokens: foundationBlock(z.strictObject({ group: z.enum(colorGroupIds) }), ({ group }) => {
    const view = readColorGroup(readFoundationSources(), group)
    return { props: { view }, markdown: colorGroupMarkdown(view) }
  }),
  ColorPalette: foundationBlock(z.strictObject({}), () => {
    const tokens = readPalette(readFoundationSources())
    return { props: { tokens }, markdown: paletteMarkdown(tokens) }
  }),
  TypeScale: foundationBlock(z.strictObject({ group: z.enum(typeGroupIds) }), ({ group }) => {
    const styles = readTypeGroup(readFoundationSources(), group)
    return { props: { styles }, markdown: typeScaleMarkdown(styles) }
  }),
  ThemeKeys: foundationBlock(z.strictObject({}), () => {
    const keys = readExtraThemeKeys(readFoundationSources())
    return { props: { keys }, markdown: themeKeysMarkdown(keys) }
  }),
  ShadowGrid: foundationBlock(z.strictObject({ group: z.enum(shadowGroupIds) }), ({ group }) => {
    const shadows = readShadowGroup(readFoundationSources(), group)
    return { props: { shadows }, markdown: shadowsMarkdown(shadows) }
  }),
}

export { foundationBlocks }
