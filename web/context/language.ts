import { useLocale } from '#i18n'
import { getPluginLanguage } from '@/i18n/metadata'

export const useGetLanguage = () => {
  const locale = useLocale()

  return getPluginLanguage(locale)
}
