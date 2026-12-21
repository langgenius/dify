import type { Resource } from 'i18next'
import type { Locale } from '@/i18n/locale'
import { createInstance } from 'i18next'
import resourcesToBackend from 'i18next-resources-to-backend'
import { Suspense, useState } from 'react'
import { I18nextProvider, initReactI18next } from 'react-i18next'
import { loadI18nResource } from '@/i18n/load-resource'
import { supportedLocales } from '@/i18n/locale'
import { getInitOptions } from '@/i18n/settings'
import { I18nDirectionProvider } from './i18n-direction'

export function I18nClientProvider({
  locale,
  resource,
  children,
}: {
  nonce?: string
  locale: Locale
  resource: Resource
  children: React.ReactNode
}) {
  const [initial] = useState(() => {
    const i18n = createInstance()
    void i18n
      .use(initReactI18next)
      .use(resourcesToBackend(loadI18nResource))
      .init({
        ...getInitOptions([]),
        ns: [...new Set(Object.values(resource).flatMap(Object.keys))],
        lng: locale,
        resources: resource,
        supportedLngs: supportedLocales,
        fallbackNS: false,
        react: { useSuspense: true },
      })
    return { i18n }
  })
  return (
    <I18nextProvider i18n={initial.i18n}>
      <I18nDirectionProvider syncDocument>
        <Suspense fallback={null}>{children}</Suspense>
      </I18nDirectionProvider>
    </I18nextProvider>
  )
}
