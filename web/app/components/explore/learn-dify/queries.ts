import type { Locale } from '@/i18n/locale'
import { consoleQuery } from '@/service/console'

export function learnDifyQueryOptions(locale: Locale) {
  return consoleQuery.explore.apps.learnDify.get.queryOptions({
    input: { query: { language: locale } },
  })
}
