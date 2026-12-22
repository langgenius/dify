import { getRootI18n } from '@/i18n/instance'
import { I18nInstanceProvider } from './i18n'

export function I18nServerProvider({ children }: { children: React.ReactNode }) {
  return <I18nInstanceProvider i18n={getRootI18n()}>{children}</I18nInstanceProvider>
}
