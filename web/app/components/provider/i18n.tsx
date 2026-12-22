import type { i18n as I18nInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { I18nDirectionProvider } from './i18n-direction'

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
