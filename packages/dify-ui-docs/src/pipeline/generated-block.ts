import type { z } from 'zod'
import type { JsonValue } from './estree'

type GeneratedBlock<
  Attributes extends z.ZodType<Record<string, string>>,
  Props extends Record<string, JsonValue>,
> = {
  attributes: Attributes
  expand: (attributes: z.infer<Attributes>) => Props
}

function defineGeneratedBlock<
  Attributes extends z.ZodType<Record<string, string>>,
  Props extends Record<string, JsonValue>,
>(block: GeneratedBlock<Attributes, Props>) {
  return block
}

type GeneratedBlockProps<Block> =
  Block extends GeneratedBlock<z.ZodType<Record<string, string>>, infer Props> ? Props : never

export { defineGeneratedBlock }

export type { GeneratedBlock, GeneratedBlockProps }
