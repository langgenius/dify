/** Match locale-specific plural forms to the English family's `other` entry. */
export function getTranslationSourceKey(
  sourceKeys: ReadonlySet<string>,
  key: string,
  language: string,
): string | undefined {
  if (sourceKeys.has(key)) return key

  const match = /^(.*)_(zero|one|two|few|many|other)$/.exec(key)
  if (!match) return undefined
  const [, base, category] = match
  if (!base || !category) return undefined
  const ordinal = base.endsWith('_ordinal')
  const categories: readonly string[] = new Intl.PluralRules(language, {
    type: ordinal ? 'ordinal' : 'cardinal',
  }).resolvedOptions().pluralCategories
  // i18next supports an explicit zero override even when CLDR has no zero category.
  if (!categories.includes(category) && !(category === 'zero' && !ordinal)) return undefined

  const other = `${base}_other`
  return sourceKeys.has(other) ? other : undefined
}

/**
 * Keys a locale must still translate: every source key, and each plural form the locale selects.
 * i18next uses a key without a suffix as the singular, so such a key can stand in for `_one`.
 */
export function findMissingKeys(
  sourceKeys: Iterable<string>,
  keys: ReadonlySet<string>,
  language: string,
): string[] {
  const required = new Set<string>()
  for (const key of sourceKeys) {
    required.add(key)
    if (!key.endsWith('_other')) continue
    const base = key.slice(0, -'_other'.length)
    const type = base.endsWith('_ordinal') ? 'ordinal' : 'cardinal'
    const { pluralCategories } = new Intl.PluralRules(language, { type }).resolvedOptions()
    for (const category of pluralCategories) {
      if (category !== 'one' || !keys.has(base)) required.add(`${base}_${category}`)
    }
  }
  return [...required].filter((key) => !keys.has(key))
}
