import { getInitialClientLocale } from '@/i18n/server'
import { I18nClientProvider } from './i18n'

export function I18nServerProvider({ children }: { children: React.ReactNode }) {
  const locale = getInitialClientLocale()

  return (
    <I18nClientProvider locale={locale} resource={{}}>
      {children}
    </I18nClientProvider>
  )
}
