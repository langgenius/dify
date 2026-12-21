import { getInitialClientLocale } from '@/i18n/server'
import { getRuntimeCspNonce } from '@/utils/csp-nonce'
import { I18nClientProvider } from './i18n'

export function I18nServerProvider({ children }: { children: React.ReactNode }) {
  const nonce = getRuntimeCspNonce()
  const locale = getInitialClientLocale()

  return (
    <I18nClientProvider locale={locale} resource={{}} nonce={nonce}>
      {children}
    </I18nClientProvider>
  )
}
