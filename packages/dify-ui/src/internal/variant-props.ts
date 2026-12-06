import type { VariantProps } from 'class-variance-authority'

/**
 * Extracts CVA variant props while stripping `null` from each variant value.
 * Preserves optionality so callers can omit a variant or pass `undefined`.
 */
export type NonNullableVariantProps<T extends (...args: never[]) => unknown> = {
  [K in keyof VariantProps<T>]?: Exclude<VariantProps<T>[K], null>
}
