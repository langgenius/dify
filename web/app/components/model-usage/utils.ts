/**
 * Provider identifiers are plugin ids such as `langgenius/openai/openai`. The
 * inventory groups by the full id so two plugins that expose the same short
 * name stay distinct, but the short name is the part an operator recognizes.
 */
export function providerShortName(provider: string): string {
  const segments = provider.split('/').filter(Boolean)
  return segments.at(-1) ?? provider
}
