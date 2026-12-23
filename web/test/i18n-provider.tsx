import type { Resource } from 'i18next'
import type { Locale } from '@/i18n/locale'
import { useState } from 'react'
import { I18nInstanceProvider } from '@/app/components/provider/i18n'
import { createClientI18n } from '@/i18n/instance'

/** Renders with a real i18next instance of its own, instead of the application's shared one. */
export function I18nClientProvider({
  locale,
  resource,
  children,
}: {
  locale: Locale
  resource: Resource
  children: React.ReactNode
}) {
  const [i18n] = useState(() => createClientI18n(locale, resource))
  return <I18nInstanceProvider i18n={i18n}>{children}</I18nInstanceProvider>
}
