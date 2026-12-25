import type { Resource } from 'i18next'
import type { Locale } from '@/i18n/locale'
import { useState } from 'react'
import { I18nProvider } from '@/app/components/provider/i18n'
import { createI18n } from '@/i18n/instance'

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
  const [i18n] = useState(() => {
    const instance = createI18n(locale)
    for (const [language, namespaces] of Object.entries(resource)) {
      for (const [namespace, messages] of Object.entries(namespaces))
        instance.addResourceBundle(language, namespace, messages)
    }
    void instance.loadNamespaces([...new Set(Object.values(resource).flatMap(Object.keys))])
    return instance
  })
  return <I18nProvider i18n={i18n}>{children}</I18nProvider>
}
