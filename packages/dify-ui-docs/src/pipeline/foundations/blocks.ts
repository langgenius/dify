import type { JsonValue } from '../estree'
import type { GeneratedBlock } from '../generated-block'
import { z } from 'zod'
import { defineGeneratedBlock } from '../generated-block'
import { colorGroupIds, readColorGroup, readPalette } from './colors'
import { readShadowGroup, shadowGroupIds } from './shadows'
import { readFoundationSources } from './sources'
import { readExtraThemeKeys, readTypeGroup, typeGroupIds } from './typography'

type BlockAttributes = z.ZodType<Record<string, string>>

function foundationBlock<Schema extends BlockAttributes, Props extends Record<string, JsonValue>>(
  attributes: Schema,
  expand: (attributes: z.infer<Schema>) => Props,
): GeneratedBlock<BlockAttributes, Props> {
  return defineGeneratedBlock<BlockAttributes, Props>({
    attributes,
    expand: (raw) => expand(attributes.parse(raw)),
  })
}

const foundationBlocks = {
  ColorTokens: foundationBlock(z.strictObject({ group: z.enum(colorGroupIds) }), ({ group }) => ({
    view: readColorGroup(readFoundationSources(), group),
  })),
  ColorPalette: foundationBlock(z.strictObject({}), () => ({
    tokens: readPalette(readFoundationSources()),
  })),
  TypeScale: foundationBlock(z.strictObject({ group: z.enum(typeGroupIds) }), ({ group }) => ({
    styles: readTypeGroup(readFoundationSources(), group),
  })),
  ThemeKeys: foundationBlock(z.strictObject({}), () => ({
    keys: readExtraThemeKeys(readFoundationSources()),
  })),
  ShadowGrid: foundationBlock(z.strictObject({ group: z.enum(shadowGroupIds) }), ({ group }) => ({
    shadows: readShadowGroup(readFoundationSources(), group),
  })),
}

export { foundationBlocks }
