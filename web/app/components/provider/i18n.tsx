import type { i18n as I18nInstance, Resource } from 'i18next'
import type { Locale } from '@/i18n/locale'
import { useState } from 'react'
import { I18nextProvider } from 'react-i18next'
import { createClientI18n } from '@/i18n/instance'
import { I18nDirectionProvider } from './i18n-direction'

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

export function I18nInstanceProvider({
  i18n,
  children,
}: {
  i18n: I18nInstance
  children: React.ReactNode
}) {
  return (
    <I18nextProvider i18n={i18n}>
      <I18nDirectionProvider syncDocument>{children}</I18nDirectionProvider>
    </I18nextProvider>
  )
}
